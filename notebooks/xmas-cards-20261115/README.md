Christmas cards, 2026-11-15 (lab: Projects/limn/Christmas cards.md).
- card-fit.svg: the template that fits today (trim 86x122, A6 ratio; bleed 2, safe 4, corners r4; page 107x130 =
  machine X5-112 Y30-160 on the A5 bed). card-a6.svg: a true A6 (105x148), needs the draw area / move guard widened.
- Layers (Inkscape): guides (hidden, never plotted), strip (crop ticks, a registration ring + cross and a purge
  zigzag per pen), one empty layer per pen. Draw in the pen's colour: pens.gpl is the palette (Inkscape: import).
- White Posca (#fefefe) is a swap, skipped for now (near white = paper unless mapped).
- card-example.svg: fine line art to start from. Slice: `PYTHONPATH=. uv run python notebooks/xmas-cards-20261115/slice.py <card.svg>`
  -> <card>.gcode + <card>-preview.svg (tools-cards.toml, limn-loadcell, the page at (5, 30)).
- template.py writes the templates and the palette (sizes, pens, bleed in its head).
