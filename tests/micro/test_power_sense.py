import pytest

from fakes import FakePin
import power_sense as ps


class FakeADC:
    def __init__(self, values):
        self.values = list(values)

    def read_u16(self):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


def test_lipo_reading_undoes_the_divider_and_averages():
    # 2.1 V at the pin is a full 4.2 V LiPo.
    code = round(2.1 / 3.3 * 65535)
    sense = ps.LipoSense(FakeADC([code - 8, code + 8] * 8))
    assert sense.volts() == pytest.approx(4.2 * ps.LIPO_CAL, abs=0.002)


def test_first_lipo_reading_waits_for_the_pin_to_settle(monkeypatch):
    slept = []
    monkeypatch.setattr(ps.time, "ticks_ms", lambda: 1010)
    monkeypatch.setattr(ps.time, "sleep_ms", slept.append)
    code = round(2.0 / 3.3 * 65535)
    sense = ps.LipoSense(FakeADC([code]), now_ms=1000)
    sense.volts()
    assert slept == [ps.LIPO_SETTLE_MS - 10]
    sense.volts()
    assert slept == [ps.LIPO_SETTLE_MS - 10]


def test_die_temperature_follows_the_datasheet_slope():
    at_27 = round(0.706 / 3.3 * 65535)
    assert ps.DieTemp(FakeADC([at_27])).celsius() == pytest.approx(27, abs=0.1)
    # 20 degrees warmer is 34.42 mV lower.
    warmer = round((0.706 - 20 * 0.001721) / 3.3 * 65535)
    assert ps.DieTemp(FakeADC([warmer - 4, warmer + 4] * 8)).celsius() == pytest.approx(47, abs=0.1)


def run(check, pg, now):
    events = []
    check.step(now, events.append)
    return events


def test_supply_fault_reported_once_after_the_grace_period():
    power, pg = FakePin(0), FakePin(0)
    check = ps.PiSupplyCheck(pg, power, now_ms=0)
    assert run(check, pg, 1000) == []          # Pi off: power-good low is expected
    power.value(1)
    assert run(check, pg, 2000) == []
    assert run(check, pg, 2000 + ps.PI_SUPPLY_GRACE_MS - 1) == []
    assert run(check, pg, 2000 + ps.PI_SUPPLY_GRACE_MS) == ["pi_supply_fault"]
    assert run(check, pg, 9000) == []
    pg.value(1)
    assert run(check, pg, 9500) == []
    assert run(check, pg, 9500 + ps.PI_SUPPLY_GRACE_MS) == ["pi_supply_good"]


def test_a_chattering_power_good_reports_nothing():
    power, pg = FakePin(1), FakePin(1)
    check = ps.PiSupplyCheck(pg, power, now_ms=0)
    for n in range(100):
        pg.value(n % 2)
        assert run(check, pg, n * 200) == []


def test_healthy_supply_reports_nothing():
    power, pg = FakePin(1), FakePin(1)
    check = ps.PiSupplyCheck(pg, power, now_ms=0)
    assert run(check, pg, 10000) == [] and check.good


def test_turning_the_pi_off_clears_a_fault():
    power, pg = FakePin(1), FakePin(0)
    check = ps.PiSupplyCheck(pg, power, now_ms=0)
    assert run(check, pg, 0) == []
    assert run(check, pg, ps.PI_SUPPLY_GRACE_MS) == ["pi_supply_fault"]
    power.value(0)
    run(check, pg, 5000)
    power.value(1)
    assert run(check, pg, 5001) == []
    assert run(check, pg, 5001 + ps.PI_SUPPLY_GRACE_MS) == ["pi_supply_fault"]
