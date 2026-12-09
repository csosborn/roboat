"""The DS18B20 temperature sensors on the 1-Wire bus.

Three sensors share the bus: U1 on the stern board, the probe in the ESC
enclosure (J4) and the water probe (J5). Each one's role is stored in its own
TH and TL EEPROM bytes (hardware/avionics/tools/bringup.py, ow_assign()), and a
scratchpad read returns those as bytes 2 and 3 with every temperature, so no
ROM codes need to be stored here. The ROM codes are found by a search, repeated
whenever a read fails and, while fewer than three sensors are known, every
SEARCH_RETRY_CYCLES cycles.

A cycle is start(), which starts a conversion on every sensor at once, then
read() at least CONVERT_MS later. The bus object is ow_bus.OneWireBus on the
board; the tests use a simulated one.

The sensors' supply (SENSOR_5V) is 5V_AON, which comes from main power, but
the DQ pull-up is on the Feather's 3.3 V, which its LiPo keeps up. With main
power off the sensors run parasitically from DQ, which the DS18B20 supports
only with VDD grounded and a strong pull-up during conversions. Neither holds
here: on the bench (2026-12-09) one sensor dropped out and the other two gave
readings that passed the CRC but were 3-17 C high. So no reading is sent:
- while powered() is False (the app passes the load bus check), or if it went
  False during the conversion, or
- from a sensor that answers READ POWER SUPPLY as parasite-powered. That also
  catches a broken VDD wire to one probe, and power lost before the load bus
  check has seen it.
"""

# role (TH = TL) -> field name in the "temps" message
ROLES = {1: "board_c", 2: "esc_c", 3: "water_c"}
EXPECTED_SENSORS = 3
# 750 ms is the DS18B20's longest conversion, at 12 bits.
CONVERT_MS = 800
SEARCH_RETRY_CYCLES = 10
MAX_SENSORS = 8     # a faulty bus can make a search fork without end
# The scratchpad's power-on value, 85 C: the sensor reset and didn't convert.
POWER_ON_RAW = 0x0550

SEARCH_ROM = 0xF0
MATCH_ROM = 0x55
SKIP_ROM = 0xCC
CONVERT_T = 0x44
READ_SCRATCHPAD = 0xBE
READ_POWER_SUPPLY = 0xB4


def crc8(data):
    """Maxim's 1-Wire CRC (x^8 + x^5 + x^4 + 1). Data followed by its CRC gives 0."""
    crc = 0
    for b in data:
        for _ in range(8):
            mix = (crc ^ b) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            b >>= 1
    return crc


def search(bus):
    """Every ROM code on the bus (Maxim's search algorithm).

    Returns (roms, bad): the valid codes, and how many passes ended in a code
    that failed its CRC.
    """
    roms, bad = [], 0
    bits = [0] * 64
    last = -1   # the deepest branch where the previous pass took 0
    for _ in range(MAX_SENSORS):
        if not bus.reset():
            return roms, bad
        bus.write(bytes((SEARCH_ROM,)))
        fork = -1
        for i in range(64):
            if i < last:
                want = bits[i]
            else:
                want = 1 if i == last else 0
            r = bus.triplet(want)
            if r & 3 == 3:
                return roms, bad   # nothing answered
            taken = (r >> 2) & 1
            if r & 3 == 0 and taken == 0:
                fork = i
            bits[i] = taken
        code = bytes(sum(bits[8 * k + j] << j for j in range(8)) for k in range(8))
        if crc8(code) == 0 and any(code):   # all zeros has a valid CRC too
            roms.append(code)
        else:
            bad += 1
        last = fork
        if last < 0:
            return roms, bad
    return roms, bad


def celsius(sp):
    t = sp[0] | sp[1] << 8
    return (t - 0x10000 if t & 0x8000 else t) / 16


def role_of(sp):
    """The sensor's role, or None if TH and TL don't hold one."""
    return sp[2] if sp[2] == sp[3] and sp[2] in ROLES else None


class TempSensors:

    def __init__(self, bus, powered=lambda: True):
        self.bus_ = bus
        self.powered_ = powered
        self.unpowered_ = False   # the last cycle was skipped for lack of power
        self.roms_ = []
        self.search_due_ = True
        self.cycles_since_search_ = 0
        self.converting_ = False
        self.errors = 0       # failed reads, CRC errors and bus faults since boot
        self.searches = 0

    @property
    def found(self):
        return len(self.roms_)

    def start(self):
        """Starts a conversion on every sensor. Returns True if one started."""
        self.converting_ = False
        self.unpowered_ = not self.powered_()
        if self.unpowered_:
            return False   # leave the bus alone: sensors running from DQ answer wrongly
        self.cycles_since_search_ += 1
        if self.search_due_ or (len(self.roms_) < EXPECTED_SENSORS
                                and self.cycles_since_search_ >= SEARCH_RETRY_CYCLES):
            self._search()
        if not self.roms_:
            return False
        if not self.bus_.reset():
            self._failed()
            return False
        self.bus_.write(bytes((SKIP_ROM, CONVERT_T)))   # all sensors at once
        self.converting_ = True
        return True

    def read(self):
        """Reads every known sensor. Returns the fields of a "temps" message."""
        fields = {}
        ok = unassigned = parasitic = 0
        if self.converting_ and not self.powered_():
            self.converting_ = False
            self.unpowered_ = True   # power went during the conversion
        if self.converting_:
            self.converting_ = False
            for rom in self.roms_:
                p = self._parasitic(rom)
                if p:
                    parasitic += 1
                if p is not False:
                    continue
                sp = self._scratchpad(rom)
                if sp is None:
                    continue
                ok += 1
                role = role_of(sp)
                if role is None or ROLES[role] in fields:
                    unassigned += 1
                else:
                    fields[ROLES[role]] = celsius(sp)
        fields["sensors"] = ok
        fields["errors"] = self.errors
        if unassigned:
            fields["unassigned"] = unassigned
        if parasitic:
            fields["parasitic"] = parasitic
        if self.unpowered_:
            fields["no_power"] = 1
        return fields

    def _search(self):
        self.search_due_ = False
        self.cycles_since_search_ = 0
        self.searches += 1
        if not self.bus_.line_high():
            # Stuck low: a probe wired wrongly, or a short at J4 or J5.
            self.roms_ = []
            self.errors += 1
            self.search_due_ = True
            return
        self.roms_, bad = search(self.bus_)
        self.errors += bad

    def _parasitic(self, rom):
        """True if the sensor says it's running from DQ (it holds the read slot
        low), False if it has its own supply, None if it didn't answer."""
        if not self.bus_.reset():
            self._failed()
            return None
        self.bus_.write(bytes((MATCH_ROM,)) + rom + bytes((READ_POWER_SUPPLY,)))
        return (self.bus_.read(1)[0] & 1) == 0

    def _scratchpad(self, rom):
        """A sensor's scratchpad, or None after a failed read (tried twice)."""
        for _ in range(2):
            if not self.bus_.reset():
                break
            self.bus_.write(bytes((MATCH_ROM,)) + rom + bytes((READ_SCRATCHPAD,)))
            sp = self.bus_.read(9)
            # All ones: the sensor didn't answer. All zeros passes the CRC but
            # means the line was held low.
            if crc8(sp) == 0 and any(sp) and sp != b'\xff' * 9:
                if sp[0] | sp[1] << 8 == POWER_ON_RAW:
                    break   # the sensor lost power since the conversion started
                return sp
        self._failed()
        return None

    def _failed(self):
        self.errors += 1
        self.search_due_ = True
