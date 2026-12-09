import pytest

import temp_sensors as ts
from temp_sensors import TempSensors, crc8, search


def rom_code(family, serial):
    body = bytes([family]) + serial.to_bytes(6, "little")
    return body + bytes([crc8(body)])


class Sensor:
    def __init__(self, serial, role=None, celsius=20.0, th=None, tl=None):
        self.rom = rom_code(0x28, serial)
        self.th = role if th is None else th
        self.tl = role if tl is None else tl
        self.celsius = celsius
        self.converted = False
        self.present = True
        self.vdd = True          # False: running parasitically from DQ
        self.corrupt_reads = 0   # how many scratchpad reads to garble

    def scratchpad(self):
        raw = round(self.celsius * 16) & 0xFFFF if self.converted else ts.POWER_ON_RAW
        if not self.vdd:
            raw = round((self.celsius + 15) * 16)   # what the bench saw: CRC-valid, too high
        body = bytes([raw & 0xFF, raw >> 8, self.th & 0xFF, self.tl & 0xFF,
                      0x7F, 0xFF, 0x0C, 0x10])
        sp = body + bytes([crc8(body)])
        if self.corrupt_reads:
            self.corrupt_reads -= 1
            sp = bytes([sp[0] ^ 0x01]) + sp[1:]
        return sp


class FakeBus:
    """A wired-AND 1-Wire bus of simulated DS18B20s, at the byte level."""

    def __init__(self, *sensors):
        self.sensors = list(sensors)
        self.stuck_low = False
        self.resets = 0

    def _present(self):
        return [s for s in self.sensors if s.present]

    def line_high(self):
        return not self.stuck_low

    def reset(self):
        self.resets += 1
        self.state = "rom"
        self.selected = self._present()
        self.rom_bytes = b""
        self.out = b""
        self.search_bit = 0
        return bool(self.selected) and not self.stuck_low

    def write(self, data):
        for b in data:
            if self.state == "rom":
                if b == ts.SKIP_ROM:
                    self.state = "function"
                elif b == ts.MATCH_ROM:
                    self.state = "match"
                elif b == ts.SEARCH_ROM:
                    self.state = "search"
            elif self.state == "match":
                self.rom_bytes += bytes([b])
                if len(self.rom_bytes) == 8:
                    self.selected = [s for s in self.selected if s.rom == self.rom_bytes]
                    self.state = "function"
            elif self.state == "function":
                if b == ts.CONVERT_T:
                    for s in self.selected:
                        s.converted = True
                elif b == ts.READ_SCRATCHPAD:
                    self.out = self._wired_and([s.scratchpad() for s in self.selected], 9)
                elif b == ts.READ_POWER_SUPPLY:
                    self.out = self._wired_and(
                        [b"\xff" if s.vdd else b"\x00" for s in self.selected], 1)
                self.state = "done"

    def _wired_and(self, replies, n):
        out = bytearray(b"\xff" * n)
        for r in replies:
            for i in range(n):
                out[i] &= r[i]
        return bytes(out)

    def read(self, n):
        if self.stuck_low:
            return bytes(n)
        out, self.out = self.out[:n].ljust(n, b"\xff"), self.out[n:]
        return out

    def triplet(self, direction):
        i = self.search_bit
        bit = lambda s: (s.rom[i // 8] >> (i % 8)) & 1
        a = min([bit(s) for s in self.selected], default=1)
        b = min([1 - bit(s) for s in self.selected], default=1)
        if a and b:
            return 3
        d = a if a != b else direction
        self.selected = [s for s in self.selected if bit(s) == d]
        self.search_bit += 1
        return a | b << 1 | d << 2


def three():
    return (Sensor(0x1A2B3C, role=1, celsius=24.5), Sensor(0x000102, role=2, celsius=31.25),
            Sensor(0xFFFF01, role=3, celsius=-2.0625))


def cycle(sensors):
    started = sensors.start()
    return started, sensors.read()


def test_crc_matches_maxims_worked_example():
    # Application note 27: family 0x02, serial 0x000001B81C, CRC 0xA2.
    assert crc8(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0])) == 0xA2
    assert crc8(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0, 0xA2])) == 0


def test_search_finds_every_sensor():
    sensors = three() + (Sensor(0x1A2B3D), Sensor(0x1A2B3E))
    roms, bad = search(FakeBus(*sensors))
    assert sorted(roms) == sorted(s.rom for s in sensors) and bad == 0


def test_search_of_an_empty_bus():
    assert search(FakeBus()) == ([], 0)


def test_reads_each_role_into_its_own_field():
    started, fields = cycle(TempSensors(FakeBus(*three())))
    assert started
    assert fields == {"board_c": 24.5, "esc_c": 31.25, "water_c": -2.0625,
                      "sensors": 3, "errors": 0}


def test_no_search_while_every_sensor_answers():
    bus = FakeBus(*three())
    t = TempSensors(bus)
    for _ in range(50):
        cycle(t)
    assert t.searches == 1 and t.errors == 0


def test_no_sensors_reports_without_crashing():
    t = TempSensors(FakeBus())
    started, fields = cycle(t)
    assert not started and fields == {"sensors": 0, "errors": 0}


def test_a_missing_sensor_is_left_out_and_searched_for_again():
    board, esc, water = three()
    t = TempSensors(FakeBus(board, esc, water))
    cycle(t)
    water.present = False
    _, fields = cycle(t)
    assert "water_c" not in fields and fields["sensors"] == 2 and fields["errors"] == 1
    _, fields = cycle(t)   # searched again: two sensors, no new error
    assert t.searches == 2 and t.found == 2 and fields["errors"] == 1
    water.present = True
    for _ in range(ts.SEARCH_RETRY_CYCLES):
        _, fields = cycle(t)
    assert fields["water_c"] == -2.0625 and t.found == 3


def test_a_crc_error_is_retried_once():
    board, esc, water = three()
    t = TempSensors(FakeBus(board, esc, water))
    esc.corrupt_reads = 1
    _, fields = cycle(t)
    assert fields["esc_c"] == 31.25 and fields["errors"] == 0


def test_repeated_crc_errors_drop_the_reading():
    board, esc, water = three()
    t = TempSensors(FakeBus(board, esc, water))
    esc.corrupt_reads = 2
    _, fields = cycle(t)
    assert "esc_c" not in fields and fields["sensors"] == 2 and fields["errors"] == 1


def test_power_on_value_is_not_reported_as_85_C():
    board, esc, water = three()
    t = TempSensors(FakeBus(board, esc, water))
    t.start()
    esc.converted = False   # it lost power and reset during the conversion
    fields = t.read()
    assert "esc_c" not in fields and fields["errors"] == 1


def test_sensors_without_a_role_are_counted():
    sensors = three()[:2] + (Sensor(0x55, th=75, tl=70), Sensor(0x56, role=1))
    _, fields = cycle(TempSensors(FakeBus(*sensors)))
    assert fields["unassigned"] == 2 and fields["sensors"] == 4
    assert set(fields) == {"board_c", "esc_c", "sensors", "errors", "unassigned"}


def test_a_line_stuck_low_is_an_error_not_a_crash():
    bus = FakeBus(*three())
    bus.stuck_low = True
    t = TempSensors(bus)
    started, fields = cycle(t)
    assert not started and fields == {"sensors": 0, "errors": 1}
    bus.stuck_low = False
    _, fields = cycle(t)
    assert fields["sensors"] == 3


def test_read_without_a_conversion_reports_nothing():
    t = TempSensors(FakeBus(*three()))
    assert t.read() == {"sensors": 0, "errors": 0}


class Power:
    def __init__(self):
        self.on = True

    def __call__(self):
        return self.on


def test_no_conversion_while_unpowered():
    bus, power = FakeBus(*three()), Power()
    t = TempSensors(bus, powered=power)
    cycle(t)
    power.on = False
    for sensor in bus.sensors:
        sensor.vdd = False
    resets = bus.resets
    started, fields = cycle(t)
    assert not started and bus.resets == resets   # the bus isn't touched
    assert fields == {"sensors": 0, "errors": 0, "no_power": 1}
    power.on = True
    for sensor in bus.sensors:
        sensor.vdd = True
    _, fields = cycle(t)
    assert fields["sensors"] == 3 and "no_power" not in fields and t.searches == 1


def test_power_lost_during_the_conversion_discards_the_cycle():
    bus, power = FakeBus(*three()), Power()
    t = TempSensors(bus, powered=power)
    assert t.start()
    power.on = False
    assert t.read() == {"sensors": 0, "errors": 0, "no_power": 1}


def test_parasite_powered_readings_are_dropped():
    # Main power just went and the load bus check hasn't seen it yet.
    bus = FakeBus(*three())
    t = TempSensors(bus)
    t.start()
    for sensor in bus.sensors:
        sensor.vdd = False
    fields = t.read()
    assert fields == {"sensors": 0, "errors": 0, "parasitic": 3}


def test_a_probe_with_a_broken_supply_wire_is_dropped_alone():
    board, esc, water = three()
    esc.vdd = False
    t = TempSensors(FakeBus(board, esc, water))
    for _ in range(3):
        _, fields = cycle(t)
    assert fields == {"board_c": 24.5, "water_c": -2.0625, "sensors": 2, "errors": 0,
                      "parasitic": 1}
    assert t.searches == 1
