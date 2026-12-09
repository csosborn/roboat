"""Direct readings of the supplies: the Feather's LiPo, and the Pi's 5 V.

The LiPo (BAT pin) reaches A0 (GPIO26) through a 100k/100k divider with a
0.1 uF capacitor at the pin. The ADC's reference is the Feather's own 3.3 V
rail, which sags once the LiPo falls below about 3.4 V, so readings below that
are only approximate.

Until the ADC claims GPIO26, the pad's reset-default pull-down drains that
capacitor to well below the divided voltage. Creating the ADC turns the pull
off, and the pin then recovers with the divider's 5 ms time constant (50k
and 0.1 uF), so readings wait LIPO_SETTLE_MS after that.

The Pi supply's power-good output (PG, open drain) reaches GPIO10 through a
divider powered by that supply's own output (10k from 5 V, 15k to ground), so
the pin is high only while the supply is enabled and its output is in range.
It reads low whenever the Pi is deliberately off.

The RP2040's own temperature sensor is on ADC channel 4. It measures the die,
so it reads a few degrees above the air around the board, and it shares the
3.3 V reference: below a ~3.4 V LiPo it reads low by the same share.
"""
import time

LIPO_PIN = 26
LIPO_DIVIDER = 2.0
# Measured BAT voltage / reported voltage, from a one-point calibration
# against a multimeter. Second v0.2 avionics board (R6/R7), 2026-12-08: 0.995,
# against 3.991 V at the Feather's BAT pin. The prototype's Feather was 1.034
# (2026-11-05: 4.130 V measured, 3.993 V reported).
LIPO_CAL = 0.995
LIPO_SAMPLES = 16
# Ten time constants: the error left from the pull-down is a few ppm.
LIPO_SETTLE_MS = 50
ADC_REF_V = 3.3

# The RP2040 datasheet's conversion: 0.706 V at 27 C, falling 1.721 mV per
# degree. Typical values, uncalibrated: expect a few degrees of offset.
CPU_TEMP_ADC = 4
CPU_TEMP_V_27C = 0.706
CPU_TEMP_V_PER_C = 0.001721

PI_SUPPLY_GOOD_PIN = 10
# Power-good must hold a new state this long before it's reported. That covers
# the supply's soft start, and stops a chattering line flooding the event log.
PI_SUPPLY_GRACE_MS = 3000


class LipoSense:

    def __init__(self, adc, now_ms=None):
        """adc must have just been created: the wait to settle counts from now."""
        self.adc_ = adc
        now = time.ticks_ms() if now_ms is None else now_ms
        self.ready_ms_ = time.ticks_add(now, LIPO_SETTLE_MS)

    def volts(self):
        if self.ready_ms_ is not None:
            wait = time.ticks_diff(self.ready_ms_, time.ticks_ms())
            if wait > 0:
                time.sleep_ms(wait)
            self.ready_ms_ = None  # ticks wrap, so don't compare again later
        total = 0
        for _ in range(LIPO_SAMPLES):
            total += self.adc_.read_u16()
        return round(total / LIPO_SAMPLES * ADC_REF_V / 65535 * LIPO_DIVIDER * LIPO_CAL, 3)


class DieTemp:
    """The RP2040's own temperature, in degrees C."""

    def __init__(self, adc):
        self.adc_ = adc

    def celsius(self):
        total = 0
        for _ in range(LIPO_SAMPLES):
            total += self.adc_.read_u16()
        volts = total / LIPO_SAMPLES * ADC_REF_V / 65535
        return round(27 - (volts - CPU_TEMP_V_27C) / CPU_TEMP_V_PER_C, 1)


class PiSupplyCheck:
    """Reports when the Pi's supply should be on but its power-good is low."""

    def __init__(self, pg_pin, pi_power_pin, now_ms):
        self.pg_ = pg_pin
        self.power_ = pi_power_pin
        self.changing_since_ = None
        self.faulted_ = False

    @property
    def good(self):
        return self.pg_.value() == 1

    def step(self, now_ms, notify):
        if not self.power_.value():
            self.changing_since_ = None
            self.faulted_ = False
            return
        if self.good != self.faulted_:
            self.changing_since_ = None  # the reading matches what was last reported
            return
        if self.changing_since_ is None:
            self.changing_since_ = now_ms
        if time.ticks_diff(now_ms, self.changing_since_) >= PI_SUPPLY_GRACE_MS:
            self.changing_since_ = None
            self.faulted_ = not self.faulted_
            notify("pi_supply_fault" if self.faulted_ else "pi_supply_good")
