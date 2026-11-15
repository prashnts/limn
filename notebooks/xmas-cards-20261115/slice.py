# Slice a card page onto the A5 bed: the page's bottom left at machine (5, 30), the draw area X5-112 (the
# holders' zone) x Y30-160 (the move guard); no BED_5, no FSR. Writes <card>.gcode + <card>-preview.svg. uv run python notebooks/xmas-cards-20261115/slice.py card.svg [COLOR=T ..]
import sys
from pathlib import Path
from plot.__main__ import _groups, _report, _write
from plot.emit import plot
from plot.job import Job, Obj, Placement
from plot.profile import load_tools
from plot.slicer import default_groups
from plot import svg as svgmod

HERE = Path(__file__).parent
svg = Path(sys.argv[1]).resolve()
tools = str(HERE / 'tools-cards.toml')
groups = default_groups(svgmod.load(svg), load_tools(tools))
groups.update(_groups(['#fefefe=skip', *sys.argv[2:]]))     # white Posca: a swap, later (T5)
job = Job(machine='limn-loadcell', tools=tools, machine_overrides={'draw_area': [5, 30, 112, 160]},
          objects=[Obj(id=svg.stem, svg=str(svg), groups=groups, placement=Placement(x=5, y=30))])
result, _ = plot(job)
_report(result)
_write(job, result, svg.with_suffix('.gcode'), svg.with_name(svg.stem + '-preview.svg'))
