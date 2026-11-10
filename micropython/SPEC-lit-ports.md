# Spec: LIT's second link port (the beam slide) and its pixel chain

Status: hardware drawn (KiCad, commit d84193f + the D851 / Q952 follow-up), firmware not started.
The plotter isn't in use meanwhile: build and test in simulation first (`tests/`), flash later.
Read first: `STRATEGY.md` (*Data path*, *Firmware update*, *LIT*), `lib/link.py`, `lib/halfwire.py`,
`lib/touch.py`, `limn_lit.py`, `lrt_fsr_array.py` (the closest existing node), `nodes/lit.json`, `nodes/fsr.json`.
House style: short readable code, PEP 8, comments that say why; the user's terse notes. Don't rewrite what works.

## Goal

1. **The beam slide is a link node, like the bed's FSR**, on its own port of LIT: data on one wire
   (half duplex, LIT leads), a trigger line into the touch line. No detect pin. **Optional**: LIT and
   everything else must behave exactly as today with no slide wired, or with the slide unpowered.
2. **Updates over the link** (`mcu.py update --hop <beam>`), like the bed nodes. USB on the Tiny is
   only for the first install and recovery.
3. **LIT's pixel chain**: the indockator strip hangs off the Pro Micro's onboard pixel (DO pad); the
   onboard pixel stays LIT's status LED as pixel 0. A LIT command sets the strip's colours.

## Hardware facts (KiCad sheets *Plot bed board*, *Beam slide (XY)*, *Tool dock*)

| | LIT (Pro Micro RP2040) | Beam node (Waveshare RP2040-Tiny) |
|---|---|---|
| Link data | **GP8** = BEAM_IO → R975 100R → BEAM_DATA; R976 4k7 pull-up to 3V3 | **GP0** = BEAM_DATA |
| Trigger | **GP9** = BEAM_PROBE_IN (input, reads it); R978 10k pull-up: no slide = OK | **GP1** = BEAM_PROBE, high = OK, low = triggered |
| Touch line | Q953 (AO3400) in series under Q951/Q952: a low BEAM_PROBE fires Klipper's probe pin in hardware | |
| Other | onboard pixel GP25 (`"led": 25`), its DO → indockator DIN (30 px, GRB, `+5V_LOAD`) | GP2 servo (PWM, 220R), GP3 stow switch SW851 (to GND, internal pull-up, closed = stowed), GP6/GP7 IR LED X/Y (AO3400, pulsed), GP26/GP27 = ADC0/1 phototransistors X/Y |
| Power | | `+5V_AUX` through D851 (Schottky) into its 5V pin; servo on `+5V_LOAD`; USB VBUS can't backfeed |

- Cable J981 ↔ J851, 5 wires: `+5V_LOAD`, `+5V_AUX`, BEAM_DATA, BEAM_PROBE, GND.
- Free on LIT now: GP3, GP6 (the indockator left it), GP28.
- BED_DATA stays GP0 / BED_PROBE GP1 (Q952). The bed and the beam are two separate one-wire ports.

## Why two ports, not one shared wire

`HalfPort` is point to point (one token, one lower node per wire), and the bed's node drives BED_PROBE
push-pull (`touch.py`: `Pin.OUT`). So neither wire can be shared. A daisy chain (LIT → beam → bed)
would make the bed depend on the slide. Hence a second `down` port on LIT.

## Work

### 1. `lib/link.py`: more than one port below

- `Link(up, down, ...)` takes `down` as one Port **or a list** (keep the single-port form working:
  every other node and the tests use it). `from_config`: `"down": {...}` as today, plus
  `"down2": {...}` (or `"down": [{...}, {...}]`: pick one, document it in `STRATEGY.md`).
- **Addressing.** Today a hop byte is a position (up: travelled, down: left; 0xFF broadcast, 0xFE max).
  With two branches below the root, positions collide. Proposal (check it against `bridge.py` and
  `mcu.py`, which treat hop as an int):
  - branch 0 (the bed, the first `down`): hops as today, 1..0x7F;
  - branch 1 (the beam): hop | 0x80 (the beam itself = 0x81, a node behind it 0x82);
  - up: the root adds the branch bit when it takes a frame from port 1 (after the +1);
  - down: the root strips it and routes to port 1; only the root ever sees the bit;
  - broadcast (0xFF) goes to every port; `QUIET`, `ping()`, `arm()`, `disarm()` reach both branches.
- `send_down(ftype, payload, hop)`, `pump()`, `busy()`, `flush()`, `stats()` cover every port
  (`stats()` keys: `down`, `down2` or similar).
- Each port's `active` stays separate: LIT's `power(off)` silences only the bed's port.
- `below` (touch relay) and `tap` see frames from every port, with the branched hop.

### 2. `limn_lit.py`

- Second port on GP8: `HalfWire(8, baud, sm=6)` (PIO1 SM6/7; the bed's uses SM4/5). Check that two
  `HalfWire`s can share PIO1's program memory (the same `_tx`/`_rx` programs loaded once), and that
  DMA channels are free. `nodes/lit.json`: `"down2": {"pin": 8, "sm": 6}` (pass `sm` through
  `from_config`), `"beam_probe": 9`.
- The beam port is always `active` (the slide is always wired, always powered when LIT is). No
  slide: the token is lost every TOKEN_MS (150 ms): fine, but don't log it as an error, and keep
  `lost` in `stats()`. Consider backing off empty turns when nothing has answered for a while.
- `check_probe()` for GP9 as for GP1 (`host('beam_probe', ...)` on change), and in `diag()`.
- The touch line itself needs nothing: Q953 is hardware. Klipper's probe now fires on the head cell,
  the bed's trigger or the beam's.
- Arming: `arm(beam)` / `disarm()` reach the beam node; LIT handles its own `arm(lit)` as today.

### 3. LIT pixel chain

- `NeoPixel(Pin(25), 1 + n)` with `"strip": 30` (or `"indockator": 30`) in `nodes/lit.json`; pixel 0
  = the status colours (`set_led()` as today), pixels 1..n = the strip.
- Command: `px(<first>, <hex>...)` sets strip pixels from `<first>` (0 = the strip's first, not the
  status pixel), eg. `px(0,ff0000,000000,00ff00)`; `px(off)` clears. One `write()` per change, from
  the main loop (never in an IRQ: the cell's IRQ must keep its timing).
- Brightness cap in firmware: scale every channel to <= 0.2 (51/255) whatever the host sends
  (the user: <= 0.2, and the 1 A fuse F980 shares `+5V_LOAD` with the servo).
- Write only on change; a 31-pixel write is ~1 ms with IRQs off on rp2 (bitstream): check that the
  cell's DRDY IRQ (600/s) doesn't miss samples (`diag()` loop and section times), else batch.

### 4. The beam node app (`lrt_beam_slide.py`, `nodes/beam.json`)

- `nodes/beam.json`: `"role": "beam"`, `"app": "lrt_beam_slide"`, `"up": {"pin": 0}`,
  `"probe_pin": 1`, `"servo": {...}` (below), `"stowed": 3`, `"led": [6, 7]`, `"pt": [26, 27]`.
- Link + `Guard` + rescue like `lrt_fsr_array.py`; updates through `lib/ota.py` unchanged.
- Beams: pulse each IR LED (one at a time: X never leaks into Y), read its phototransistor on and off,
  signal = on − off (cancels room light), a few kHz. Report levels (a `pack_beam()` T_DATA kind 0x7:
  state, two channels, on/off/diff) at a modest rate when streaming.
- Trigger: armed (`arm(beam)`), a beam's diff falling through a threshold (with hysteresis) =
  BEAM_PROBE low for 10 ms (`touch.TouchLine` with `probe_pin`, as the FSR does). Ignore the beams
  while the servo moves and for a settle time after.
- Servo: Bambu PG002, 9g, **continuous rotation**, with a clutch (4.8-6 V; ~50-60 mA moving,
  <= 0.55 A stalled or slipping, 8 mA idle; ~0.14 s/60°). The pulse sets speed and direction
  (1000→2000 µs = CCW), not an angle: there is no position. The slide is a rack and pinion between two
  hard stops. `deploy()` / `stow()`: drive towards the stop for a fixed time a little over the travel
  (`"servo": {"pin": 2, "deploy_us": ..., "stow_us": ..., "move_ms": ...}` in node.json, tuned on the
  bench), the clutch slips for the overrun, then **PWM off** (silent, no creep from a mistrimmed
  neutral). Never leave PWM on when idle.
- Stow switch (GP3): `stow()` succeeds only if it closes; it opens = the slide is out (or a wire is
  off). Report it in hello/`levels()`/`diag()` and on every change (a T_DATA flag or a log line Klipper
  reads): **Klipper must refuse to plot (any XY move at plot height) unless the slide reads stowed**,
  except during `LRT_BEAM_MEASURE`. A missing beam node = not interlocked (the slide is optional): the
  Klipper side treats "no beam node" as "no slide fitted" only when configured so.
- Power budget on F980 (`+5V_LOAD`, 1.1 A hold): the strip <= ~0.37 A at <= 0.2 white + a slipping
  servo ~0.55 A: firmware keeps the slip short (`move_ms`), and LIT doesn't drive the strip bright
  while the beam reports a move (or simply never above 0.2).
- Commands: `deploy()`, `stow()`, `servo(<us>, <ms>)` (bench: one timed move), `stream(on|off)`,
  `levels()`, `threshold(<v>)`, `arm(beam)`, `disarm()`, `diag()`, `ping()`, `reset()`.
- First install over USB (`mcu.py install beam`); after that `mcu.py update --hop <0x81 or whatever
  the addressing gives>`.

### 5. Host side

- `mcu.py`: `topology`/`update`/`info` with branched hops (sorting: farthest first per branch, LIT last).
  `lib/bridge.py` prints hops as ints: fine as long as both ends agree.
- `ext/limn/lit.py`: a `px()` wrapper; the beam's T_DATA kind; later `LRT_BEAM_MEASURE` (TODO.md
  *Beam slide (XY)*), not in this spec.
- `klipper/leds.cfg`: `[neopixel indockator]` on `rpi:gpio17` is gone (that Pi pin no longer drives
  it). Map `ext/limn/leds.py`'s holder states to static `px()` colours (no animation), or leave the
  indockator dark until then. Ask the user before touching Klipper configs on the Pi.

### 6. Tests (no hardware)

- `tests/test_link.py`: two ports below a root: routing both ways, the branch bit, broadcast to both,
  one branch silent (no node) while the other works, `active` per port.
- `tests/test_chain.py`: a `lit` + `beam` scenario next to the existing `lit` one (`sim_mcu.py`
  fakes `machine`; add a fake PIO/HalfWire if needed, as the current `lit` test does); an update of the
  beam over the link; LIT with no beam answering still serves the bed.
- `python3 micropython/tests/test_link.py` and `uv run python micropython/tests/test_chain.py` (all
  scenarios) pass before anything is flashed.

## Done when

- [ ] All tests above pass; the old `dock` / `rtp` / `fsr` / `lit` scenarios unchanged.
- [ ] `STRATEGY.md` gains a short *Two ports* section (addressing, `down2`), and its Status list.
- [ ] `nodes/lit.json`, `nodes/beam.json` committed; `README.md` install line for `beam`.
- [ ] On hardware (when the user says the plotter is back): LIT flashed by `mcu.py update --hop 0`
  (the Pi: stop Klipper via Moonraker, `~/limn/micropython`, the Pi's venv; ask before restarting
  anything), the beam installed over USB once, then updated over the link; `stats()` shows both ports.

## Not in scope / open

- The servo bench test (the user, 2026-11-11, in isolation): neutral pulse, speed per direction, the
  stroke's time, the clutch's slip current; it fills `deploy_us` / `stow_us` / `move_ms`.

- `LRT_BEAM_MEASURE` and the measurement itself (the bench test of one pair comes first: TODO.md).
- Baud above 115200 on either wire.
- Whether the beam stream needs its own priority in the `latest` queue (probably not: one source).
- The hub's DN4 is spare; the slide needs no USB in use.
