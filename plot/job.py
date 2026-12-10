# Limn plot - a job: what goes on the bed, drawn with what
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Saved as JSON. Paths in it are relative to the job file. An object is sliced
# in its own coordinates (mm, y up, origin at the page's bottom left); its
# placement is applied when the G-code is written, so moving or turning it
# doesn't slice it again. Anything else that changes does.
import json
import math
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr


class Group(BaseModel):
    '''What to do with one colour of a drawing ('stroke #e2001a', 'fill #ffffff').
    None: as its tool draws (tools.DRAW: the job's draw settings, the tool's own).'''
    model_config = ConfigDict(extra='forbid')
    tool: str | None = None         # None: not drawn
    mask: bool = False              # not drawn, but hides what is under it (white casings)
    stroke: Literal['auto', 'centerline', 'width'] | None = None     # width: fill the stroke's area
    fill: Literal['hatch', 'crosshatch', 'concentric', 'none'] | None = None
    angle: float | None = None
    border: bool | None = None      # fills: outline the area too
    spacing: float | None = None    # fills: instead of the tool's
    inset: bool | None = None       # fills: kept the tool's `bleed` inside its own edge (smooth corners)
    tone: Literal['solid', 'screen'] | None = None      # fills: solid, or lines as far apart as it is light
    mix: bool = False               # drawn by all the pens side by side, in the shares that make it (mix.py)


class ShapePaint(BaseModel):
    '''One shape painted apart from its colour: its stroke, its fill, or both; or only
    its fill's margin and border, whatever draws it.'''
    model_config = ConfigDict(extra='forbid')
    stroke: Group | None = None
    fill: Group | None = None
    inset: bool | None = None       # its fill kept its tool's bleed inside its edge
    border: bool | None = None      # its fill outlined (along that inner edge, with the inset)
    cut: str | None = None          # a knife (T3@copper-tape) cuts its outline too, whatever inks it


class ShapeSet(BaseModel):
    '''Shapes of a drawing grouped by hand: painted together, over their colours' layers
    (a shape's own paint still wins). Only how they are drawn: the shapes themselves stay.'''
    model_config = ConfigDict(extra='forbid')
    name: str
    shapes: list[int] = []          # shape indexes
    stroke: Group | None = None
    fill: Group | None = None
    inset: bool | None = None       # as ShapePaint's
    border: bool | None = None


class TextSpec(BaseModel):
    '''How a <text> is drawn. auto: in its own font when it is uploaded, else a line font.'''
    model_config = ConfigDict(extra='forbid')
    mode: Literal['auto', 'source', 'line', 'skip'] = 'auto'
    font: str | None = None         # source: an uploaded file, instead of the one its font-family finds
    line_font: str = 'futural'      # Hershey name, or an uploaded SVG font
    fit: Literal['cap', 'width'] = 'cap'    # line: caps as high as the source's; width: as wide too


class RasterSpec(BaseModel):
    '''What becomes of a drawing's <image>s (raster.py): left out, or made into lines.'''
    model_config = ConfigDict(extra='forbid')
    mode: Literal['skip', 'dither', 'lines', 'halftone'] = 'skip'
    separate: Literal['one', 'cmyk', 'pens', 'palette'] = 'one'     # one colour; cyan, magenta, yellow and black;
                                                    # the pens'; the picture's own colours (a pen each)
    colours: int = Field(4, ge=1, le=12)            # palette: how many of the picture's colours
    pens: list[str] = []            # separate onto these tools; empty: every one that draws
    pitch: float | None = Field(None, gt=0.02)  # mm as plotted between lines, dither cells, a dot's turns; None: its pen's
    cell: float | None = Field(None, gt=0.1)    # halftone: mm between dots; None: from its pen's width
    colour: str = Field('#000000', pattern=r'^#[0-9a-fA-F]{6}$')    # 'one': its colour's layer draws it
    gamma: float = Field(1.0, gt=0.1, lt=5)  # over 1: lighter, more paper
    paper: float = Field(0.1, ge=0, lt=1)   # darkness up to this is the paper: no ink (a light background)
    invert: bool = False


class SurfaceSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['flat', 'heightmap'] = 'flat'
    path: str | None = None
    origin: tuple[float, float] = (0, 0)
    pitch: float = 1.0


class Placement(BaseModel):
    model_config = ConfigDict(extra='forbid')
    x: float = 0
    y: float = 0
    rotate: float = 0               # degrees, counterclockwise about the object's origin

    def _cs(self):
        r = math.radians(self.rotate)
        return math.cos(r), math.sin(r)

    def apply(self, pts):
        pts = np.array(pts, float)
        c, s = self._cs()
        x, y = pts[:, 0].copy(), pts[:, 1].copy()
        pts[:, 0] = c * x - s * y + self.x
        pts[:, 1] = s * x + c * y + self.y
        return pts

    def local(self, pts):
        pts = np.array(pts, float)
        c, s = self._cs()
        x, y = pts[:, 0] - self.x, pts[:, 1] - self.y
        pts[:, 0] = c * x + s * y
        pts[:, 1] = -s * x + c * y
        return pts


class Pcb(BaseModel):
    '''A drawing as copper (slicer.slice_pcb): each pen's paint one area, its holes (masks) left
    bare, filled to the edge; what is thinner than the pen on its centre line. Marker resist.
    scan (run 3, 2026-11-24): passes, each a press of the pen (no tool change): the fill as straight
    lines, each its own stroke (a turn drags the marker's ink off), then the edges, cut at corners.'''
    model_config = ConfigDict(extra='forbid')
    coats: int = Field(1, ge=1, le=4)   # times over the copper (scan: the fill, a pass each, every copy's coat
                                        # before the next coat); others: each after the first backwards. 1 (user,
                                        # 2026-12-10): one interlaced coat then the edges is enough to etch; a 2nd coat
                                        # meant the pen waiting and drying (inkjet v1 boards, Lumocolor S)
    spread: float = Field(0.05, ge=0, le=0.5)    # mm the ink runs past the line on this copper: kept in by it
    fill: Literal['scan', 'concentric', 'hatch', 'crosshatch'] = 'scan'
    pitch: float | None = Field(None, gt=0, le=2)   # scan: lines apart; None: 0.6 x the pen's width
    angle: float | None = None          # scan: degrees, the drawing's frame; None: each piece along its long side
    press: float | None = Field(0.07, ge=0, le=1)   # scan's fill, mm past the touch; None: the pen's
    feed: float | None = Field(600, gt=0)           # scan's fill, mm/min (on copper: <= 800; 600 runs 4-6)
    edges: bool = True                  # scan: the outlines last, a pass of their own
    edge_in: float = Field(0.15, ge=0, le=1)        # mm the edge line's centre is in from the copper
    edge_press: float | None = Field(None, ge=0, le=1)  # None: the fill's + 0.02
    edge_feed: float | None = Field(500, gt=0)
    corner: float = Field(60, ge=10, le=180)        # degrees: an edge turning more lifts there
    cap: float = Field(60, ge=5)                    # mm: strokes no longer (a long one starves the nib)
    tape: tuple[float, float, float, float] = (0, 0, 0, 0)  # mm of tape over the clad from its low-X, high-X, low-Y,
                                        # high-Y sides (bed axes): the board is fitted inside (server fit)
    # Run 3's lessons (2026-11-24: thin spots where the nib ran dry, a dry nib scratching old ink):
    cross: bool = True                  # scan: each coat after the first turned 90 (it fills the first's gaps)
    interlace: int = Field(2, ge=1, le=4)   # scan: every nth line, then the next set (neighbours overlap wet)
    dwell: float = Field(0.3, ge=0, le=2)  # s the pen rests at each pen-down: ink into the nib
    redab: float | None = Field(80, gt=0)  # mm drawn between primes on the job's purge box (None: at each pass only)
    slow_after: float | None = Field(30, gt=0)  # mm into a stroke, then slow x its feed (the nib empties on long ones)
    slow: float = Field(0.75, gt=0, le=1)
    dry: float = Field(0, ge=0, le=900)     # s from a pass's end to the next's start (coats, edges): the ink dries;
                                        # 0 (user, 2026-12-10): the wait dried the S's nib (was 90)
    lift: float = Field(0.015, ge=0, le=0.1)  # mm each pass after the first rides higher (on the ink: no scraping)


class Obj(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    svg: str
    scale: float = 1.0
    tolerance: float = 0.02         # mm, curves flattened to within
    occlude: bool = True            # what is painted over hides what is under
    groups: dict[str, Group] = {}   # by colour key; missing ones: nearest tool by colour
    shapes: dict[str, ShapePaint] = {}  # by shape index: painted apart from their colour
    sets: list[ShapeSet] = []       # shapes grouped by hand; the later set wins for a shape in two
    group: str | None = None        # drawings of one group move and hide together (the UI)
    raster: RasterSpec = Field(default_factory=RasterSpec)  # its <image>s: left out, or made into lines
    images: dict[str, RasterSpec] = {}  # but these, by image index: their own (raster.spec_of)
    text: TextSpec = Field(default_factory=TextSpec)     # every <text>,
    texts: dict[str, TextSpec] = {}     # but these, by index
    placement: Placement = Field(default_factory=Placement)
    surface: SurfaceSpec = Field(default_factory=SurfaceSpec)
    # Regions where nothing of it is drawn (eg. over what is printed there already):
    # polygons in the drawing's mm at scale 1, y up, like its shapes before the scale
    masks: list[list[tuple[float, float]]] = []
    locked: bool = False            # where it is and its size stay: nothing moves or scales it until unlocked
    pcb: Pcb | None = None          # copper: filled as one area per pen, nothing too small (slicer.slice_pcb)


class Poster(BaseModel):
    '''Drawings bigger than the paper, plotted sheet by sheet (poster.py): placed on the poster
    instead of the bed, cut into sheets of the bed's paper.'''
    model_config = ConfigDict(extra='forbid')
    sheet: Literal['portrait', 'landscape'] = 'portrait'    # portrait: as the paper sits on the bed
    overlap: float = Field(6.0, ge=0)   # mm each sheet shares with the next, to join them
    marks: bool = True              # crop marks: where to cut, at the paper's edge
    locked: bool = False            # the grid and every drawing stay where they are
    origin: tuple[float, float] | None = None   # the grid as it was locked: its bottom left,
    cols: int | None = Field(None, ge=1)        # its sheets across
    rows: int | None = Field(None, ge=1)        # and up


class PlanPen(BaseModel):
    '''A pen the plot is planned with, scanned or not: T5, T6, .. (job.pens), painted like
    the tools in the holders. When the plot is made it goes to the plotter as a tool in a
    holder of the same pen and colour, or is swapped into a holder by hand mid-plot, once
    that holder's own pen is done (profile.plan_pens).'''
    model_config = ConfigDict(extra='forbid')
    pen: str | None = None          # the pen library's key (pens.toml); None: a plain pen of `width`
    color: str = Field('#000000', pattern=r'^#[0-9a-fA-F]{6}$')
    name: str = ''                  # '': the library's short name and the colour's
    width: float | None = Field(None, gt=0)     # instead of the library's
    use: str | None = None          # drawn by this tool in a holder as it is (T2): no swap
    holder: int | None = None       # swapped into this holder; None (and no `use`): a holder of the
                                    # same pen and colour, else swapped into one whose pen is done first
    calibrate: bool = False         # probed on the bed's sensor once it is in, whatever its tag says


class ProgramStep(BaseModel):
    '''One line of the run: a pen's pass, or a pause for work by hand (tape, an overlay).'''
    model_config = ConfigDict(extra='forbid')
    kind: Literal['pen', 'pause'] = 'pen'
    tool: str | None = None         # kind pen: its tool id; listed again: another pass
    holder: int | None = None       # kind pen: taken from this holder, drawn as sliced; None: the plan's
    note: str = ''                  # kind pause: what to do


class Mark(BaseModel):
    '''A camera mark printed with the sheet (ArUco 4x4, DICT_4X4_50): where it lies on the bed when the sheet is
    placed as designed.'''
    model_config = ConfigDict(extra='forbid')
    id: int = Field(ge=0, lt=50)
    x: float
    y: float


class CameraFit(BaseModel):
    '''Where the sheet really lies: the marks found by the tool camera (plot/sheet_bed.py), designed bed mm -> bed
    mm (2 x 3), a similarity (shift, turn, one scale: the printer stretches evenly, 0.36-0.40 % in X and Y,
    2026-12-05). Applied to every drawing as it is plotted (Job.fit_on); the placements stay as designed.'''
    model_config = ConfigDict(extra='forbid')
    matrix: list[list[float]]
    rms: float = 0.0                # mm, the marks off the fit
    n: int = 0                      # marks found
    rot: float = 0.0                # degrees
    scale: float = 1.0
    shift: tuple[float, float] = (0.0, 0.0)     # where the marks' middle went
    at: float = 0.0                 # time.time() of the find: a sheet changed since is another sheet
    found: dict[str, tuple[float, float]] = {}  # mark id -> bed mm


class Fitted:
    '''A drawing's placement through the job's camera fit: what emit places its paths with (apply, local).'''

    def __init__(self, placement, matrix):
        self.p, self.m = placement, np.asarray(matrix, float)
        self.rotate = placement.rotate + math.degrees(math.atan2(self.m[1, 0], self.m[0, 0]))

    def apply(self, pts):
        pts = self.p.apply(pts)
        pts[:, :2] = pts[:, :2] @ self.m[:, :2].T + self.m[:, 2]
        return pts

    def local(self, pts):
        pts = np.array(pts, float)
        pts[:, :2] = (pts[:, :2] - self.m[:, 2]) @ np.linalg.inv(self.m[:, :2]).T
        return self.p.local(pts)


class Job(BaseModel):
    model_config = ConfigDict(extra='forbid')
    machine: str = 'limn'
    machine_overrides: dict = {}    # e.g. {"z_travel": 6, "z_max": 6.5}
    tools: str = 'tools'
    tool_overrides: dict[str, dict] = {}    # by tool: keys of tools.toml, e.g. {"T0": {"width": 0.4}}
    draw: dict = {}                 # how every tool draws (tools.DRAW), e.g. {"feed": 2000, "bleed": 0.3};
                                    # a tool's tool_overrides win
    tool_order: list[str] | None = None
    pens: dict[str, PlanPen] = {}   # the plan's own pens, by tool id: T5, T6, .. (after the holders')
    program: list[ProgramStep] = [] # the run's order, passes and pauses; empty: each pen once, in tool order
    objects: list[Obj] = []
    poster: Poster | None = None    # None: the drawings are on the bed, one sheet
    purge: tuple[float, float, float, float] | None = None  # bed mm x0 y0 x1 y1 (a scrap board): each pen
                                    # primed there by straight lines after its pick, not PRIME_PEN (live)
    paper_purge: tuple[float, float, float, float] | None = None  # bed mm x0 y0 x1 y1 on paper: a dry nib wicked
                                    # awake there by long figure eights before each full purge on `purge` (live)
    marks: list[Mark] = []          # camera marks printed with the sheet: the tool camera finds them (fit)
    fit: CameraFit | None = None    # where the sheet really lies (the marks found), applied to every drawing
    fit_on: bool = True             #   when on (not posters): plots go where the print is
    _root: Path = PrivateAttr(default_factory=lambda: Path('.'))

    def placement_of(self, obj):
        '''Where a drawing is plotted: its placement, through the camera fit when it is on.'''
        if self.fit is not None and self.fit_on and self.poster is None:
            return Fitted(obj.placement, self.fit.matrix)
        return obj.placement

    @classmethod
    def load(cls, path):
        path = Path(path)
        job = cls(**json.loads(path.read_text()))
        job._root = path.parent
        return job

    def save(self, path):
        Path(path).write_text(self.model_dump_json(indent=2) + '\n')

    @property
    def root(self) -> Path:
        return self._root
