# Limn: the electronics in KiCad

A KiCad 9 project, `limn.kicad_pro`. The root sheet is the overview, with one sheet per role or board:

| Sheet | File | What's on it |
|---|---|---|
| Power | `power.kicad_sch` | The Nexode 100W (CD328): USB-C1 the 12 V trigger (motion, switched; all four drivers), USB-C2 the Pi, USB-C3 = `+5V_AUX` (plain 5 V 3 A), USB-A never (it drops C3 to 2.1 A). No bucks since 2026-11-09 |
| Host (Pi 4) | `host.kicad_sch` | The Pi 4: the hub board on USB-A 3 (data only), the toolhead camera on USB-A 2 over CAT6 (W201: a DIY USB-C plug into its Zero, USB-A here), the overhead camera, a Unicorn HAT HD on the header (SPI0), the MPU9250 on I2C1 |
| Tool dock | `tool_dock.kicad_sch` | The MCP23017 and the 5 holder switches, the PN532 tag reader (both on LIT's Qwiic), the indockator strip (LIT's DO: after the Pro Micro's own pixel, `+5V_LOAD`) |
| Melzi (motion) | `melzi.kicad_sch` | The Melzi, motors A/B, the X endstop, the EXT header, the OR gate (going), the plot bed's pull-up; Z/K on +12V, their Vref |
| Toolhead | `toolhead.kicad_sch` | A2. The toolchanger as a PCB of its own (refs 50x, `toolhead_board.kicad_pcb`): the coupling (3 screws 5 V/GND/ID, 4 pogo pins D+/D-/GND/ID), the K lock's motor on 4 pogo pins, its key switch, the cell's pads (J501), 10 uF + 100 nF + an LED on +5V_TOOL, the FFC on an FPC-20P breakout (U506). The FFC (20P 0.5 mm, <= 15 cm) to a second breakout on the axis (U507, wired, no PCB): the tool's USB on CAT6 to LIT's U959 (W501, 2026-11-28: USB 2.0 + 1 A, the blue pair D+/D-, three pairs VBUS + GND; a DIY USB-C plug with R502 5k1 on its CC), the cell's CAT6 to LIT, the K ribbon to the Melzi. The axis: Z, the Y/Z endstops, the MPU9250, the endoscope, the BLTouch (gone). The FFC pinout and the tool classes in its notes |
| Calibration bed | `cal_bed.kicad_sch` | The bed's ID resistor, the FSR node (GP0 BED_DATA, GP2 BED_PROBE) and its 4 x 8 sheet with the row loads |
| Plot bed board | `plot_bed_board.kicad_sch` | The board of `limn.kicad_pcb` and what hangs off it (refs 95x, A2). Above: the two-strip cell (4 BF350s, one full bridge; its nets CELL_* on the head side), W951 = CAT6's bridge pairs to the board's rails (so E+/E- stay their own nets on the toolhead PCB), CAT6 through the chain (orange = E, blue = S, white-green = the tool's ID, green = its GND return on J952.6; the browns spare) to the board at the back: one ADS1220, the touch line (Q951, Q952 in series for BED_PROBE), the tool's ID line, LEDs, the USB hub U990 (Adafruit CH334F, `limn:Adafruit_CH334F_hub`, merged in from the hub board 2026-11-10: on a printed carrier mated to LIT, off the perfboard, on the Pi's 5 V `+5V_HUB` from its upstream MX 4p W990; W991/W992 MX 3p to the Melzi / the beam slide on its pads; DN3 wired pad to pad to the Pro Micro's D+/D- underneath, DN2 to U959, a USB-C breakout with +5V_TOOL: the tool's cable W501 plugs in); C3 in on U980 (+5V_AUX), F980 → `+5V_LOAD` on J980 (indockator, data from the Pro Micro's DO) and J981 (the beam slide's servo +5V_LOAD/GND, and a spare BEAM_PROBE on GP4, R977/R978, Q953 in series in the touch line; the slide itself on the Qwiic seesaw since 2026-11-12, the GP3 link gone). Below: the bed dock's work, DETECT (GP29), BED_DATA (GP0, half-duplex), BED_PROBE (GP1), two Pololu Mini MOSFET Slide Switches on +5V_AUX: U956 on GP4 = the bed (BED_PWR, F952), U957 on GP5 = +5V_TOOL on U959, J958, and the dock's pogo J701. Its board wires are 1x1s on `limn:Wire_pad` (J952.1, ...: quiet pads, 2026-11-10), one per pin, to place each where its wiring wants; each cable's entry an H95x/H98x `limn:Cable_tie_*` (a zip tie over the bundle) |
| Toolhead camera | `toolhead_camera.kicad_sch` | Still cameras under the carriage (refs 11xx, 2026-11-19): an abstract camera MCU (pins by role; a Waveshare RP2350A-Zero planned, its pin map on the sheet) on USB_ENDO to the Pi, 1-4 bare OVM6946 tips (tip 1 down fitted, 2-4 DNP): VOUT 100R into its own ADC pin, XVCLK 47R from one clock pin, 100n + 1u at each tip, AVDD off the MCU's 3V3 via a ferrite + 10u and an AO3401A (CAM_EN low = on); four LED groups around tip 1 (3528 4500 K, 100R, AO3400 low side, 100k pull-down, DC only). Its own board, not drawn yet. The Xitech UVC endoscope on the Toolhead sheet is going |
| Beam slide (XY) | `beam_slide.kicad_sch` | The beam bed's node moved onto a servo slide past the bed's top edge (refs 85x): a Waveshare RP2040-Tiny, a node on LIT's second link port like the bed's FSR (2026-11-10): BEAM_DATA on its GP0 (LIT GP3), BEAM_PROBE on its GP1 (LIT GP4 + Q953 in the touch line), no detect pin; USB only to flash it. Two 940 nm IR LEDs (AO3400, 100R, pulsed) and two PT1206BS (10k loads into GP26/27) in an L, the servo on GP2 (J852, `+5V_LOAD`: a Bambu PG002, continuous, driven into hard stops then PWM off), the stow switch SW851 on GP3 (the interlock). J851 (5 wires) from LIT's J981. The old beam bed: `aside.py` |
| Vacuum | `vacuum.kicad_sch` | The vacuum bed's two 5015 fans (refs 12xx, 2026-12-01): 12 V from the power box's Wago through a Pololu latching pushbutton switch; an ATtiny1616 seesaw on LIT's Qwiic pulses ON / OFF and reads the state over three PC817; a BMP180 on the same bus. Nothing on the Melzi. A perfboard like LIT's, not drawn yet |

How to read it:
- **Sheets meet through global labels** (`USB_*`, `I2C1_*`, `MOT_*`, `ENDSTOP_*`, `PROBE_*`, `BED_*`, ...) and **named power rails** (`+12V`, `+5V_AUX`, `+5V_LOAD`, `+5V_TOOL`, `+5V_MELZI`, `+3V3_PI`, `+3V3_AUX`, `+3V3_PB`, `+3V3_PH`). All GND is one net.
- **Solid boxes**: one board or assembly. **Dashed boxes**: planned, or going; their parts are DNP.
- **Boards are blocks** with the pins Limn uses, named as the code names them. The Pro Micro is drawn with its full header in physical order. A USB link is one pin (the cable).
- **References per sheet**: power 1xx, host 2xx, tool dock 3xx, Melzi 4xx, toolhead 5xx, Aux 6xx (set aside), the dock's pogo 7xx (J701), calibration bed 8xx (the beam bed 85x), plot bed board 95x, hub board 10xx, toolhead camera 11xx, vacuum 12xx.
- **Set aside** (2026-10-23, not drawn): the bed on three load-cell feet (the old *Plot bed* sheet, refs 90x), the RTP node, a toolhead MCU, the Aux PCB (2026-11-09), the QRE1113 on the toolhead (U954, R961, C957, GP28). Their drawing code is in `kicad_gen/aside.py`, to bring one back as it was.
- Wires turn at 45°.

Gathered from the code and the docs on 2026-10-16: `notebooks/pinout.md`, `micropython/nodes/*.json`, `klipper/*.cfg`, `projects/limn/content/electronics.md`, `docs/block-diagrams.md`, `docs/load-cell.md` and the old TODO.md.

## Regenerating

```
python3 docs/kicad/gen.py --force --check
```

`kicad_gen/` holds the drawing code: `core.py` (the writer, wires, labels, enclosures), `boards.py` (the blocks), `sheets_a.py` / `sheets_b.py` (one function per sheet), `aside.py` (what is set aside). `gen.py` keeps KiCad's settings in `limn.kicad_pro` and only rewrites its sheet list. `--check` runs ERC, `audit.py` (a net joining two signal pins of one part: the shorts ERC can't see between passive pins) and writes one SVG per sheet into `svg/` (not in git). Today (2026-10-23): ERC 0 errors 0 warnings, audit ok. R958 fitted (as traced on the PCB), TOUCH_GP on GP2 only.

Footprints: *Plot bed board* has them (perfboard: R and C in 0805 since 2026-10-23, the fuse in 1812; the modules in `limn.pretty`, written by `kicad_gen/footprints.py`, listed in `fp-lib-table`), and so do the three boards of their own below. The other sheets don't yet.

**One PCB per board.** `limn.kicad_pcb` is the plot bed board's (Update PCB from Schematic, F8). Its perfboard's copper is drawn on Dwgs.User between the hole dots (`perfboard.strips`, 2026-10-23): the top and bottom rows one strip each per half (two snappable halves, 19 + 19 columns: the edge strips break at the seam, a line on Dwgs.User), the 15 rows between joined down each column in 5 groups of 3. The Aux PCB and the beam bed are boards of their own; their parts are "not on board" in the schematic (`sheets_b.own_board`), so F8 never puts them on `limn.kicad_pcb`. Their boards are made from the netlist by `tools/mkboard.py aux|beam|head`: the sheet's parts with a footprint, their nets, a first placement (not routed). It never writes over an existing board (`--force` does); open them in the PCB editor on their own (no project of their own, so no F8: a schematic change goes in with `tools/pcbsync.py beam|limn`: F8 without moving placed parts). The hub board was merged into LIT on 2026-11-10 (its files in `limn-backups/before-hub-merge-20261110`).

| Board | File | What |
|---|---|---|
| Toolhead PCB | `toolhead_board.kicad_pcb` | Its own project (`toolhead_board.kicad_pro`): the Toolhead sheet drawn again as `toolhead_board.kicad_sch` (gen.py `STANDALONE`), so the board and the schematic link (F8, cross-probing); its global labels dangle there (their other ends are in `limn.kicad_pro`). Edit the generator, not one copy. A PCB, 61 x 50.8 mm for now (a first outline: shape it to the head). The FPC-20P breakout (`limn:FPC20_breakout`, from its photo; its STEP to come), SMD pogo pins D 2.0 x 5 (`limn:Pogo_pin_D2.0_L5.0`), the K motor with its flex on 4 pogos (`limn:Stepper_slider_5mm_flex4`), the key switch (`limn:Micro_limit_sw_inline`), M3 pad holes for the screws, the cell's wires (SolderWire 1x04), 0805. STEPs from the user's models in `limn.3dshapes/` |
| Toolhead camera | `camera_board.kicad_pcb` | Its own project (`camera_board.kicad_pro`, the sheet drawn again as its root; 2026-11-19), to plot on limn (marker resist): `tools/mkboard.py cam` writes the plotting rules into the project (tracks 0.8, power 1.2, 0.5 fan-out only; clearance 0.6, pad to pad 0.5 in `camera_board.kicad_dru`; vias 2.0/0.8 = wire links) and makes B.Cu a jumper layer (B.Links: straight hops, no second routed side). The RP2350A-Zero flat on castellated SMD pads (`limn:Waveshare_RP2040_Zero_SMD`, no copper under it), tips 1-2 on `limn:Wire_pads_1x04_strong` (wires up through 0.8 holes, 1.7 x 4.0 pads, tie holes), the dev camera on a 1x4 header (J1104). Outline, cutouts and placement: the user's |
| Beam slide | `beam_bed_board.kicad_pcb` | Synced 2026-11-10 (`tools/pcbsync.py beam`): the slide's parts and nets on the beam bed's old outline; reshape when the slide is known |

The RP2040-Zero and RP2040-Tiny (same 23 castellated holes, rows 15.24 mm apart) use Waveshare's pin numbers (GP0-15 = 1-16, GP26-29 = 17-20, 3V3 21, GND 22, 5V 23; 24 = the USB), with Waveshare's STEP models in `limn.3dshapes/` (gzipped, `.stpZ`). The library footprints point at KiCad's 3D models (`${KICAD9_3DMODEL_DIR}`): install `kicad-packages3d` to see them.

Once the schematic is edited in KiCad, regenerating overwrites the edits: don't, or move the change into the generator first.

## To fill in

- [x] The CH334F breakout passes its 5 V to the ports (the user, 2026-11-09); its footprint since 2026-11-10.
- [ ] The Adafruit USB-C breakout's pin order (U1001: VBUS, D+, D-, GND in a row for now).
- [ ] The toolhead PCB: the K flex pads' pitch and place (3.0 mm past the motor's end, a placeholder), the key switch's tabs (from the model), the screws' size and places, the outline; the breakout's STEP (the user, 2026-10-30).
- [x] The FFC: 1 -> 1 (the cell reads right through pins 2-5, 2026-11-01; reversed they'd land on 16-19). Meter 13-15 before power anyway.
- [ ] The bed pogo connector's pin order (power, GND, DETECT, TX, RX).
- [ ] The cameras on the Pi: which is on which port, and which devices are on the hub vs straight on the Pi today.
- [ ] The buzzer circuit: gate resistor, supply, flyback diode.
- [x] The small LED strip: < 12 px if it ever exists, chained on the indockator's DOUT.
- [ ] The MCP23017 breakout's RST pin.
- [x] The ADS1220 module's header order: from the photo (2026-10-18), DIP numbering, top view; footprint `limn:ADS1220_module`.
- [ ] The Pololu Mini MOSFET Slide Switch's pad map (U1006 on the hub board).
- [x] The Pro Micro's USB pads underneath: G, D+, D-, V at the USB-C edge, ~1.69 mm apart (SparkFun's photo, 2026-11-10); pads 30/31.
- [ ] `klipper/leds.cfg` for the RP2040-Zero (lamp gpio16 → 14, indockator gpio17 → 13) and the merged Dock/plot bed firmware (dock pins GP29, GP0/1, GP4 = BED_EN, GP5 = SW_5V_EN, high = on; CS2 on GP21, LED_R/LED_G gone).
- [ ] The FSR board's series resistors on the rows (values).
- [ ] The Melzi's endstop headers (2 or 3 pins), and whether the BLTouch and the OR gate are already out.
