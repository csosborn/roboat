# Avionics board v0.2: assembly and bring-up

How to build and test a v0.2 avionics board and its stern board, one stage at a
time, so a fault shows up at the stage that caused it. Nets and parts are in
`connections.md` here and in `../stern/connections.md`; read those for anything
this file doesn't explain.

Two ideas shape the order:

- **Solder everything first, then bring the board up by plugging modules in.**
  The Feather and both converters are socketed, so all the soldering can be done
  at once and the powered stages still add one thing at a time.
- **Power the bench stages from a current-limited supply,** at 12 V with a 50-100
  mA limit to start. A reversed D2 or a bridge on U3 then trips the limit instead
  of blowing F1, or worse.

`tools/bringup.py` is a MicroPython helper for the powered stages. Use a Feather
running stock MicroPython 1.29 with no firmware installed, so nothing else drives
the pins:

```bash
mpremote cp hardware/avionics/tools/bringup.py :
```

```bash
mpremote repl
```

Then `from bringup import *` and `steps()` lists the calls. The firmware goes on
at stage 13.

## J1 is reversed on v0.2 boards

v0.2 boards have J1's pins swapped (see "Errata in built boards" in
`connections.md`). On these boards LOAD_IN is on the XT30's negative contact and
GND is on its positive contact. A standard XT30 lead, wired positive to
positive, feeds the board in reverse: D2 conducts and F1 blows, and U1 and C2
see the reversed voltage until F1 blows.

- Make one adapter lead for these boards: an XT30 female plug for J1, with its
  two wires crossed, so the supply's positive reaches the board's LOAD_IN.
  Label it as being for v0.2 only, and use it for every source of power,
  including the Victron's load output.
- This procedure names J1's pins by net (LOAD_IN and GND), not by number or by
  the XT30's polarity markings.

## Tools

- Bench supply with a current limit, 12-14 V, 2 A.
- Multimeter, and the scope for stages 8, 12 and 14.
- Dummy load for the Pi's supply: 3.3 ohm, 10 W or more (1.5 A at 5 V), or a USB
  load tester, wired to a 2-pin header that pushes into J2 pins 2 and 6.
- A partly discharged LiPo for the Feather.
- The crossed XT30 adapter lead for v0.2 boards (see above).

Test points on the board: VBUS_12V, 5V_AON, 5V_PI, 3V3, PI_EN, PI_PG and GND.
Feather pins below use the Feather's silkscreen names; note that its pins 4, 5
and 6 are GPIO6, GPIO7 and GPIO8.

## 1. Before soldering

- Hold the bare board over a real Pi, socket side down, and check that J2's pin 1
  lands on the Pi's pin 1. J2 is on the underside, so its pin order is mirrored
  compared with the Pi's top view.
- Push pin 3's contact right out of the 2x14 socket. A contact left in place would
  touch the Pi's GPIO2 just above 5 V copper (see "No pin 3" in `connections.md`).

## 2. Surface-mount parts (hot air)

- U3, the INA260 (TSSOP-16, on the back), first. Check its pin 1. Under a
  magnifier, look hardest at two places:
  - pins 3 and 4: IN+ (12 V) beside A1, which is grounded;
  - pins 10, 11 and 12: 3.3 V, GND and VBUS side by side.
- Then Q1 and Q2, the resistors and capacitors, and D1 and D2. Both diodes are
  polarized: a reversed D2 conducts at power-up and blows F1, and a reversed D1
  leaves the Feather unpowered.
- J4 and J5 (STEMMA QT) with the iron, or shield their plastic from the hot air.
- Clean off the flux with IPA, especially around the high-impedance nodes: PI_EN,
  R10 (100k) and the R6/R7 LiPo divider.

## 3. Through-hole parts

J1, F1's clips (if they have end stops, those go on the outside), C2 (check its
polarity), J3, J7, J9, J10, and the sockets for the Feather, U1 and U2. J2 goes
on last, on the underside.

## 4. Unpowered checks

Fuse in, no modules. Measure resistance:

| Between | Expect | Shows |
|---|---|---|
| Each of J1's pins and F1's nearer clip | About 0 ohm on one pin only: that pin is LOAD_IN (the XT30's negative contact on v0.2) | Which of J1's pins is which |
| J1's GND pin and the GND test point | About 0 ohm | The same, from the other side |
| J1's LOAD_IN pin and GND | Climbing past 100 kOhm as C2 charges; under 1 kOhm is a short | No short at U3, D2 or C2 |
| J1's LOAD_IN pin and U1's VIN socket pin | About 0 ohm | Fuse, clips and U3's shunt are in the path |
| 5V_PI and GND | 25 kOhm | R2 and R3 |
| J3.3 and GND | 25 kOhm | R4 and R5 |
| Feather BAT and GND | 200 kOhm | R6 and R7 |
| Feather 11 and 3V3 | 10 kOhm | R1 |
| Feather 5 (GPIO7) and GND | 100 kOhm | R10 |
| SDA and 3V3, then SCL and 3V3, at J4 and at J5 | 10 kOhm each | R16-R19 |
| J10.1 and 5V_AON | 220 ohm | R13 |
| J10.2 and 3V3 | 4.7 kOhm | R14 |
| J10.3 and Feather 6 (GPIO8); J10.4 and Feather 4 (GPIO6) | 1 kOhm each | R11, R12 |
| 3V3, 5V_AON and 5V_PI against each other and GND | High, apart from the readings above | No shorts |

## 5. First power, no modules

Connect the supply through the crossed adapter lead. With the supply off, check
with the meter that the supply's positive lead reaches F1's nearer clip.

Apply 12 V with the limit at 50-100 mA. The current should be about zero: U3 is
powered from the Feather's 3.3 V, so it's off for now. VBUS_12V should read the
supply's voltage. If the supply goes straight into current limiting and VBUS_12V
reads below zero, the polarity is reversed and D2 is conducting: switch off.

## 6. U1, the always-on 5 V

- 5V_AON reads about 5.0 V, at the test point, J9.1 and J10.1.
- The Feather socket's USB pin reads a little under that, because of D1. Expect
  about 4.6-4.7 V once the Feather draws current.

## 7. U2, the Pi's 5 V, with the Feather still out

- 5V_PI comes on at once: with the Feather out, nothing pulls EN low.
- 5V_PI is about 5.0-5.1 V at J2 pins 2 and 4 (push a header into the socket).
- PI_PG reads about 3.0 V at the Feather socket's pin 10.
- **Dummy load, before the Pi ever sees this supply.** Raise the current limit to
  2 A and draw about 1.5 A from J2. Measure U2's VOUT to J2.2, and J2.6 to U2's
  GND. The layout target is under 30 mV each way. This is the fault that dogged
  the prototype (4.43 V at the Pi at first, 4.99 V after rework).

## 8. Feather, on USB from the laptop

With D1 in place, USB can stay connected throughout: the laptop's 5 V can't reach
U1. If the bench supply's output is floating, as most are, the two grounds don't
conflict.

**USB only, 12 V off:**

- The 3V3 test point reads 3.3 V. Check this before the INA260, which runs from it.
- `scan()`: only 0x40 on I2C1, nothing on I2C0.
- `ina()`: the IDs read 0x5449 and 0x2270; bus voltage near 0.

**12 V on:**

- `ina()`: the bus voltage matches the supply's meter. The current stays small
  while USB is connected, because the laptop's 5 V is above D1's output and
  powers the Feather.
- **Pi switch:**
  - `pi(False)`: 5V_PI goes off, PI_EN near 0 V, PG reads 0.
  - `pi(None)`: back on, held by R1.
  - `pi(True)`, then press the Feather's reset button: 5V_PI must stay up. That is
    R1's job, and why it must stay 10k.
- **Drive relay:** `relay(True)` puts about 5 V across J9, measured J9.1 to J9.2.
  Press reset: it drops, because R10 holds Q2 off.
- **PWM:** `esc(1500)` and `rudder(1500, check=False)`, on the scope at J10.3 and
  J10.4: 1.5 ms pulses every 20 ms, about 3.3 V high. `stop()` ends them.
- **LiPo:**
  - With the LiPo connected, meter it at the BAT pin and call `lipo(meter=...)`. It
    prints a new `LIPO_CAL` for `src/micro/power_sense.py`, since the divider now
    uses the board's own resistors.
  - Unplug USB, leaving 12 V on, and check that the LiPo still charges through D1:
    the Feather's charge LED lights, and BAT rises over a few minutes (open
    question 2 in `connections.md`).

## 9. GPS and IMU

Mount them on nylon standoffs (H5-H6 for the GPS, H7-H9 for the IMU) and connect
both to J4.

- `scan()`: 0x10 (GPS), 0x40 (INA260) and 0x4A (IMU) on I2C1.
- Briefly move the IMU's cable to J5: `scan()` shows 0x4A on I2C0. Then move it back.

## 10. Victron

- **With the Feather out of its socket,** plug the VE.Direct cable into J3 (pin
  order matches the Victron's: GND, RX, TX, with +5 V left off). J3.3 reads about
  5.1 V and the Feather socket's pin 9 reads about 3.06 V. A missing or wrong
  divider here is what killed the first Feather, so check it before the Feather
  goes back in.
- Feather in: `vic_text()` prints the text frames (V, I, VPV, LOAD and so on).
- `vic_ping()`: expect the prototype's answer, command 5 with data `7541`
  (firmware 0x4175). `vic_get(0xEDEC)` reads the battery temperature, or 0xFFFF
  without the Battery Sense. The helper only reads; never write settings from it.

## 11. Stern board

**Assembly:** U1's flat face as on the silkscreen (the DS18B20 datasheet's TO-92
drawing is a bottom view), and C1's polarity.

**Unpowered:**

| Between | Expect |
|---|---|
| J1.1 (SENSOR_5V) and J2.2 (BEC_5V) | Open. These supplies must never meet. |
| J2.2 and GND | 30 kOhm (R1 + R2) |
| J1.6 and GND | 10 kOhm (R2) |
| J1.2 and J4.2, J5.2 | 0 ohm |

**The cable:** check it pin 1 to pin 1, end to end. Some bought cables are made
reversed.

**Connected, 12 V on:** at the stern board's J1, pin 1 is about 5 V, pin 2 about
3.3 V and pin 6 is 0 V.

**1-Wire roles,** one sensor at a time. U1 is soldered on, so it's always on the
bus.

1. Nothing in J4 or J5: `ow()` lists one sensor, unassigned (factory TH/TL are
   usually 75/70). `ow_assign(1)`.
2. Plug the ESC-enclosure probe into J4: `ow_assign(2)` picks the one sensor that
   has no role yet.
3. Plug the water probe into J5: `ow_assign(3)`.
4. Remove all power, USB included, then `ow()` again. All three must keep their
   roles: many probes are clones, and some don't keep EEPROM writes.

## 12. Drive relay, ESC and servo

- Meter the recrimped ESC and servo leads before plugging them in: JST-XH pin 1
  GND, 2 BEC 5 V, 3 signal.
- Motor disconnected or prop off. With the signal held low (`stop()`),
  `relay(True)`: the ESC powers up and `bec()` reads about 5 V (1.67 V at the
  pin). `relay(False)`: it falls back to 0.
- With the relay on, `esc(1500)` arms the ESC at neutral.
- `sweep()` moves the servo from 1.0 to 2.0 ms and back to centre. It refuses to
  run unless the BEC is up.
- With the relay on, press the Feather's reset: the relay must drop.

## 13. The Pi

- Fit the M2.5 standoffs at H1-H4, then seat the Pi on J2. Check the alignment
  first: a socket one row off puts 5 V on the wrong pins.
- With the Feather still on stock MicroPython, GPIO11 floats and R1 holds the Pi on,
  so it boots.
- Load test: 4 CPU loops plus a `dd` from the SSD for 3 minutes. Measure 5V_PI at
  pin 2 against pin 39, which J2 leaves bare. Target at least 4.9 V, and
  `vcgencmd get_throttled` = 0x0.
- Install the firmware over USB from the laptop, as in `tools/README.md` ("Setting
  up a new RP2040"), with `LIPO_CAL` updated from stage 8. Confirm the monitor
  hears it on `/dev/ttyAMA4`.
- Check the status fields: `pi_supply_good`, `imu_present`, `lipo_v`, the mppt
  readings including `batt_temp_c`, and the INA260's power.
- Compare the INA260's voltage with the Victron's `batt_v` while charging. The
  prototype read about 0.3 V high; if that's gone, the ground path was the cause.

## 14. Whole system

- Reboot the Pi, and reset the Feather: the Pi rides through the reset.
- A real main-power cycle: the RP2040 runs on its LiPo, cuts the Pi, and powers it
  again when power returns.
- A full cold start, main battery and LiPo both off. The Pi must stay off until
  there's enough power. Put the scope on 5V_PI to catch any blip before `boot.py`
  drives GPIO11 low (open question 5 in `connections.md`).
- With a cold GPS, the same cold start checks that the minutes before the first fix
  are kept: the boot event is present and `log_unstorable` is 0.

## Results

Fill in for each board built.

| Measurement | Target | Board 1 |
|---|---|---|
| Supply positive reaches F1 through the adapter lead | Yes | |
| 5V_PI drop, U2 VOUT to J2.2, at 1.5 A | < 30 mV | |
| GND drop, J2.6 to U2 GND, at 1.5 A | < 30 mV | |
| Feather USB pin, Feather running | 4.6-4.7 V | |
| LiPo charges on 12 V alone (through D1) | Yes | |
| `LIPO_CAL` | | |
| Victron TX at Feather pin 9 | About 3.06 V | |
| 1-Wire roles survive a power cycle | Yes | |
| `bec()` with the relay on | About 5 V | |
| 5V_PI at the Pi, 3-minute load | >= 4.9 V | |
| Power-on blip on 5V_PI at a cold start | As short as possible | |
| INA260 minus Victron `batt_v`, charging | About 0 V | |
