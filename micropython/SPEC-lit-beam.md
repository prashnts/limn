# Spec: the beam slide on LIT's Qwiic (seesaw), and LIT's pixel chain

Status: hardware drawn (KiCad commit 911a828, sheet *Beam slide (XY)*), firmware not started.
Was: a second link port + an RP2040-Tiny node (2026-11-10, dropped 2026-11-12: the seesaw needs no
node, no OTA, no second port). The plotter isn't in use meanwhile: build and test in simulation first.
Read first: `STRATEGY.md` (*LIT*), `limn_lit.py` (the Qwiic code, `_on_sample`, `update_line`,
`check_probe`), `nodes/lit.json`, `tests/sim_mcu.py` (`I2C`), `tests/test_chain.py` (`lit`).
House style: short readable code, PEP 8, comments that say why; the user's terse notes. Don't rewrite what works.

## Goal

1. **LIT drives the beam slide over I2C**: an Adafruit ATtiny1616 seesaw (stock firmware, 0x49) on
   the Qwiic bus it already owns. LIT pulses the IR LEDs, reads the phototransistors, drives the
   servo, reads the stow switch, and fires the touch line itself. **Optional**: no seesaw answering =
   no slide fitted; LIT and everything else behave exactly as today.
2. **LIT's pixel chain**: the indockator strip hangs off the Pro Micro's onboard pixel (DO pad); the
   onboard pixel stays LIT's status LED as pixel 0. A LIT command sets the strip's colours.

## Hardware facts (KiCad sheets *Plot bed board*, *Beam slide (XY)*, *Tool dock*)

| Seesaw pin | | |
|---|---|---|
| 0 / 1 | IR LED X / Y | output, straight off the pin (82R, ~20 mA at 3.3 V), high = lit |
| 2 / 3 | phototransistor X / Y | ADC (10-bit), emitter follower, 10k load: more light = higher |
| 4 | stow switch SW851 | input, pull-up on; closed (low) = stowed |
| 7 | servo signal | PWM (8-bit duty, 50 Hz: ~78 us a step), 220R |

- Seesaw pin numbers, not the chip's; check them against Adafruit's ATtiny1616 pinout before wiring
  (their guide disagrees with itself in places). Spare: 5 (activity LED), 6, 14-16.
- Bus: LIT's Qwiic, I2C0 GP16/17, shared with the MCP23017 (0x20), the PN532 (0x24), the buzzer
  (0x1e). 3.3 V from LIT (`+3V3_PH`). The user keeps it shared (the PN532 hang is unexplained).
- Servo power: J981 pin 1 `+5V_LOAD` (F980) and pin 5 GND only. The drag: a Qwiic cable + those 2.
- LIT unchanged: GP3/GP4 (the old beam link), R975-R978 and Q953 stay populated and unused; R978
  keeps Q953 on, so the touch line is as before. Don't drive GP4 (it would fire the probe).

## Work

### 1. `limn_lit.py`: the beam over the seesaw

- A small `lib/seesaw.py` (shipped to LIT only, like `ads1220.py` via `APP_LIBS` in `mcu.py`):
  register writes/reads on the `qwiic` I2C object LIT already has. Modules (from Adafruit_seesaw,
  check the source): STATUS 0x00 (HW_ID 0x01, SWRST 0x7F), GPIO 0x01 (DIRSET_BULK 0x02,
  DIRCLR_BULK 0x03, BULK 0x04, BULK_SET 0x05, BULK_CLR 0x06, PULLENSET 0x0B), TIMER 0x08 (PWM 0x01:
  pin + 16-bit duty, FREQ 0x02: pin + 16-bit Hz), ADC 0x09 (CHANNEL_OFFSET 0x07 + pin). Reads need a
  short wait between the register write and the read (the Arduino lib waits ~0.5 ms for ADC): measure.
- `nodes/lit.json`: `"beam": {"addr": 73, "led": [0, 1], "pt": [2, 3], "stowed": 4,
  "servo": {"pin": 7, "deploy_us": ..., "stow_us": ..., "move_ms": ...}}`. No `"beam"` key = no slide.
- Probe at boot and every few s while absent (HW_ID read, swallow OSError 5/110): `beam_present`.
  On (re)appearance: set directions, pull-up on the switch, LEDs off, servo PWM off, 50 Hz.
- **Never block the cell's IRQ**: every seesaw access from the main loop only (the DRDY IRQ preempts
  it; a 100 kHz transaction is ~0.3 ms). The host's own `i2c()` commands run from the same loop, so
  the bus is never shared mid-transaction.
- Beams: per axis, LED on, read ADC, LED off, read ADC: diff = on - off (cancels room light). Only
  one LED lit at a time. Expect a few hundred pairs/s at best over I2C: measure in `diag()`.
- Trigger: `arm(beam,x|y)` arms one axis (Klipper knows which way it moves). The diff falling through
  a threshold (hysteresis) = a beam flag the IRQ honours: in `_on_sample`,
  `touch_out(0 if now or v[8] or v[11] else 1)`, and `update_line()` / `line_touched()` include it,
  so the head cell and the beam share the line. Clear it on `disarm()` or after the 10 ms pulse,
  as `touch.TouchLine` does. Ignore the beams while the servo moves and for a settle time after.
  Latency: one pair; Klipper approaches slowly for the final pass (1 mm/s = 1 um per ms).
- Servo: Bambu PG002, 9g, **continuous rotation**, with a clutch (4.8-6 V; ~50-60 mA moving,
  <= 0.55 A stalled or slipping, 8 mA idle; ~0.14 s/60°). The pulse sets speed and direction
  (1000→2000 µs = CCW), not an angle: there is no position. The slide is a rack and pinion between two
  hard stops. `deploy()` / `stow()`: drive towards the stop for a fixed time a little over the travel
  (`move_ms`, tuned on the bench), the clutch slips for the overrun, then **PWM off** (duty 0: silent,
  no creep from a mistrimmed neutral). Never leave PWM on when idle. Timed from the main loop
  (a deadline, not a sleep).
- Stow switch: `stow()` succeeds only if it reads closed; open = the slide is out (or a wire is off).
  Polled a few times a second, reported on change (`host('beam_stowed', ...)`), in hello and `diag()`:
  **Klipper must refuse to plot (any XY move at plot height) unless the slide reads stowed**, except
  during `LRT_BEAM_MEASURE`. No seesaw = not interlocked only when Klipper is configured "no slide".
  A seesaw lost while deployed = not stowed.
- Power budget on F980 (`+5V_LOAD`, 1.1 A hold): the strip <= ~0.37 A at <= 0.2 white + a slipping
  servo ~0.55 A: keep the slip short (`move_ms`) and the strip <= 0.2.
- Commands: `beam(deploy|stow)`, `beam(servo,<us>,<ms>)` (bench: one timed move), `beam(stream,on|off)`
  (levels at the stream rate, a T_DATA kind or log lines like the cell's), `beam(levels)`,
  `beam(threshold,<v>)`, `arm(beam,x|y)`, `disarm()`; `diag()` gains the seesaw (present, pair rate,
  errors). No digits in Klipper-facing command names (Klipper parses LIT_I2C_SCAN as LIT_I2).

### 2. LIT pixel chain

- `NeoPixel(Pin(25), 1 + n)` with `"strip": 30` (or `"indockator": 30`) in `nodes/lit.json`; pixel 0
  = the status colours (`set_led()` as today), pixels 1..n = the strip.
- Command: `px(<first>, <hex>...)` sets strip pixels from `<first>` (0 = the strip's first, not the
  status pixel), eg. `px(0,ff0000,000000,00ff00)`; `px(off)` clears. One `write()` per change, from
  the main loop (never in an IRQ: the cell's IRQ must keep its timing).
- Brightness cap in firmware: scale every channel to <= 0.2 (51/255) whatever the host sends
  (the user: <= 0.2, and the 1 A fuse F980 shares `+5V_LOAD` with the servo).
- Write only on change; a 31-pixel write is ~1 ms with IRQs off on rp2 (bitstream): check that the
  cell's DRDY IRQ (600/s) doesn't miss samples (`diag()` loop and section times), else batch.

### 3. Host side

- `ext/limn/lit.py`: wrappers for `beam(...)` and `px()`; the stow state into the plot interlock;
  later `LRT_BEAM_MEASURE` (TODO.md *Beam slide (XY)*), not in this spec.
- `klipper/leds.cfg`: `[neopixel indockator]` on `rpi:gpio17` is gone (that Pi pin no longer drives
  it). Map `ext/limn/leds.py`'s holder states to static `px()` colours (no animation), or leave the
  indockator dark until then. Ask the user before touching Klipper configs on the Pi.

### 4. Tests (no hardware)

- `tests/sim_mcu.py`: a `FakeSeesaw` at 0x49 in `I2C.DEVICES` (GPIO bulk, ADC per pin from a scripted
  light level, PWM writes recorded), and a way to run without it.
- `tests/test_chain.py` `lit` scenarios: no seesaw = today's behaviour; seesaw present: deploy/stow
  (PWM off after `move_ms`), stow switch open blocks `stow()` success, an armed beam break pulls the
  touch line, the cell still triggers it, the PN532 timing out doesn't stall the beam loop.
- `uv run python micropython/tests/test_chain.py` (all scenarios) passes before anything is flashed.

## Done when

- [ ] All tests above pass; the old `dock` / `rtp` / `fsr` / `lit` scenarios unchanged.
- [ ] `STRATEGY.md` *LIT*: one short paragraph on the seesaw beam; `nodes/lit.json` committed.
- [ ] On hardware (when the user says the plotter is back): LIT flashed by `mcu.py update --hop 0`
  (the Pi: stop Klipper via Moonraker, `~/limn/micropython`, the Pi's venv; ask before restarting
  anything); `LIT_QWIIC_SCAN` sees 0x49; `diag()` shows the pair rate and the cell's loop times.

## Not in scope / open

- The servo bench test (the user, 2026-11-11, in isolation): neutral pulse, speed per direction, the
  stroke's time, the clutch's slip current; it fills `deploy_us` / `stow_us` / `move_ms`.
- `LRT_BEAM_MEASURE` and the measurement itself (the bench test of one pair comes first: TODO.md).
- The seesaw's interrupt pin / window mode for a faster trigger: only if the polled rate is too slow
  (it would need a wire, the drag is 6 now).
- The hub's DN4 is spare.
