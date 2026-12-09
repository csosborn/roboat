"""The 1-Wire bus on GPIO25, driven directly from the SIO registers.

This doesn't use MicroPython's stock onewire driver. On the first v0.2 board
(2026-12-07) that driver misread the first bit after every command: READ ROM
failed about 40% of the time, always as 0x28 read as 0x29, and every search
failed, though the line rose in under 0.2 us. The likely cause is its code
running from flash: a cache miss in the first read slot delays the sample until
after the sensor has let go.

The reset pulse and slots here are viper code, which runs from RAM, timed
from the 1 MHz hardware timer (TIMERAWL) with interrupts off. They are the
same functions as hardware/avionics/tools/bringup.py's _ow_reset_pulse and
_ow_slot, which read the bench sensors 100 times out of 100; keep them in
step.

The pin's output latch is held low and the line is driven by switching its
output enable: enabled pulls the line low, disabled lets the 4.7k pull-up on the
avionics board raise it. Interrupts are off for one byte at a time (under 1 ms).
"""
import machine
import micropython
from machine import Pin

PIN = 25            # the viper functions below hard-code this pin
_MASK = 1 << PIN
_SIO_GPIO_IN = 0xd0000004
_SIO_GPIO_OE_CLR = 0xd0000028


@micropython.viper
def _reset_pulse() -> int:
    tm = ptr32(0x40054028)       # TIMERAWL, 1 MHz
    oe_set = ptr32(0xd0000024)   # SIO GPIO_OE_SET
    oe_clr = ptr32(0xd0000028)   # SIO GPIO_OE_CLR
    gin = ptr32(0xd0000004)      # SIO GPIO_IN
    m = 1 << 25
    t0 = tm[0]
    oe_set[0] = m
    while tm[0] - t0 < 500:
        pass
    oe_clr[0] = m
    t0 = tm[0]
    while tm[0] - t0 < 70:
        pass
    present = 1
    if gin[0] & m:
        present = 0
    while tm[0] - t0 < 480:
        pass
    return present


@micropython.viper
def _slot(bit: int) -> int:
    """One time slot: a short low writes a 1 and reads a bit; a long low writes a 0."""
    tm = ptr32(0x40054028)
    oe_set = ptr32(0xd0000024)
    oe_clr = ptr32(0xd0000028)
    gin = ptr32(0xd0000004)
    m = 1 << 25
    v = 0
    t0 = tm[0]
    oe_set[0] = m
    if bit:
        while tm[0] - t0 < 2:
            pass
        oe_clr[0] = m
        while tm[0] - t0 < 10:
            pass
        if gin[0] & m:
            v = 1
        while tm[0] - t0 < 65:
            pass
    else:
        while tm[0] - t0 < 62:
            pass
        oe_clr[0] = m
        while tm[0] - t0 < 67:
            pass
    return v


def _byte(out):
    """Eight slots, least significant bit first. Writing 0xFF reads a byte."""
    v = 0
    s = machine.disable_irq()
    try:
        for i in range(8):
            v |= _slot((out >> i) & 1) << i
    finally:
        machine.enable_irq(s)
    return v


class OneWireBus:

    def __init__(self):
        self._release()

    def _release(self):
        # Output latch low, output disabled: the line floats up to the pull-up.
        # Constructing the Pin also turns the pad's pulls off.
        Pin(PIN, Pin.OUT, value=0, pull=None)
        machine.mem32[_SIO_GPIO_OE_CLR] = _MASK

    def line_high(self):
        return bool(machine.mem32[_SIO_GPIO_IN] & _MASK)

    def reset(self):
        """A reset pulse. Returns True if any sensor answered with a presence pulse."""
        self._release()
        s = machine.disable_irq()
        try:
            return bool(_reset_pulse())
        finally:
            machine.enable_irq(s)

    def write(self, data):
        for b in data:
            _byte(b)

    def read(self, n):
        return bytes(_byte(0xFF) for _ in range(n))

    def triplet(self, direction):
        """One step of the ROM search: read a bit and its complement, then write
        the branch taken (the bit, if every sensor agreed, else direction).
        Returns bit | complement << 1 | taken << 2; when both read 1, nothing
        answered and nothing is written."""
        s = machine.disable_irq()
        try:
            a = _slot(1)
            b = _slot(1)
            if a and b:
                return 3
            d = a if a != b else direction
            _slot(d)
            return a | b << 1 | d << 2
        finally:
            machine.enable_irq(s)
