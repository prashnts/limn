2026-11-15, the pen as the Z probe (lab: Projects/limn/Pen probe.md). Moonraker scripts, run on the laptop.
- zlit.py: gc() (survives the proxy's 60 s 504 by waiting for idle), lit() (printer.limn.lit), move(), empty-head Z ladders (`python3 zlit.py empty`).
- speed.py: guarded() = G-code with an 80 g e-stop watchdog on LIT; PROBE_ACCURACY at several speeds.
- mesh.py: a pen mesh with T45. Its first version crashed the pen (lowered at the holders' Y): over the paper high, then down.
- paper.py / fsrforce.py / verify.py: contact ladder + PROBE on paper; FSR reading vs grams; guard + reference-dot check.
- slice.py + maps.py: the postcard plot with plot/profiles/limn-loadcell.toml. plot-postcards-force.jsonl: its LIT_LOG.
