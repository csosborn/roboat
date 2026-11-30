"""Bring-up helper for the v0.2 avionics and stern boards, run from the
Feather's REPL. The procedure is in ../bringup.md.

Use a Feather running stock MicroPython with no firmware installed:

    mpremote cp hardware/avionics/tools/bringup.py :
    mpremote repl
    >>> from bringup import *
    >>> steps()

Each call prints what it measured and what to expect. Nothing here writes to
the Victron: it only sends HEX pings and gets.
"""
import time

import ds18x20
import onewire
from machine import ADC, I2C, PWM, UART, Pin

PI_POWER = 11       # high or floating = Pi on, low = off
PI_PG = 10          # Pi supply's power-good, divided to ~3.0 V
DRIVE_POWER = 7     # high = drive relay on
ESC = 8
RUDDER = 6
LIPO = 26           # BAT through 100k/100k
BEC_SENSE = 27      # BEC_5V divided by 3 on the stern board
ONEWIRE = 25
VE_TX = 24          # UART1 TX, to the Victron's RX
VE_RX = 9           # UART1 RX, from the Victron's TX (divided)

ADC_REF_V = 3.3
LIPO_CAL = 1.034    # from src/micro/power_sense.py

I2C_NAMES = {0x10: "GPS", 0x40: "INA260 (U3)", 0x4A: "IMU"}
ROLES = {1: "stern board (U1)", 2: "ESC enclosure (J4)", 3: "water (J5)"}

_pwm = {}
_uart = None


def steps():
    print("""Stage 8 (Feather on USB):
  scan()                 I2C1 and I2C0 devices
  ina()                  INA260 IDs, bus voltage, current, power
  pi(False|True|None)    Pi supply off / on / released to R1; prints PG
  relay(True|False)      drive relay (GPIO7); prints BEC_SENSE
  esc(us), rudder(us, check=False), stop()   50 Hz pulses on J10.3 / J10.4
  lipo(meter=None)       LiPo voltage; with a meter reading, a new LIPO_CAL
  status()               all of the above that only reads
Stage 10:
  vic_text(seconds=3)    Victron text frames
  vic_ping()             HEX ping (expect command 5, data 7541)
  vic_get(0xEDEC)        HEX get of one register
Stage 11:
  ow()                   1-Wire sensors, roles and temperatures
  ow_assign(role)        role 1, 2 or 3 to the one sensor without a role
Stage 12:
  bec()                  BEC voltage (about 5 V with the relay on)
  sweep()                rudder 1.0-2.0 ms and back, only with the BEC up""")


# I2C

def _buses():
    return (("I2C1 (J4)", I2C(1, scl=Pin(3), sda=Pin(2), freq=400_000)),
            ("I2C0 (J5)", I2C(0, scl=Pin(13), sda=Pin(12), freq=400_000)))


def scan():
    for name, bus in _buses():
        found = bus.scan()
        print(name + ":", ", ".join(
            "0x%02X %s" % (a, I2C_NAMES.get(a, "?")) for a in found) or "nothing")


def ina():
    bus = _buses()[0][1]

    def reg(r, signed=False):
        b = bus.readfrom_mem(0x40, r, 2)
        v = (b[0] << 8) | b[1]
        return v - 0x10000 if signed and v & 0x8000 else v

    try:
        mfg, die = reg(0xFE), reg(0xFF)
    except OSError:
        print("INA260: no answer at 0x40. Is 3V3 up? Check U3's solder joints.")
        return
    print("INA260: manufacturer 0x%04X (expect 0x5449), die 0x%04X (expect 0x2270)"
          % (mfg, die))
    print("  bus %.3f V, current %.1f mA, power %.0f mW" % (
        reg(0x02) * 0.00125, reg(0x01, True) * 1.25, reg(0x03) * 10))


# Power switches and analog readings

def _adc_volts(pin, samples=16):
    adc = ADC(pin)
    total = 0
    for _ in range(samples):
        total += adc.read_u16()
    return total / samples * ADC_REF_V / 65535


def pg():
    return Pin(PI_PG, Pin.IN, pull=None).value()


def pi(on):
    """False drives GPIO11 low (Pi off), True drives it high (on), None
    releases it so that R1 holds it high (on)."""
    if on is None:
        Pin(PI_POWER, Pin.IN, pull=None)
    else:
        Pin(PI_POWER, Pin.OUT, value=1 if on else 0)
    time.sleep_ms(500)
    print("GPIO11 %s, PG %d (expect %d)" % (
        "released" if on is None else ("high" if on else "low"),
        pg(), 0 if on is False else 1))


def bec():
    v = _adc_volts(BEC_SENSE) * 3
    print("BEC %.2f V (about 5 V with the relay on and the ESC connected, else 0)" % v)
    return v


def relay(on):
    Pin(DRIVE_POWER, Pin.OUT, value=1 if on else 0)
    print("Drive relay", "on" if on else "off")
    if on:
        time.sleep_ms(1500)  # let the ESC's BEC start
    bec()


def lipo(meter=None, cal=LIPO_CAL):
    raw = _adc_volts(LIPO) * 2
    print("LiPo %.3f V (LIPO_CAL %.3f)" % (raw * cal, cal))
    if meter:
        print("  New LIPO_CAL = %.3f for a meter reading of %.3f V" % (meter / raw, meter))


def status():
    scan()
    ina()
    print("GPIO11 reads %d, PG %d" % (Pin(PI_POWER).value(), pg()))
    lipo()
    bec()


# PWM

def _pulse(pin, us):
    p = _pwm.get(pin)
    if p is None:
        p = _pwm[pin] = PWM(Pin(pin), freq=50)
    p.duty_ns(int(us * 1000))


def esc(us=0):
    """1500 is neutral. 0 holds the line low. Prop off for bench tests."""
    _pulse(ESC, us)


def rudder(us=0, check=True):
    """The servo is powered only by the ESC's BEC, so by default this refuses
    to drive it unless the BEC is up. check=False is for the scope test."""
    if us and check and bec() < 4.0:
        print("BEC is down: turn the relay on first, or pass check=False")
        return
    _pulse(RUDDER, us)


def stop():
    for pin in (ESC, RUDDER):
        _pulse(pin, 0)


def sweep(step=100, dwell_ms=300):
    if bec() < 4.0:
        print("BEC is down: turn the relay on first")
        return
    for us in list(range(1000, 2001, step)) + list(range(2000, 1499, -step)):
        _pulse(RUDDER, us)
        time.sleep_ms(dwell_ms)


# Victron (VE.Direct text and HEX). hex_frame and parse_hex follow
# src/micro/victron.py.

def _vic():
    global _uart
    if _uart is None:
        # The timeouts let readline() wait for the end of a line instead of
        # returning part of one.
        _uart = UART(1, baudrate=19200, tx=Pin(VE_TX), rx=Pin(VE_RX), rxbuf=1024,
                     timeout=100, timeout_char=20)
    return _uart


def _printable(line):
    return "".join(chr(b) if 32 <= b < 127 or b == 9 else "." for b in line)


def _lines(ms):
    u = _vic()
    end = time.ticks_add(time.ticks_ms(), ms)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        line = u.readline()
        if line:
            yield line
        else:
            time.sleep_ms(10)


def vic_text(seconds=3):
    u = _vic()
    u.read()  # drop whatever was buffered
    n = 0
    for line in _lines(seconds * 1000):
        print(_printable(line.rstrip()))
        n += 1
    if not n:
        print("Nothing received. With the Feather out, pin 9 should read ~3.06 V.")


def hex_frame(cmd, payload=b""):
    check = (0x55 - cmd - sum(payload)) & 0xFF
    return ":%X%s%02X\n" % (cmd, "".join("%02X" % b for b in payload), check)


def parse_hex(s):
    if len(s) < 4 or s[0] != ":" or len(s) % 2 != 0:
        return None
    try:
        cmd = int(s[1], 16)
        data = bytes(int(s[k:k + 2], 16) for k in range(2, len(s), 2))
    except ValueError:
        return None
    if (cmd + sum(data)) & 0xFF != 0x55:
        return None
    return cmd, data[:-1]


def _hex_exchange(frame, want, ms=1500):
    u = _vic()
    u.read()
    u.write(frame)
    for line in _lines(ms):
        start = line.find(b":")
        if start < 0:
            continue
        msg = parse_hex(_printable(line[start:].rstrip()))
        if msg and msg[0] == want:
            return msg[1]
    print("No HEX answer. Check J3.2 (Victron RX) and R15.")
    return None


def vic_ping():
    data = _hex_exchange(hex_frame(1), 5)
    if data is not None:
        print("Ping answer: command 5, data %s (prototype: 7541)"
              % "".join("%02X" % b for b in data))


def vic_get(register):
    payload = bytes([register & 0xFF, register >> 8, 0])
    data = _hex_exchange(hex_frame(7, payload), 7)
    if data is None:
        return None
    flags, value = data[2], data[3:]
    v = 0
    for i, b in enumerate(value):
        v |= b << (8 * i)
    print("0x%04X: flags %02X, value 0x%X (%d)" % (register, flags, v, v))
    if register == 0xEDEC and v != 0xFFFF:
        print("  battery temperature %.2f C" % (v / 100 - 273.15))
    return v


# 1-Wire. Each sensor's role is in its TH and TL bytes (scratchpad bytes 2-3).

def _ds():
    return ds18x20.DS18X20(onewire.OneWire(Pin(ONEWIRE)))


def _hexrom(rom):
    return "".join("%02X" % b for b in rom)


def ow():
    ds = _ds()
    roms = ds.scan()
    if not roms:
        print("No 1-Wire sensors. Check SENSOR_5V at the stern board's J1.1, and the cable.")
        return
    ds.convert_temp()
    time.sleep_ms(750)
    for rom in roms:
        sp = ds.read_scratch(rom)
        role = ROLES.get(sp[2]) if sp[2] == sp[3] else None
        print("%s  %s  %.2f C" % (
            _hexrom(rom),
            "role %d, %s" % (sp[2], role) if role else
            "no role (TH %d, TL %d)" % (sp[2], sp[3]),
            ds.read_temp(rom)))


def ow_assign(role):
    if role not in ROLES:
        print("Roles are", ROLES)
        return
    ds = _ds()
    roms = ds.scan()
    current = {_hexrom(r): ds.read_scratch(r) for r in roms}
    unassigned = [r for r in roms
                  if current[_hexrom(r)][2] not in ROLES or
                  current[_hexrom(r)][2] != current[_hexrom(r)][3]]
    taken = [_hexrom(r) for r in roms if current[_hexrom(r)][2] == role]
    if taken:
        print("Role %d is already on %s" % (role, ", ".join(taken)))
        return
    if len(unassigned) != 1:
        print("Need exactly one sensor without a role; found %d. Connect one new "
              "sensor at a time." % len(unassigned))
        return
    rom = unassigned[0]
    config = current[_hexrom(rom)][4]
    ds.write_scratch(rom, bytes([role, role, config]))
    bus = ds.ow
    bus.reset(True)
    bus.select_rom(rom)
    bus.writebyte(0x48)  # copy scratchpad to EEPROM
    time.sleep_ms(20)
    bus.reset(True)
    bus.select_rom(rom)
    bus.writebyte(0xB8)  # recall EEPROM, so the read below comes from it
    time.sleep_ms(10)
    sp = ds.read_scratch(rom)
    ok = sp[2] == role and sp[3] == role
    print("%s: role %d, %s%s" % (_hexrom(rom), role, ROLES[role],
                                 "" if ok else "  FAILED: EEPROM reads TH %d TL %d" % (sp[2], sp[3])))
