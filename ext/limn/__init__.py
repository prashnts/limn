# Limn - Klipper extension: the Dock, the beds, and tool calibration
#
# Copyright (C) 2026 Prashant Sinha <limn@noop.pw>
# This file may be distributed under the terms of the GNU GPLv3 license.
#
#   [limn]
#   serial: lit                             # the chain's USB: lit = on LIT's serial (since 2026-11-15),
#                                           #   or the old Dock's /dev/serial/by-id/usb-MicroPython_...
#   tool_holder_i2c_bus: lit                # optional: lit = LIT's Qwiic port (since 2026-11-08), or the
#                                           #   Pi's /dev/i2c-<n>: holders (MCP23017) and tags (PN532)
#   buzzer_i2c_bus: lit                     # the Modulino buzzers: lit = LIT's Qwiic port (default), the
#                                           #   Pi's /dev/i2c-<n> (one write a note, nothing in between) or
#                                           #   mcp2221: a USB-I2C bridge (klipper/99-mcp2221.rules)
#   buzzer_addresses: 0x1e, 0x1f            # voice 1 (LIT_TONE, M300), voice 2... (BUZZ_TUNE); default:
#   lit_buzzer_address: 0x1e                #   this one alone (the older key)
#   tool_holder_address: 0x20
#   tool_holder_pins: 15:41, 14:42, 13:45, 12:43, 11:44
#   tool_holder_tag_address: 0x24
#   tool_holder_macros: 41:T0, 42:T1, 43:T2, 44:T3, 45:T4     # Fluidd's tool buttons
#   tool_holder_tag_retries: 2              # reads again after _RFID_NUDGE
#   tool_dry_idle: 600                      # s a known pen may be out of its cap in the machine
#                                           #   left alone (the clock stops while a print, G-code or a
#                                           #   tool change runs); then its LEDs go red and it beeps
#   tool_dry_beep: 60                       # s between beeps (0: none), on LIT's buzzer;
#                                           #   it beeps at once as a pen gets worse
#   tool_dry_pens: ~/limn/plot/profiles/pens.toml   # a pen's own `dry` minutes, by the pen on its tag
#   tool_holder_scan_idle: 1                # s between listens for a tag held to the reader
#   tool_holder_scan_printing: 5            #   by hand, idle / printing; 0: only after a hand
#                                           #   was on the holders (then every 0.5 s for a minute)
#   manual_dock_window: 20                  # s from a scan by hand until the tool is on the carriage
#   manual_dock_x_max: 110                  # X the carriage may reach with a tool docked by hand
#   lit_serial: /dev/serial/by-id/usb-MicroPython_...   # optional: LIT, the head's load cell (lit.py)
#   lit_log_dir: ~/printer_data/logs/limn-cell          # LIT_LOG writes there (Moonraker serves logs/)
#   toolcam_url: http://127.0.0.1:4219      # the tool camera's plot server (TOOLCAM_*, toolcam.py); '': none
#   toolcam_imu_axes: y, -x, z             # the head's MPU on the camera board, in machine axes (toolcam_imu)
#   vacuum_sensor_address: 0x76            # optional: the vacuum bed's BMP280/BME280 on LIT's Qwiic port
#                                           #   (vacuum.py); the fans are `output_pin vacuum` (vacuum.cfg)
#
# Install: ln -sfn ~/limn/ext/limn ~/klipper/klippy/extras/limn
#
# dock.py      the Dock's USB serial
# samples.py   sensor samples from the Dock
# machine.py   what the routines need from Klipper
# geometry.py  calibration math
# beds.py      what is on each bed, and where
# placement.py what stays true about the bed on the plotter: its meshes, the next test mark
# marks.py     the test marks on the paper, and the wipe area off it
# rtp.py       tool alignment on the resistive panel (BED_3)
# fsr.py       tool alignment on the FSR array (BED_5)
# i2c.py       the Pi's I2C bus: MCP23017 and PN532
# buzzer.py    the Modulino buzzers: tones, tunes of a voice per buzzer
# toolcam.py   the tool camera's commands, by its plot server's API
# tool_holder.py  which holders have their tool, and the tools' tags
# leds.py      what the dock and UI LEDs show
# drying.py    how long each known pen has been out of its cap
# lit.py       LIT, the head's load cell: force, tare/arm/threshold, the force log
# docking.py   tool pickup and return guarded by LIT's force, the two-stage lock, holder calibration
# vacuum.py    the vacuum bed's chamber pressure: suction against the room's, read with the fans off
import os
import json
import logging
import time

from .dock import Dock
from .samples import Samples, Sample, FSR, RTP, S_SAMPLE, S_MATRIX
from .machine import Machine
from .geometry import ProbeValue, wipe_slots, prime_strokes, plus_strokes
from .beds import BEDS, DEFAULT_BED, NO_BED_MESHES, REFERENCE_TOOL, PANEL_ZHOME
from .placement import placement_key, mesh_fingerprint, mesh_bounds, stale_meshes, next_mark, mesh_move_z, MOVE_Z_MARGIN
from . import marks
from .rtp import Rtp
from .fsr import Fsr, judge_survey, grid
from . import fsr_map
from .i2c import Bus, Mcp2221
from .tool_holder import ToolHolder, parse_pins
from .leds import ToolLeds, tool_buttons, parse_segments, strip_colors, CHANGE_PHASES
from .drying import Drying
from .boop import Boop
from .buzzer import Buzzers, parse_voice
from .motor_tune import (MODES as TUNE_MODES, WAVES as TUNE_WAVES, MotorPlayer, shake_plan, move_plan, link_load,
                         link_backlog, reach_in, turn_bytes, parse_notes, sing_points, excursion)
from .toolcam import ToolCam, ToolcamImu, axes_map
from .maintenance import Maintenance, LEVELS, FILE as MAINT_FILE
from .vacuum import Bmp280, Vacuum
from .lit import Lit, LitBus, set_address, STREAM_HZ, LOG_HZ, BUZZER_ADDRESS, KIND_LOAD, RAIL
from .docking import Docking, DockIO, DockError, Holder, holder_dict
from .keyposts import (Posts, homing_action, sensed_state, survey_params, touch_report, LOCK, UNLOCK, CHECK_Y,
                       CHECK_LOW, SURVEY_KEYS)

# What the UI matrix shows while these run (leds.py ACTIVITIES: an icon, the tool's digit by turns)
STAGE_LEDS = ('ui_tool_', 'ui_icon', 'ui_progress')
ACTIVITY_OF = {'LRT_CALIBRATE': 'calibrate', 'LRT_FSR_SURVEY': 'calibrate', 'LRT_PROBE_TOOL': 'probe',
               'TOOL_HOLDER_CALIBRATE': 'calibrate',
               'LRT_MESH_CALIBRATE': 'mesh', 'LRT_MARK': 'mark'}

LRT_CONF_VERSION = 'v2.0'
RTP_KEYS = ('touch_params', 'ref_samples', 'ref_z_panel', 'ref_z_paper')
ROUTINE_ERRORS = (RuntimeError, TimeoutError, ConnectionError)
TAG_ERRORS = (OSError, RuntimeError, TimeoutError)
HOLDER_PINS = '15:41, 14:42, 13:45, 12:43, 11:44'
HOLDER_MACROS = '41:T0, 42:T1, 43:T2, 44:T3, 45:T4'
KEY_ENDSTOP = 'manual_stepper axis_k'       # triggered: the key fully open
# A tool is scanned by hand (held to the reader), then put into a holder within
# SCAN_WINDOW: that holder has that tool, until a hand empties it.
SCAN_WINDOW = 8.0       # s from the scan until the tool is in its holder
SCAN_LATE = 60.0        # s after which a scan is forgotten without a word
SCAN_SAME = 3.0         # s: the same tag again within this is the same scan
SCAN_FAST = 0.5         # s between listens after a hand was on the holders,
SCAN_AWAKE = 60.0       #   for this long
# Docked by hand: scanned, then pushed onto the carriage and locked (the key's switch
# stops triggering, ~1 mm off open) within MANUAL_WINDOW. It has no holder: the carriage stays out of the dock (X up
# to manual_dock_x_max) until DOCK_CLEAR, or the same tag held to the reader again.
MANUAL_TOOL = 90        # currently_docked_tool of a tool docked by hand
MANUAL_WINDOW = 20.0    # s from the scan until the key is turned off open
MANUAL_POLL = 0.2       # s between looks at the key's switch, in that window
MANUAL_X_MAX = 110.0
INKY = ('pen', 'pencil', 'brush')      # tool kinds (plot/tools.py) that dry out uncapped
TAP_PRESS = 0.2     # mm the FSR taps press past contact at most (less for a pen whose press_max is less).
# The taps stop sooner at press_strength (beds.py): a felt tip there by ~0.1, a fine tip needs the
# depth. 0.1 until 2026-10-11, from the sheet before its loads, ~5x as sensitive: there a Stabilo at
# 0.15 went a cell off in locate (2026-10-07). With the 47k loads a Micron 01 at 0.1 read 0-80, and
# an edge failed then passed (2026-10-10, act-9); a Stabilo reads ~135 at 0.1 and levels off ~230
# from 0.25 (the Z axis lifts in its play: no more force deeper, 2026-10-11 ~/limn-shot/acc-*).
PENS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'plot', 'profiles', 'pens.toml')
# A pen swapped into a holder by hand mid-plot (TOOL_SWAP): the empty carriage waits over the
# paper, clear of the holders, the print paused until that pen is scanned and in its holder.
SWAP_PARK = (60.0, 100.0)
CARRIAGE_VARS = {'currently_docked_tool': 0, 'tool_offset_x': 0, 'tool_offset_y': 0,
                 'tool_offset_z': 0, 'tool_name': ''}


def parse_macros(text):
    '''"41:T0, 42:T1" -> {41: 'T0', 42: 'T1'}'''
    return {int(tool): name.strip() for tool, _, name in (item.strip().partition(':') for item in text.split(','))}


class Limn:

    def __init__(self, config):
        self.name = config.get_name()
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')

        lit = config.get('lit_serial', None)
        # A Klipper start (FIRMWARE_RESTART too) resets LIT first: a LIT left in a bad state can't
        # shut each start down through the crash watch (2026-11-19)
        self.lit_reset_on_start = str(config.get('lit_reset_on_start', 'true')).strip().lower() in ('1', 'true', 'yes')
        # LIT's touch threshold and release, g: its node's (micropython/nodes/lit.json), what a boot or a
        # reset gives it; LIT_THRESHOLD keeps this in step. PROBE_XY puts it back after its own.
        self.lit_threshold = tuple(float(v) for v in str(config.get('lit_threshold', '5.0, 3.5')).split(','))
        self.lit = Lit(self.reactor, lit, say=self.gcode.respond_info,
                       log_dir=config.get('lit_log_dir', '~/printer_data/logs/limn-cell')) if lit else None
        serial = config.get('serial', 'lit').strip()
        baud = config.getint('baud', 115200)       # the Dock's; LIT's serial has its own
        self.dock_is_lit = serial.lower() == 'lit' or serial == lit
        if self.dock_is_lit:
            # LIT took the Dock's place (2026-11-15): the bed's chain is behind it, one serial for both
            if not self.lit:
                raise config.error("serial: lit needs lit_serial")
            self.dock = self.lit.link
        else:
            self.dock = Dock(self.reactor, serial, baud, say=self.gcode.respond_info)
        self.samples = Samples()
        self.dock.on('data', self._on_data)
        self.dock.on('read_bed_id', self._on_bed_id)
        for kind in ('bed_detected', 'bed_removed'):
            self.dock.on(kind, lambda data, kind=kind: self._on_bed_moved(kind, data))
        for kind in ('hello', 'stats'):
            self.dock.on(kind, lambda data, kind=kind: self._on_chain_report(kind, data))
        for kind in ('log', 'error'):
            self.dock.on(kind, lambda data, kind=kind: self._on_log(kind, data))

        self.debug = False
        self.bed = DEFAULT_BED      # what read_bed_id says; no id read: the basic bed (beds.py)
        self.placement = None       # placement_key() of the bed on the plotter, None: not known
        self._session = os.urandom(4).hex()
        self._bed_lines = 0         # bed_detected / bed_removed lines seen
        self.profile = self._load_profile(config)
        self._chain_report_until = 0
        self._fsr_last = None       # the tool the FSR sheet last had, None: wiped or unknown
        self._activity = None       # what the LEDs say the machine is doing (ACTIVITY_OF), None: nothing
        self._sheet_activity = None # 'mark' while a pen purges and marks on the sheet
        self._wipe_wait = None      # 'wipe' while waiting for the FSR sheet to be wiped, 'wiped' once it was
        self._led_progress = None   # the plot's progress step the LEDs show, None: no plot
        self._survey_said = None    # (bed, date) of the survey the console was last told about

        self.holder = None
        self.tag = {'ok': False}
        self._holder_tags = None    # holder -> its tool's last tag, see _tags()
        self.last_manual = None
        self.leds = None
        self._led_states = {}       # led_effect name -> STATE we set, None: stopped
        self._led_missing = set()
        self._led_pending = False
        self._led_timer = None
        self._leds_from = None      # no LED redraws before Klipper is ready
        self.tool_macros = {}       # tool -> its T<n> macro, whose variables Fluidd shows
        self.tag_retries = 2
        self._macro_missing = set()
        self.scan = None            # the tag last held to the reader by hand: {'tag', 'seen'}
        self._awake_until = 0.0     # listening fast: a hand was on the holders
        self._at_reader_now = False # the carriage brings its own tool to the reader
        self._sound_until = 0.0     # a tone or tune playing: no tag listens (they hold LIT's bus)
        self.scan_idle, self.scan_printing = 1.0, 5.0
        self.clock = time.time      # wall clock, for how long pens have been out of their caps
        self.drying = None          # Drying: the known pens out of their caps, once the holders are there
        self._dry_stages = {}       # tool -> stage, what the LEDs show
        self._dry_silenced = set()  # overdue pens TOOL_DRY SILENCE=1 was given for
        self._dry_beep_at = 0.0
        self.dry_idle, self.dry_beep = 600.0, 60.0
        self.dry_pens = PENS_FILE
        self.fsr_map_dir = os.path.expanduser("~/printer_data/logs/fsr-maps")   # LRT_FSR_MAP writes there (fsr_map_dir)
        # (mtime, {pen key: dry minutes}, keys with no ink, {pen key: press}) of the pen library
        self._pens = (None, {}, set(), {}, {}, {})
        self.manual = None          # the tool docked by hand: its tool_tags entry, None: none
        self.swap = None            # TOOL_SWAP waiting: {holder, pen, color, name, calibrate, since}
        self._calibrate_next = set()    # holders whose pen is probed once picked up (TOOL_PREPARE)
        self.manual_window, self.manual_x_max = MANUAL_WINDOW, MANUAL_X_MAX
        self._manual_timer = None   # looks at the key's switch after a scan, while the carriage is empty
        self._key_open_seen = False
        self._cleared = None        # the tag that just took the tool docked by hand off, while held there
        self._check_move = None     # the kinematics' own check_move, once our guard wraps it
        self._fenced = False        # a tool docked by hand: the dock (X over manual_x_max) is off limits
        # The key posts (keyposts.py, cad/key-posts v2): off until they are on the machine. Near them Z stays
        # low (the guard), K_PUSH_LOCK / K_PUSH_UNLOCK push the rack on them, G28 leaves K known
        posts = Posts.from_config(config.get)      # read either way: Klipper refuses options never read
        self.posts = posts if str(config.get('key_posts', 'false')).strip().lower() in ('1', 'true', 'yes') else None
        self._posts_cfg = posts         # KEY_POSTS_CHECK works with them off (setting them up)
        self._posts_config = dict(vars(posts))     # printer.cfg's, under KEY_POSTS_SURVEY's saved numbers
        self.posts_check = {}           # its touches: {'left'|'right': Z, None: no touch}
        # G28 arms LIT's guard this many grams (0: off; under crash_g to count): a homing into something
        # (2026-11-22: the rack into a key post, belts skipping) shuts down instead of grinding
        self.homing_guard_g = float(config.get('homing_guard_g', 0.0))
        self._homing_guard = False
        self._k_fraction = None         # the rack's place sensed on a post (0 open .. 1 locked); any K macro
                                        #   forgets it (_KEY_POSTS_K_CHECK)
        # LIT guard during a push (shuts down past it), 0: off; under crash_g to count; K alone reads ~-131 g
        self.posts_guard_g = float(config.get('key_posts_guard_g', 0.0))
        self._pushing = False
        # A carried tool stays at carried_safe_z or higher outside carried_low_area (x0, y0, x1, y1): the
        # pen sticks out under the head (2026-11-15: lowered to Z2 at the holders' Y, it hit the bed twice)
        area = [float(v) for v in config.get('carried_low_area', '0, 30, 120, 160').split(',')]
        self.low_area = tuple(area) if len(area) == 4 else None
        self.safe_z = float(config.get('carried_safe_z', 6.0))
        # The toolhead pointer, always on: x, y from the pen, mm its tip sits above a pen's tip. Outside
        # pointer_low_area (where its tip is) the head keeps Z >= carried_safe_z - that lift
        ptr = [float(v) for v in config.get('pointer', '').split(',') if v.strip()]
        self.pointer = tuple(ptr) if len(ptr) == 3 else None
        area = [float(v) for v in config.get('pointer_low_area', '-30, 30, 120, 160').split(',')]
        self.pointer_area = tuple(area) if len(area) == 4 else None
        # More than crash_g on the head while a tool may be on, outside a tool change: shut down
        # (drawing <= ~40 g, a probe <= ~20 g, docking up to ~140 g; a pen 1 mm into the bed: 200+)
        self.crash_g = float(config.get('crash_g', 150.0))
        # A knife on (its tag's pen a `knife` of the library): it cuts at 5-25 g and a jam runs away (15 -> 150+ g
        # within 1-4 mm, 2026-11-20), so it stops sooner; the plot (plot/live.py) recovers and goes on
        self.knife_crash_g = float(config.get("knife_crash_g", 110.0))   # card 001 to 0.33 peaked 86 g, clean
        # Only while the machine moves (queued, or ended under idle_grace_s ago): idle, it can't crash
        # itself, the force is a hand (2026-11-21: moving the head by hand shut it down)
        self.idle_grace_s = float(config.get('idle_grace_s', 1.0))
        self._idle_said = False
        # A pull (-) past the limit must last crash_neg_s: a tap on the head is shorter (2026-11-21: <= 32 ms
        # past 110 g, <= 5 ms past 150 g); a push (+, the pen into something) still shuts down at once
        self.crash_neg_s = float(config.get('crash_neg_s', 0.12))     # hard boops: up to ~64 ms past 110 g
        self._over_since = None
        # LIT_GUARD G=: a low limit, either sign, travel too (BOOP_PARK), past it for guard_s: a snag lasts,
        # a tap (a boop during the park, 2026-11-21: -148 g shut it down) doesn't
        self.guard_s = float(config.get('guard_s', 0.15))
        # homing's own hold (2026-11-23): no taps there, only slow cable drift and single-sample spikes
        # (<= 16 g); at 0.15 s the right post reached -222 g before the stop, the left -79 g
        self.homing_guard_s = float(config.get('homing_guard_s', 0.05))
        self._guard_g = 0.0
        self._guard_until = 0.0     # until then (S=): a macro that fails half way can't leave it on
        # Boop (boop.py): a double tap on the head. In a live plot it pauses at the next piece of a stroke
        # (BOOP_CHECK fails), and a boop resumes; outside one it only says the grams
        self.boop = Boop(tap_g=float(config.get('boop_tap_g', 25.0)), gap_s=float(config.get('boop_gap_s', 0.6)))
        self.boops = 0
        self._boop_pending = False
        self._knife_seen = (-1.0, None, False)      # (when, carried, a knife): looked up once a second
        # Either sign: a side push can read - (-72 g by hand); outside docking real pulls stay above
        # -50 g (2026-11-19 logs). Railed samples (full scale, an open wire: 0.05-1 s in fast travel)
        # say nothing about the force: past rail_shutdown_s of them with a tool on, LIT is blind: shut down
        self.rail_shutdown_s = float(config.get('rail_shutdown_s', 3.0))
        # ... only with the head low (a pen may be on the paper). In travel (Z >= rail_travel_z) a rail
        # only holds the next arm or touch, up to rail_wait_s; then that G-code fails (the job stops)
        self.rail_travel_z = float(config.get('rail_travel_z', 4.0))
        self.rail_wait_s = float(config.get('rail_wait_s', 30.0))
        self._rail_said = False
        # Debug mode (2026-11-19): pens left in their holders are primed before they dry (PRIME_PEN, the
        # bands by the paper's edge), fineliners (the shortest `dry`) first, once a pen is past
        # prime_idle_at of its dry time and the machine idle for prime_idle_quiet s. PRIME_IDLE ON=1|0
        self.prime_idle = str(config.get('prime_idle', 'false')).strip().lower() in ('1', 'true', 'yes')
        self.prime_idle_at = float(config.get('prime_idle_at', 0.8))
        self.prime_idle_quiet = float(config.get('prime_idle_quiet', 60.0))
        self._prime_quiet_since = None
        self._priming = False
        self._prime_retry_at = 0.0
        # The probe (klipper/probe/*.cfg): the calibration's (a BLTouch, or the toolhead pointer) at
        # its configured offsets, the carriage empty. probe_pen: a carried pen triggers it too (the
        # head load cell), LRT_PROBE_TIP TIP=pen probes with the pen's tip (offsets 0)
        self.probe_margin = float(config.get('probe_margin', MOVE_Z_MARGIN))
        self.probe_pen = str(config.get('probe_pen', 'false')).strip().lower() in ('1', 'true', 'yes')
        # The first touch after a descent over probe_drop_above mm is dropped: the head's flex drifts
        # with Z, LIT re-zeroes only standing still (2026-11-16: from Z7-8 it fired in the air 5.4 mm down)
        self.probe_drop_first = str(config.get('probe_drop_first', 'true')).strip().lower() in ('1', 'true', 'yes')
        self.probe_drop_above = float(config.get('probe_drop_above', 1.0))
        # A touch counts once the next one, from sample_retract_dist above it, agrees within probe_agree mm
        # (2026-11-28: after a pick the first slow descents read a +/-8 g jolt ~0.2 mm in, 0.85 mm over the
        # paper: PRIME_PEN wiped in the air; the paper repeats to ~0.02). Not a press-and-feel check: how
        # much a press pushes back depends on where the head is (the Z axis' play, GEOMETRY.md). 0: off.
        # A probe's touch holds probe_sustain ms over LIT's threshold before it counts (LIT's band trip,
        # armed by LIT_ARM PROBE=1 in [probe]'s activate_gcode): slow descents ratchet, builds over the
        # threshold for <= ~30 ms then a snap (2026-11-28); contact stays. Each result is put back by
        # speed x probe_sustain, so touches read as before. 0: the plain threshold, at once.
        self.probe_sustain = float(config.get('probe_sustain', 40.0))
        # PROBE_XY the same way (its SUSTAIN=): 2026-12-08 the cell read sd 0.9 g moving sideways at 2 mm/s,
        # peaks to 3-5 g, and 41 of 57 side contacts tripped the plain 2 g in the air (no force held after
        # the stop). On those traces 2 g held 30 ms tripped none; a wall (30-40 g/mm) trips ~0.06 mm later
        self.probe_xy_sustain = float(config.get('probe_xy_sustain', 30.0))
        self.probe_agree = float(config.get('probe_agree', 0.1))
        self.probe_agree_tries = int(config.get('probe_agree_tries', 4))
        # Off by default (2026-11-28 later): slow descents ratchet (+3..+9 g builds, -8..-16 g snaps, every
        # ~0.4 mm of Z: stick-slip on the cell's tool side), so retouches kept tripping in the air too
        self.probe_agree_on = str(config.get('probe_agree_on', 'false')).strip().lower() in ('1', 'true', 'yes')
        self._last_touch_z = None
        self.probe_xy = None        # PROBE_XY's last contact
        self.guard = None           # GUARDED_MOVE's last result
        self._lit_rows = []         # LIT's samples for the limn/dump_lit API clients, until the next batch
        self.lit_dump = None
        if self.lit:
            try:
                from .. import bulk_sensor      # Klipper's (klippy/extras), not in the tests
            except ImportError:
                bulk_sensor = None
            if bulk_sensor is not None:
                self.lit_dump = bulk_sensor.BatchBulkHelper(self.printer, self._lit_batch, self._lit_dump_start,
                                                            self._lit_dump_stop, batch_interval=0.05)
                self.lit_dump.add_mux_endpoint('limn/dump_lit', 'sensor', 'lit',
                                               {'header': ['t', 'g', 'flags', 'n', 'x', 'y', 'z', 'v']})
        self._probe_tips = {}       # {tip: (x, y, z) offsets}, klippy:connect
        self.probe_tip = None
        self._dock_busy = False
        self._crashed = False
        # K powered longer than k_off_s -> off: its moves last ~3 s, held on it overheats (2026-11-22:
        # a refused jog left it on, the macros' ENABLE=0 never ran); 0: never
        self.k_off_s = float(config.get('k_off_s', 15.0))
        self._k_on_since = None
        # Maintenance (maintenance.py): the level the panels show, a motion lock with locked / offline
        start = getattr(self.printer, 'get_start_args', dict)()
        path = config.get('maintenance_file', None) or os.path.join(
            os.path.dirname(start.get('config_file', '') or ''), MAINT_FILE)
        self.maint = Maintenance(os.path.expanduser(path), config.get('maintenance_default', 'dev'))
        self.maint.load()
        # MOTOR_TUNE (motor_tune.py): the X/Y motors play tunes. A move tune keeps the head inside
        # motor_tune_area (x0, y0, x1, y1: the bed, short of the holders' keep-out at X 112) and at Z
        # motor_tune_min_z or higher. Shakes: the Melzi's 250 kbaud link carries ~motor_tune_link_bytes a
        # second (a fmart melody at ~12.5 KB/s played clean, a sine one flooded it), and a tune may queue
        # motor_tune_link_backlog bytes beyond that at most (a short high chirp; a long one: refused)
        self.tune_area = tuple(float(v) for v in config.get('motor_tune_area', '5, 5, 110, 172').split(','))
        if len(self.tune_area) != 4:
            raise config.error("motor_tune_area: x0, y0, x1, y1")
        self.tune_min_z = float(config.get('motor_tune_min_z', 6.))
        self.tune_link = float(config.get('motor_tune_link_bytes', 13000.))
        self.tune_backlog = float(config.get('motor_tune_link_backlog', 3000.))
        self.tune_accel = float(config.get('motor_tune_accel', 3000.))
        self.tune_full_steps = int(config.get('motor_tune_full_steps', 200))    # stepper_x/y's full_steps_per_rotation
        # Z as a third voice (V3): its full step (0.5 mm lead / 200: printer.cfg writes Z in 1/16 steps as
        # "microsteps: 1"), how far a moved note may take it either way, its accel (max_z_accel)
        self.tune_z_full_step = float(config.get('motor_tune_z_full_step', 0.0025))
        self.tune_z_reach = float(config.get('motor_tune_z_reach', 1.0))
        self.tune_z_accel = float(config.get('motor_tune_z_accel', 100.))
        self.tune_z_max_v = float(config.get('motor_tune_z_max_v', 4.8))     # under max_z_velocity (5): B6b 4.66
        # MOTOR_SING ON=1 (saved: motor_sing): SING_MOVE travels sing into their stops, a motif note this
        # many seconds a beat; MOTOR_CHIRP plays on the motors instead of its ELSE= piezo macro
        self.sing_beat = float(config.get('motor_sing_beat', 0.16))
        self.motors = MotorPlayer(self.printer)
        if self.lit:
            self.lit.on_sample = self._on_force
            self.lit.on_rail = self._watch_rail
        self.strip_segments = parse_segments(config.get('lit_holder_pixels', ''))   # {tool: range} on LIT's strip
        self.strip_len = max((r.stop for r in self.strip_segments.values()), default=0)
        self._strip_sent = None
        self.buzzer_address = int(config.get('lit_buzzer_address', hex(BUZZER_ADDRESS)), 0)
        addresses = [int(a, 0) for a in config.get('buzzer_addresses', '').split(',') if a.strip()] \
            or [self.buzzer_address]
        bus = config.get('buzzer_i2c_bus', 'lit').strip().lower()
        if bus == 'mcp2221':
            self.buzzers = Buzzers(self.reactor, Mcp2221(), addresses)
        elif bus != 'lit':
            self.buzzers = Buzzers(self.reactor, Bus(int(bus)), addresses)
        elif self.lit:
            self.buzzers = Buzzers(self.reactor, LitBus(self.lit), addresses, ready=self.lit.connect,
                                   player=self.lit.tune)
        else:
            self.buzzers = None
        self.vacuum = None
        vac = config.get('vacuum_sensor_address', None)
        if vac is not None:
            if not self.lit:
                raise config.error("vacuum_sensor_address needs lit_serial (the sensor is on LIT's Qwiic port)")
            self.vacuum = Vacuum(self.reactor, Bmp280(LitBus(self.lit), int(vac, 0)), self._vacuum_fans,
                                 say=self.gcode.respond_info)
        bus = config.get('tool_holder_i2c_bus', None)
        if bus is not None:
            if bus.strip().lower() == 'lit':
                if not self.lit:
                    raise config.error("tool_holder_i2c_bus: lit needs lit_serial")
                bus = LitBus(self.lit)
            else:
                bus = Bus(int(bus))
            self._attach_holder(ToolHolder(
                self.reactor, bus, parse_pins(config.get('tool_holder_pins', HOLDER_PINS)),
                int(config.get('tool_holder_address', '0x20'), 0),
                int(config.get('tool_holder_tag_address', '0x24'), 0),
                say=self.gcode.respond_info))
            self.tool_macros = parse_macros(config.get('tool_holder_macros', HOLDER_MACROS))
            self.tag_retries = config.getint('tool_holder_tag_retries', 2)
            self.dry_idle = float(config.get('tool_dry_idle', 600))
            config.get('tool_dry_printing', None)      # no longer used: the clocks stop while printing
            self.dry_beep = float(config.get('tool_dry_beep', 60))
            self.dry_pens = os.path.expanduser(config.get('tool_dry_pens', PENS_FILE))
            self.scan_idle = float(config.get('tool_holder_scan_idle', 1.0))
            self.scan_printing = float(config.get('tool_holder_scan_printing', 5.0))
            self.manual_window = float(config.get('manual_dock_window', MANUAL_WINDOW))
            self.manual_x_max = float(config.get('manual_dock_x_max', MANUAL_X_MAX))
            self.fsr_map_dir = config.get('fsr_map_dir', '~/printer_data/logs/fsr-maps')


        for name, handler, desc in (
            ('MAINTENANCE', self.cmd_MAINTENANCE,
             "MAINTENANCE [LEVEL=off|dev|locked|offline] [BY=] [NOTE=]: the maintenance level (the panels' stripes); "
             "locked and offline refuse all motion (XYZ, homing, K, FORCE_MOVE, the beam servo) until dev or off. "
             "Kept over restarts (limn-maintenance.json by printer.cfg). No LEVEL: say it"),
            ('LRT_CONNECT', self.cmd_CONNECT, "Connect to the Dock"),
            ('LRT_DISCONNECT', self.cmd_DISCONNECT, "Disconnect from the Dock"),
            ('LRT_READ_BED_ID', self.cmd_READ_BED_ID, "Read which bed is on the plotter"),
            ('LRT_MESH_CALIBRATE', self.cmd_MESH_CALIBRATE,
             "LRT_MESH_CALIBRATE [IF_STALE=1]: meshes of the bed on the plotter, the whole bed without one"),
            ('LRT_MARKS', self.cmd_MARKS, "LRT_MARKS [RESET=1]: how full the sheet is (marks, purges), RESET: a new sheet"),
            ('LRT_MARK', self.cmd_MARK,
             "LRT_MARK [TRIM=] [Z=]: the carried pen draws the next test mark now. TRIM: the dz trim to try (mm "
             "past first touch, as DZ_TRIM; the tags have the calibration's, 0.3), Z: the pen-down G-code Z itself "
             "(1.0 as a plot; lower is deeper). Neither: as a calibration draws it"),
            ('LRT_WIPE', self.cmd_WIPE, "LRT_WIPE [RESET=1]: the wipe area's next slot, RESET: a fresh pad"),
            ('LRT_CALIBRATE', self.cmd_CALIBRATE,
             "LRT_CALIBRATE [PRESS=] [DZ_TRIM=] [MESH=1]: calibrate the bed with the reference tool (T4); PRESS: mm "
             "the FSR taps press at most; DZ_TRIM: mm the pens press past first touch at Z1, more is deeper (FSR, "
             "beds.py dz_trim; kept with the calibration, the pens take it); MESH=1: new "
             "meshes even when they are of the bed as it sits"),
            ('LRT_PROBE_TOOL', self.cmd_PROBE_TOOL,
             "LRT_PROBE_TOOL [PRESS=] [DZ_TRIM=]: measure the docked tool's offsets and write its tag; DZ_TRIM: "
             "this pen's own trim (default: the one the reference was calibrated with)"),
            ('LRT_FSR_Z', self.cmd_FSR_Z, "Jog the tool onto an FSR cell, report the contact z"),
            ('LRT_FSR_EDGE', self.cmd_FSR_EDGE, "Find an FSR cell edge with the tool"),
            ('LRT_FSR_MEASURE', self.cmd_FSR_MEASURE,
             "LRT_FSR_MEASURE [BED_Z=] [TIP=x,y] [Z=] [PRESS=]: measure the carried tool on the FSR "
             "like LRT_PROBE_TOOL, only report it"),
            ('LRT_FSR_MAP', self.cmd_FSR_MAP,
             "LRT_FSR_MAP [STEP=1.25] [MARGIN=1] [RISE=40] [DEPTH=0.02] [TIP=x,y] [REFINE=1]: touch the FSR spot by "
             "spot, which cell answers where: its layout, origin (refined by edge searches) and pitch, a picture in the "
             "logs (fsr-maps/)"),
            ('LRT_FSR_SURVEY', self.cmd_FSR_SURVEY,
             "LRT_FSR_SURVEY [CLEAR=1]: press every cell of the FSR with the carried tool (a felt tip), "
             "find the faulty and weak ones, the noise, an aim; saved and used by every measurement after"),
            ('LRT_FSR_CLEAN', self.cmd_FSR_CLEAN,
             "LRT_FSR_CLEAN: park the carried tool and wait for the FSR sheet to be wiped (before the probe "
             "touches it: ink holds the probe up)"),
            ('LRT_PROBE_TIP', self.cmd_PROBE_TIP,
             "LRT_PROBE_TIP [TIP=probe|pen]: what touches when Klipper probes: the configured probe (BLTouch or "
             "the toolhead pointer, the carriage empty) or the carried pen (offsets 0, probe_pen). None: report"),
            ('LRT_FSR_MATRIX', self.cmd_FSR_MATRIX,
             "LRT_FSR_MATRIX [SECONDS=1] [DEBUG=1]: the FSR arrays in matrix mode, what arrives per hop. Nothing moves"),
            ('LRT_CHAIN', self.cmd_CHAIN, "Show the MCUs on the chain and the link counters"),
            ('LRT_DEBUG', self.cmd_DEBUG, "LRT_DEBUG ON=0|1: show sensor data"),
            ('LIT_STATUS', self.cmd_LIT_STATUS, "LIT_STATUS: the head's load cell: force now, its flags"),
            ('LIT_TARE', self.cmd_LIT_TARE, "LIT_TARE: zero the head's load cell here (nothing touching)"),
            ('PROBE_XY', self.cmd_PROBE_XY,
             "PROBE_XY AXIS=X|Y DIR=1|-1 [DIST=1] [SPEED=0.5] [BACK=0.2] [G=2] [SUSTAIN=30] [AIR=2]: the carried pen "
             "moves sideways until LIT's touch line triggers, G grams held SUSTAIN ms (at most DIST mm, then an "
             "error); SUSTAIN=0, the plain G: a trip with no force held after the stop was in the air, on, AIR times "
             "at most; backs off BACK; the contact (and the force held) in printer.limn.probe_xy"),
            ('GUARDED_MOVE', self.cmd_GUARDED_MOVE,
             "GUARDED_MOVE [X=] [Y=] [Z=] [F=120] [MODE=band|pierce|above] [LO=0] [HI=40] [SUSTAIN=0 ms] [DRIFT=0 g/mm] [MIN=5] [DROP=1.5] "
             "[FLAT=300] [RISE=] [MAX=0] [ARM=0]: a move (machine mm, mm/min) LIT's touch line stops, all axes, "
             "within ms: band over HI, or under LO once it got there; pierce from MIN on a DROP from the highest, "
             "no RISE for FLAT ms, or over MAX; above over HI. ARM=1 tares first (still, nothing touching). The "
             "result in printer.limn.guard"),
            ('LIT_TRIP', self.cmd_LIT_TRIP,
             "LIT_TRIP MODE=off|band|pierce [LO= HI= SUSTAIN= RAMP=] [MIN= DROP= FLAT= RISE= MAX=]: LIT's touch line rule instead "
             "of the threshold, latched once it trips, until MODE=off or an arm (a probe's)"),
            ('LIT_GUARD', self.cmd_LIT_GUARD,
             "LIT_GUARD [G=40] [S=60]: the crash watch shuts down past G grams for guard_s (a snag, not a tap), "
             "either sign, in travel too, for S s at most (or until a BOOP_CHECK); no G: back to crash_g"),
            ('K_PUSH_LOCK', self.cmd_K_PUSH_LOCK,
             "K_PUSH_LOCK [DRY=1]: lock the key on the right key post (Y177 end), K stepping along (only the rest "
             "of the stroke when KEY_POSTS_SENSE read it); safe with a tool on. DRY=1: the moves, not done"),
            ('K_PUSH_UNLOCK', self.cmd_K_PUSH_UNLOCK,
             "K_PUSH_UNLOCK [DRY=1] [EMPTY=1]: open the key on the left key post (Y0 end), K stepping along; empty head "
             "only: EMPTY=1 once you looked, unless every holder has its tool"),
            ('KEY_POSTS_SENSE', self.cmd_KEY_POSTS_SENSE,
             "KEY_POSTS_SENSE [SIDE=auto|left|right] [EMPTY=1]: feel where the K rack is on a key post (K still): "
             "0 open .. 1 locked, sets _K_STATE when it's clear; left (the whole range) only with an empty head"),
            ('KEY_LOCK_CHECK', self.cmd_KEY_LOCK_CHECK,
             "KEY_LOCK_CHECK [MIN=]: with a tool on, feel how far the key is locked on the right key post; under "
             "the tool's `lock` (pens.toml, or MIN=) push the rest and feel again; fails if still short"),
            ('_HOMING_GUARD', self.cmd__HOMING_GUARD,
             "G28's: ON=1 arms LIT's guard at homing_guard_g for the homing (refuses with no cell reading, unless "
             "UNGUARDED=1), ON=0 takes it off"),
            ('_KEY_POSTS_HOMED', self.cmd__KEY_POSTS_HOMED,
             "After G28: the key post push that leaves K known (unlock with every tool home, else lock)"),
            ('KEY_POSTS_SURVEY', self.cmd_KEY_POSTS_SURVEY,
             "KEY_POSTS_SURVEY [SAVE=1 [FORCE=1]] [CLEAR=1] [EMPTY=1] [LOW=6] [G=20] [GF=10]: feel both key posts (empty head, K locked "
             "then open) and say their numbers (free Z, push Z, where the rack meets each screw, the zones, the "
             "stroke, the base's limit); SAVE=1 saves them over printer.cfg's key_posts_* (now and after restarts; "
             "FORCE=1 with !! problems, e.g. T4 too high while its holder is empty: the move guard refuses those moves), "
             "CLEAR=1 drops the saved ones"),
            ('KEY_POSTS_CHECK', self.cmd_KEY_POSTS_CHECK,
             "KEY_POSTS_CHECK STEP=stroke|stroke_open|left|right [LOW=7] [TOP=9.3] [G=20] [EMPTY=1]: setting the key "
             "posts up, empty head (EMPTY=1: you looked, a holder reads empty): stroke locks K at mid-Y "
             "(measure the rack's left stick-out), stroke_open opens it (again); "
             "left/right raise the rack under that screw until the cell feels it, then say the config; "
             "find_left/find_right [Z=9]: along Y to where the rack meets that screw: how far to turn it; "
             "base: T4's margin (the head's base on the right screw at T4's Z)"),
            ('_KEY_POSTS_CLEAR', self.cmd__KEY_POSTS_CLEAR,
             "G28's: a homed head next to a key post goes along Y out of its zone before Z homes up"),
            ('_KEY_POSTS_LOW', self.cmd__KEY_POSTS_LOW,
             "G28's: Z under both key posts once X homed, before Y homes (raw, offsets aside), the posts on or off"),
            ('_KEY_POSTS_K_CHECK', self.cmd__KEY_POSTS_K_CHECK,
             "Fails when K would move with the rack at a key post's height (K_LOCK / K_UNLOCK run it)"),
            ('BOOP_CHECK', self.cmd_BOOP_CHECK,
             "BOOP_CHECK: fails if a boop (a double tap on the head) came during a live plot; live.py pauses then"),
            ('BOOP_HANDS_OFF', self.cmd_BOOP_HANDS_OFF,
             "BOOP_HANDS_OFF [S=3] [G=15]: beeps S s down; fails if the force moves G grams meanwhile (a hand)"),
            ('LIT_RESET', self.cmd_LIT_RESET, "LIT_RESET: restart LIT (USB back in ~3 s, tared on boot); Klipper's "
                                               "start does it too"),
            ('LIT_ARM', self.cmd_LIT_ARM, "LIT_ARM [PROBE=1]: tare, then arm the touch line (before a probe; PROBE=1: "
             "a touch holds probe_sustain ms over the threshold, [probe]'s activate_gcode)"),
            ('LIT_THRESHOLD', self.cmd_LIT_THRESHOLD,
             "LIT_THRESHOLD G=3 [RELEASE=] [NEG=]: grams that trigger the touch line, release (default 0.7 G), "
             "NEG: a pull under -NEG g too (default + only)"),
            ('LIT_DEBUG', self.cmd_LIT_DEBUG,
             "LIT_DEBUG [ON=0|1] [EVERY=0.5]: a console line with the force every EVERY s"),
            ('LIT_LOG', self.cmd_LIT_LOG,
             "LIT_LOG [START=1|0] [NAME=] [RAW=0|1]: every sample, with where the toolhead was, to "
             "logs/limn-cell/<NAME>.jsonl (100/s while it runs; RAW=1: LIT's own 600/s, unaveraged, numbered)"),
            ('LIT_TONE', self.cmd_LIT_TONE,
             "LIT_TONE [F=2000] [MS=100] [GAP=0] [ADDR=0x1e]: a Modulino buzzer (voice 1's unless ADDR) plays F Hz for MS ms, then GAP ms of silence, timed on the motion queue (M300 uses it)"),
            ('BUZZ_TUNE', self.cmd_BUZZ_TUNE,
             "BUZZ_TUNE V1=D5:535:65,Cs5:130,.. [V2=..] [OCT1=0] [OCT2=0]: a tune, each voice on its own buzzer "
             "(buzzer_addresses), NAME:MS[:GAP] notes (A4, Cs5 or Hz; R: a rest), OCTn moves a voice; timed on the "
             "motion queue like LIT_TONE"),
            ('MOTOR_TUNE', self.cmd_MOTOR_TUNE,
             "MOTOR_TUNE V1=D5:535:65,.. [V2=..] [V3=..] [OCTn=0] [MODE=shake|move] [MODEn=] [AMP=4] [AMPn=] "
             "[WAVE=tri|sine] [SWAP=0]: the motors play a tune, V1 on motor A (stepper_x), V2 on B (SWAP=1: the "
             "other way), V3 on Z, BUZZ_TUNE's notes. shake: in place, AMP microsteps (the volume; 16 = a full step, "
             "very loud), a tone from ~A4 up; move: the head travels (homed, at motor_tune_min_z or higher, inside "
             "motor_tune_area; Z within motor_tune_z_reach), loud low notes; MODEn: that voice's own; BUZZ=..: a voice "
             "on the piezo, started with the motors ([BUZZOCT=0]). Ends where it began"),
            ('MOTOR_SING', self.cmd_MOTOR_SING,
             "MOTOR_SING [ON=0|1]: singing moves (SING_MOVE) and motor chirps (MOTOR_CHIRP) on or off, kept over "
             "restarts (motor_sing); no ON: say which"),
            ('SING_MOVE', self.cmd_SING_MOVE,
             "SING_MOVE [X=] [Y=] [Z=] F=6000 [NOTES=Eb4:1,G4:2] [BEAT=]: a G1 to X Y (or Z) at F; singing on, it "
             "sings NOTES (NAME[:beats]) into its end, each note at the speed that runs the busier motor at its "
             "pitch (a short leg: the motif all along it). Off, no NOTES or relative: the plain G1"),
            ('MOTOR_CHIRP', self.cmd_MOTOR_CHIRP,
             "MOTOR_CHIRP V1=Eb5:60,.. [V2=..] [V3=..] [AMP=4] [ELSE=<macro>]: singing on, the motors shake a short "
             "tune in place (BUZZ_TUNE's notes); off, locked, or one they can't play: ELSE (the piezo) instead. "
             "Never an error"),
            ('LIT_BUZZER_ADDRESS', self.cmd_LIT_BUZZER_ADDRESS,
             "LIT_BUZZER_ADDRESS NEW=0x1f [OLD=0x1e]: move a Modulino on LIT's Qwiic port to another I2C address"),
            ('NIGHT', self.cmd_NIGHT,
             "NIGHT: limn's lights off (dock strip, UI matrix, key panels); a key, a pad, a boop, any motion or WAKE "
             "brings them back. Klipper going idle turns it on (night_when_idle)"),
            ('WAKE', self.cmd_WAKE, "WAKE: limn's lights back on after NIGHT"),
            ('LIT_PX', self.cmd_LIT_PX,
             "LIT_PX [FIRST=0] COLORS=ff0000,00ff00 | OFF=1: the indockator strip on LIT, from strip pixel FIRST (capped at 0.2)"),
            ('LIT_SERVO', self.cmd_LIT_SERVO,
             "LIT_SERVO US=1500 MS=500: the beam slide's servo on LIT (continuous: US sets speed and direction), for MS ms, then off"),
            ('LIT_QWIIC_SCAN', self.cmd_LIT_QWIIC_SCAN,
             "LIT_QWIIC_SCAN: the addresses on LIT's Qwiic port (0x20 holders, 0x1e buzzer), the 0x24 tag reader not probed"),
            ('VACUUM_STATUS', self.cmd_VACUUM_STATUS,
             "VACUUM_STATUS: the vacuum bed: fans, suction (the room's pressure read with the fans off 5 s - "
             "the chamber's), the chamber's pressure and temperature"),
            ('TOOL_PICK', self.cmd_TOOL_PICK,
             "TOOL_PICK T=41 [PUSH=0.3] [SECOND=auto|holder|air]: take the tool out of its holder, guarded by "
             "LIT: in along X, the nudge, lock 1 (the grab), lock 2 in the air or, a pogo tool, in the holder. "
             "The motion of DOCK; the macro keeps the checks and variables"),
            ('TOOL_RETURN', self.cmd_TOOL_RETURN,
             "TOOL_RETURN T=41 [DEPTH=0] [OPEN=holder|approach] [UNLOCK_AT=] [SEAT=1]: put the carried tool back into "
             "its holder: in at the carried Z (force read at 5 and 1.5 mm before the lock X), the key open UNLOCK_AT mm "
             "before the lock X (none: at the switch; OPEN=approach: before going in), until the holder's switch, on to "
             "the lock X (SEAT=0: DEPTH mm on), out. "
             "The motion of UNDOCK"),
            ('TOOL_HOLDER_ADJUST', self.cmd_TOOL_HOLDER_ADJUST,
             "TOOL_HOLDER_ADJUST T=41 [X=] [Y=] [Z=] [ZC=]: move a holder's lock X, Y, Z (empty head) or carried Z by "
             "these mm, from what was seen (2026-12-06: 41's head didn't mate before locking, +1.2 X). Saved as "
             "dock_holders, as a calibration is"),
            ('TOOL_HOLDER_CALIBRATE', self.cmd_TOOL_HOLDER_CALIBRATE,
             "TOOL_HOLDER_CALIBRATE T=41 [Y=] [Z=] [X=] [PROOF=1] [RESET=1]: find the holder's Y, Z, lock X "
             "(X: a guess of it) and carried Z with the head's cell, from the given or current values within "
             "~2 mm; the tool in its holder, none carried. PROOF=1 picks it up and puts it back. Saved as "
             "dock_holders (over _DOCK_HOME's); RESET=1 drops this holder's"),
            ('TOOL_HOLDERS', self.cmd_TOOL_HOLDERS, "Show which tool holders have their tool"),
            ('TOOL_HOLDER_CHECK', self.cmd_TOOL_HOLDER_CHECK,
             "TOOL_HOLDER_CHECK T=41 EXPECT=occupied|empty [ARM=1]: stop unless the holder is so"),
            ('TOOL_HANDOFF', self.cmd_TOOL_HANDOFF,
             "TOOL_HANDOFF [X=60 Y=60 Z=9 WAIT=8]: the carried tool into your hand (the key opens after WAIT s), "
             "then into its holder by hand: when a return fails"),
            ('TOOL_TAG_READ', self.cmd_TOOL_TAG_READ, "Read the carried tool's tag [MOVE=0]"),
            ('TOOL_TAG_WRITE', self.cmd_TOOL_TAG_WRITE,
             "TOOL_TAG_WRITE [DX= DY= DZ= NAME= REFERENCE=0|1 PEN= COLOR=rrggbb PUMP=mm PUMPS= PUMP_EVERY=mm] [MOVE=0]: write these to the "
             "carried tool's tag"),
            ('TOOL_TAGS', self.cmd_TOOL_TAGS, "The last tag read of each holder's tool (TOOL_SCAN reads them all)"),
            ('TOOL_CHANGE_PHASE', self.cmd_TOOL_CHANGE_PHASE,
             "TOOL_CHANGE_PHASE PHASE=engage|leave|idle: the tool change's step, for the LEDs"),
            ('TOOL_LEDS', self.cmd_TOOL_LEDS, "Redraw the tool holder and UI LEDs, show their states"),
            ('PRIME_IDLE', self.cmd_PRIME_IDLE,
             "PRIME_IDLE [ON=1|0] [AT=0.8] [QUIET=60]: debug mode: prime the pens left in their holders when "
             "idle, before they dry (fineliners first)"),
            ('TOOL_TAG_USE', self.cmd_TOOL_TAG_USE,
             "TOOL_TAG_USE [ON=0|1]: tags read or not (kept over restarts). Off: no read at the reader after a pick "
             "(RFID_READ, TOOL_SCAN, TOOL_TAG_READ skip it), no hand scans, any tool goes for a swap; the plot UI "
             "takes the pens as set by hand. No ON: says which"),
            ('TOOL_DRY', self.cmd_TOOL_DRY,
             "TOOL_DRY [RESET=1 [T=41]] [SILENCE=1] [ON=0|1]: how long each known pen has been out of its cap; "
             "ON=0: the pens are capped, the watch off (kept over restarts), ON=1: back on, the clocks afresh"),
            ('DOCK_MANUAL', self.cmd_DOCK_MANUAL,
             "Dock a tool by hand: hold its tag to the reader, then push it onto the carriage"),
            ('DOCK_CLEAR', self.cmd_DOCK_CLEAR, "The tool docked by hand is off the carriage: the dock is free again"),
            ('TOOL_SWAP', self.cmd_TOOL_SWAP,
             "TOOL_SWAP T=41 [PEN=] [COLOR=rrggbb] [NAME=] [CALIBRATE=1]: a pen by hand into a holder mid-plot: "
             "pauses until it is scanned and in, then resumes"),
            ('TOOL_PREPARE', self.cmd_TOOL_PREPARE,
             "TOOL_PREPARE [CALIBRATE=auto|0|1] [PRIME=0|1]: the carried pen before it plots: probed when its tag "
             "has no offsets, primed in the wipe area"),
            ('TOOL_PRIME', self.cmd_TOOL_PRIME, "TOOL_PRIME: the carried pen draws a zigzag in the wipe area"),
        ):
            if name in ACTIVITY_OF:
                handler = self._showing(ACTIVITY_OF[name], handler)
            self.gcode.register_command(name, handler, desc=desc)
        url = config.get('toolcam_url', 'http://127.0.0.1:4219').strip()
        self.toolcam = ToolCam(self.printer, url) if url else None
        if self.toolcam:
            self.toolcam.register(self.gcode)
            try:
                axes = axes_map(config.get('toolcam_imu_axes', 'y, -x, z'))
            except ValueError as e:
                raise config.error(f'[limn] toolcam_imu_axes: {e}')
            self.toolcam_imu = ToolcamImu(self.printer, self.toolcam, axes)
            self.printer.add_object('toolcam_imu', self.toolcam_imu)     # [resonance_tester] accel_chip
            self.toolcam_imu.register(self.gcode)
        self.printer.register_event_handler("klippy:connect", self._on_connect)
        self.printer.register_event_handler("klippy:ready", self._on_ready)
        self.printer.register_event_handler("klippy:shutdown", self._on_shutdown)
        self.night_when_idle = str(config.get('night_when_idle', 'true')).strip().lower() in ('1', 'true', 'yes')
        self.printer.register_event_handler("idle_timeout:idle", lambda pt: self._night_later(True))
        self.printer.register_event_handler("idle_timeout:printing", lambda pt: self._night_later(False))

    # Profile: in the [limn] section (SAVE_CONFIG), and in the saved variables
    # (`lrt_profile`, on disk at once): a calibration keeps over a restart without
    # SAVE_CONFIG. The saved variables win, they are written with every calibration.
    def _load_profile(self, config):
        profile = {}
        loaders = self._loaders()
        for key, load in loaders.items():
            value = config.get(key, None)
            if value:
                profile[key] = load(value)
        return profile

    def _loaders(self):
        return {
            'touch_params': json.loads,
            'ref_samples': lambda v: [ProbeValue(*pt) for pt in json.loads(v)],
            'ref_z_panel': lambda v: [ProbeValue(*pt) for pt in json.loads(v)],
            'ref_z_paper': json.loads,
            'fsr_ref': json.loads,
        }

    def _load_saved_profile(self):
        '''The profile in the saved variables over the config's (klippy:connect).'''
        saved = self._vars().get('lrt_profile')
        if not isinstance(saved, dict) or saved.get('version') != LRT_CONF_VERSION:
            return
        loaders = self._loaders()
        for key, value in saved.items():
            if key in loaders:
                try:
                    self.profile[key] = loaders[key](value)
                except (ValueError, TypeError) as e:
                    logging.info("[LRT] the saved %s doesn't load: %s", key, e)

    def _save_profile(self, update):
        self.profile.update(update)
        configfile = self.printer.lookup_object('configfile')
        configfile.set(self.name, 'version', LRT_CONF_VERSION)
        for key, value in update.items():
            configfile.set(self.name, key, json.dumps(value))
        saved = self._vars().get('lrt_profile')
        saved = dict(saved) if isinstance(saved, dict) and saved.get('version') == LRT_CONF_VERSION else {}
        saved.update({key: json.dumps(value) for key, value in update.items()}, version=LRT_CONF_VERSION)
        self._save_vars({'lrt_profile': saved})

    def calibrated(self, sensor):
        if sensor == 'rtp':
            return all(k in self.profile for k in RTP_KEYS)
        return 'fsr_ref' in self.profile

    # Dock lines
    def _on_connect(self):
        self._load_saved_profile()
        self._posts_load_survey()
        self._find_probe_tips()
        self._restore_meshes()
        if self.lit:
            if self.lit_reset_on_start and not self.lit.reset():
                self.gcode.respond_info("[LIT] no samples after its reset: LIT_STATUS, LIT_RESET")
            self.lit.connect()          # first: the holders may be on its Qwiic port
        if self.holder:
            self.holder.start()
        if self.vacuum:
            self.vacuum.start()
        if self.dock.connect():
            self.dock.send('read_bed_id()')

    def _on_shutdown(self):
        # A LIT_LOG running through a shutdown: FIRMWARE_RESTART then hung ~5 min (2026-11-23, the homing
        # guard's left-post test; the same test without a log restarted in 8 s). Close it
        if self.lit and self.lit.log:
            try:
                self.lit.log_stop()
            except Exception:
                logging.exception("[LIT] log not closed at shutdown")

    def _on_ready(self):
        self._guard_moves()
        self._guard_steppers()
        self.reactor.register_timer(self._maint_tick, self.reactor.NOW)
        if self.k_off_s:
            self.reactor.register_timer(self._k_tick, self.reactor.NOW)
        if self.holder:
            # The holders may have settled already, during startup: draw now anyway
            self._leds_from = self.reactor.monotonic()
            self._led_timer = self.reactor.register_timer(self._on_led_timer, self.reactor.NOW)
            self.reactor.register_callback(lambda e: self._probe_tag_reader())
            self.holder.start_scanning(self._scan_gate)
            self.reactor.register_timer(self._dry_tick, self.reactor.NOW)
            self._manual_restore()

    def _on_data(self, data):
        if not (isinstance(data, dict) and {'hop', 'kind', 'state', 'values'} <= data.keys()):
            logging.warning("[LRT] data line that is not a sample: %r", str(data)[:200])
            return
        if data['kind'] == KIND_LOAD and data['hop'] == 0:
            return                  # LIT's own load cell: lit.py has it
        sample = Sample(self.reactor.monotonic(), data['hop'], data['kind'], data['state'], data['values'])
        self.samples.add(sample)
        if self.debug and sample.state == S_SAMPLE:
            name = {FSR: 'FSR', RTP: 'RTP'}.get(sample.kind, sample.kind)
            self.gcode.respond_info(f"[LRT] {name} hop {sample.hop}: {sample.values}")

    def _on_bed_id(self, data):
        self.bed = data[0] if data[0] not in (None, 'NONE') else DEFAULT_BED
        live = f"live:{self._session}:{self.dock.connects}:{self._bed_lines}"
        self.placement = placement_key(data, live)

    def _on_bed_moved(self, kind, data):
        self._bed_lines += 1
        self.bed, self.placement = DEFAULT_BED, None
        self._fsr_last = None       # off the plotter, it may have been wiped
        if kind == 'bed_removed':
            self.gcode.respond_info("[LRT] The bed was removed: meshes and test marks start over")

    def _on_chain_report(self, kind, data):
        if self.reactor.monotonic() < self._chain_report_until:
            self.gcode.respond_info(f"[LRT] {kind}: {data}")

    def _on_log(self, kind, data):
        text = data.get('text', '') if isinstance(data, dict) else str(data)
        if kind == 'error' or 'error' in text:
            self.gcode.respond_info(f"[LRT] {kind}: {data}")

    # Helpers
    def _read_bed_id(self, gcmd):
        try:
            data = self.dock.request('read_bed_id()', 'read_bed_id', timeout=3)
        except (TimeoutError, ConnectionError) as e:
            gcmd.respond_info(f"[LRT] could not read the bed id ({e}): the basic bed, {DEFAULT_BED}")
            data = [None]
        self._on_bed_id(data)
        gcmd.respond_info(f"[LRT] Bed: {self.bed}")
        return self.bed

    def _bed(self, gcmd, sensor=None):
        bed = self._read_bed_id(gcmd)
        if bed not in BEDS:
            raise gcmd.error(f"[LRT] no calibration known for bed {bed}")
        if not BEDS[bed]['sensor']:
            raise gcmd.error(f"[LRT] bed {bed} has no sensor")
        if sensor and BEDS[bed]['sensor'] != sensor:
            raise gcmd.error(f"[LRT] needs a bed with the {sensor.upper()}, this is {bed}")
        return BEDS[bed]

    def _find_probe_tips(self):
        '''klippy:connect: the configured probe's offsets, and the pen's (0) with probe_pen.'''
        probe = self.printer.lookup_object('probe', None)
        helper = getattr(probe, 'probe_offsets', None)
        if helper is None:
            return
        self._probe_tips = {'probe': tuple(probe.get_offsets()[:3])}
        if self.probe_pen:
            self._probe_tips['pen'] = (0.0, 0.0, 0.0)
        self.probe_tip = 'probe'
        self._wrap_probe(probe)

    def _wrap_probe(self, probe):
        '''Each touch: one with a rail in it (LIT's reading at full scale, the line held touched) is
        no touch: lifted and done again, a second one an error (2026-11-19: rails in travel).
        probe_drop_first: one extra touch, dropped, when the probe comes down from higher than
        probe_drop_above over the last touch (or the first ever); re-touches after a retract count.
        PROBE DROP_FIRST=0: none (plot.xytouch's needle drops: on/off a rim, 0.3 deep, not 0.1 off).
        probe_agree: touched again from sample_retract_dist above until two in a row agree that close; the
        last is the answer (PROBE AGREE=0: one touch).'''
        session = getattr(probe, 'probe_session', None)
        if session is None or not hasattr(session, '_probe'):
            return
        touch = session._probe
        toolhead = self.printer.lookup_object('toolhead')

        def lift(gcmd):
            params = probe.get_probe_params(gcmd)
            toolhead.manual_move([None, None, toolhead.get_position()[2] + params['sample_retract_dist']],
                                 params['lift_speed'])

        def clean_touch(gcmd):
            lit = self.lit
            for attempt in (1, 2):
                if lit:
                    toolhead.wait_moves()   # a rail in the travel before it isn't one in the touch
                    self._wait_lit(gcmd, 'the touch')
                rails = lit.rails if lit else 0
                epos = touch(gcmd)
                if lit and self.probe_sustain > 0 and isinstance(epos, list) and len(epos) > 2:
                    # tripped probe_sustain ms after the force crossed: the contact was that much higher
                    epos[2] += probe.get_probe_params(gcmd)['probe_speed'] * self.probe_sustain / 1000.0
                if not lit or not self._railed_since(rails):
                    return epos
                z = toolhead.get_position()[2]
                if attempt == 2:
                    raise gcmd.error(f"[LRT] LIT's reading railed during two touches (Z{z:.2f}): the cell's wires? "
                                     f"LIT_DEBUG shows RAILED while it lasts")
                lift(gcmd)
                gcmd.respond_info(f"[LRT] touch at Z{z:.2f} dropped: LIT's reading railed during it")

        def agreed_touch(gcmd):
            '''Touches until two in a row agree within probe_agree; the last one is the answer.'''
            agree = self.probe_agree if gcmd.get_int('AGREE', int(self.probe_agree_on), minval=0, maxval=1) else 0.
            epos = clean_touch(gcmd)
            if agree <= 0:
                return epos
            z = toolhead.get_position()[2]
            for _ in range(self.probe_agree_tries):
                lift(gcmd)
                epos = clean_touch(gcmd)
                z, before = toolhead.get_position()[2], z
                if abs(z - before) <= agree:
                    return epos
                gcmd.respond_info(f"[LRT] touches at Z{before:.3f} and Z{z:.3f} differ by {abs(z - before):.3f} "
                                  f"(> {agree:g}): touched again")
            raise gcmd.error(f"[LRT] no two touches in a row agreed within {agree:g} mm in "
                             f"{self.probe_agree_tries + 1}, the last at Z{z:.3f} (PROBE AGREE=0 skips the check)")

        def _probe(gcmd):
            z0 = toolhead.get_position()[2]
            drop = gcmd.get_int('DROP_FIRST', 1, minval=0, maxval=1)
            if self.probe_drop_first and drop and (self._last_touch_z is None
                                                   or z0 - self._last_touch_z > self.probe_drop_above):
                clean_touch(gcmd)
                lift(gcmd)
                gcmd.respond_info(f"[LRT] first touch dropped (from Z{z0:.2f})")
            epos = agreed_touch(gcmd)
            self._last_touch_z = toolhead.get_position()[2]
            return epos
        session._probe = _probe

    def _railed_since(self, rails, wait=0.06):
        '''LIT railed after its count was `rails`, or is railed now. Waits for a sample sent after
        this moment (the edge comes at once, the stream every 40 ms), at most `wait` s.'''
        lit = self.lit
        now = self.reactor.monotonic()
        end = now + wait
        while lit.at < now and self.reactor.monotonic() < end:
            self.reactor.pause(self.reactor.monotonic() + 0.005)
        return lit.rails != rails or bool(lit.flags & RAIL)

    def _set_probe_tip(self, tip):
        '''Klipper's probe offsets to `tip`'s: bed_mesh and the probe read them on every probe.'''
        if tip == self.probe_tip or tip not in self._probe_tips:
            return
        helper = self.printer.lookup_object('probe').probe_offsets
        helper.x_offset, helper.y_offset, helper.z_offset = self._probe_tips[tip]
        self.probe_tip = tip

    def cmd_PROBE_TIP(self, gcmd):
        tip = gcmd.get('TIP', None)
        if tip is not None:
            tip = tip.lower()
            if tip not in self._probe_tips:
                raise gcmd.error(f"[LRT] no probe tip {tip}: {', '.join(self._probe_tips) or 'no probe'}"
                                 + ("" if self.probe_pen or tip != 'pen' else
                                    " (the pen probes only with probe_pen: True, a load-cell head)"))
            self._set_probe_tip(tip)
        offsets = self._probe_tips.get(self.probe_tip)
        gcmd.respond_info(f"[LRT] probe tip: {self.probe_tip}"
                          + (f", offsets {', '.join(f'{v:g}' for v in offsets)}" if offsets else ""))

    def _routine(self, gcmd, bed):
        self._set_probe_tip('probe')    # the routines probe the bed with the carriage empty
        machine = Machine(self.printer, gcmd)
        sensor = bed['sensor']
        cls = Rtp if sensor == 'rtp' else Fsr
        routine = cls(machine, self.dock, self.samples, bed[sensor])
        if sensor == 'fsr':
            routine.verbose = bool(gcmd.get_int('VERBOSE', 0))
            routine.debug = bool(gcmd.get_int('DEBUG', 0))
            routine.dz_trim_given = gcmd.get_float('DZ_TRIM', None, minval=-0.5, maxval=0.5)
            if routine.dz_trim_given is not None:
                routine.dz_trim = routine.dz_trim_given
            self._apply_survey(gcmd, routine)
            self._fsr_hooks(gcmd, routine)
        return routine

    def _apply_survey(self, gcmd, fsr):
        '''This sheet's survey (LRT_FSR_SURVEY), when there is one; SURVEY=0: the config alone.'''
        survey = (self._vars().get('lrt_fsr_survey') or {}).get(self.bed)
        if not survey or not gcmd.get_int('SURVEY', 1) or not hasattr(fsr, 'apply_survey'):
            return
        for hop, judged in survey.get('hops', {}).items():
            if int(hop) in fsr.arrays:
                fsr.apply_survey(int(hop), judged)
                if self._survey_said != (self.bed, survey.get('date')):
                    self._survey_said = (self.bed, survey.get('date'))
                    gcmd.respond_info(f"[LRT][Survey] going by the survey of {survey.get('date')}: "
                                      f"aim {judged.get('aim')}, not read {judged['faulty'] or 'none'}, "
                                      f"early {judged['early']}")

    def _showing(self, activity, handler):
        '''handler, with the UI matrix showing `activity` while it runs.'''
        def run(gcmd):
            was, self._activity = self._activity, activity
            self._request_leds()
            try:
                return handler(gcmd)
            finally:
                self._activity = was
                self._request_leds()
        return run

    def _wait_clean(self, fsr):
        '''fsr.wait_clean, the UI matrix asking for the wipe meanwhile (wiped: hands off now).'''
        def wiped():
            self._wipe_wait = 'wiped'
            self._request_leds()
        self._wipe_wait = 'wipe'
        self._request_leds()
        fsr.on_wiped = wiped
        try:
            fsr.wait_clean()
        finally:
            fsr.on_wiped = None
            self._wipe_wait = None
            self._request_leds()

    def _fsr_hooks(self, gcmd, fsr):
        '''A tool other than the one the FSR sheet last had waits for the sheet to
        be wiped first, so no pen gets another's ink (CLEAN=0: it doesn't).'''
        def before():
            carried = self._carried()
            # The taps press TAP_PRESS at most, less for a pen that may never press that much
            # (its `press_max`, pens.toml); PRESS= instead, when given (deeper too)
            self._pen_dry()
            pen = self._tags().get(str(carried), {}).get('pen')
            press = gcmd.get_float('PRESS', None, minval=0.05, maxval=0.5)
            if press is not None:
                fsr.press_cap, why = press, 'PRESS'
            elif pen in self._pens[3] and self._pens[3][pen] < TAP_PRESS:
                fsr.press_cap, why = max(0.05, self._pens[3][pen]), f'{pen} never presses more'
            else:
                fsr.press_cap, why = TAP_PRESS, 'the FSR\'s' if pen else 'the FSR\'s, its tag names no pen'
            gcmd.respond_info(f"[LRT] Tool {carried}: the taps press at most {fsr.press_cap:.2f}mm past contact ({why})")
            if self._fsr_last and carried != self._fsr_last and gcmd.get_int('CLEAN', 1):
                gcmd.respond_info(f"[LRT] The sheet last had tool {self._fsr_last}, now {carried}: wipe it first")
                self._wait_clean(fsr)

        def after():
            self._fsr_last = self._carried()

        fsr.before_measure, fsr.after_measure = before, after

    def _wipe_sheet(self, gcmd, bed, routine=None):
        '''The carried tool parked, wait for the FSR sheet to be wiped by hand (fsr.py, wait_clean).'''
        try:
            self._wait_clean(routine or self._routine(gcmd, bed))
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        self._fsr_last = None

    def _clean_for_probe(self, gcmd, routine=None):
        '''The probe is about to touch the FSR sheet: ink a tool's taps left on it can hold
        the probe up, the sheet reads high (the user's point, 2026-10-12). Wiped first when a
        tool touched it since it was last wiped (CLEAN=0: not). Unknown after a restart.'''
        bed = BEDS.get(self.bed)
        if not self._fsr_last or not bed or bed['sensor'] != 'fsr' or not gcmd.get_int('CLEAN', 1):
            return
        gcmd.respond_info(f"[LRT] Tool {self._fsr_last} left ink on the FSR sheet and the probe touches it next: "
                          f"wipe it first")
        self._wipe_sheet(gcmd, bed, routine)

    # Meshes: of this placement of the bed (placement.py)
    def _bed_meshes(self, gcmd):
        '''The meshes of the bed on the plotter, the whole bed without one.'''
        if self.bed == 'NONE':
            return NO_BED_MESHES
        if self.bed not in BEDS:
            raise gcmd.error(f"[LRT][Mesh] no meshes known for bed {self.bed}: not probing a bed "
                             f"we don't know the shape of")
        return BEDS[self.bed]['meshes']

    def _restore_meshes(self):
        '''klippy:connect: the meshes of the saved variables that bed_mesh lost (a restart
        without SAVE_CONFIG), back into its profiles. Whether they still fit the bed as it
        sits is _stale_meshes' to say: the placement and their fingerprints.'''
        bed_mesh = self.printer.lookup_object('bed_mesh', None)
        store = getattr(getattr(bed_mesh, 'pmgr', None), 'profiles', None)
        if store is None:
            store = getattr(bed_mesh, 'profiles', None)       # (the tests' bed_mesh)
        data = self._vars().get('lrt_mesh_data')
        taken = (self._vars().get('lrt_meshes') or {}).get('profiles') or {}
        if not isinstance(store, dict) or not isinstance(data, dict):
            return
        for name, profile in data.items():
            if not isinstance(profile, dict) or not profile.get('points'):
                continue
            # Missing, or an older one (SAVE_CONFIG'd before): the one taken last instead
            mine = mesh_fingerprint(profile)
            if name not in store or (mesh_fingerprint(store[name]) != taken.get(name) == mine):
                store[name] = profile
                logging.info("[LRT][Mesh] %s put back from the saved variables", name)

    def _mesh_profiles(self):
        bed_mesh = self.printer.lookup_object('bed_mesh', None)
        if bed_mesh is None:
            return {}
        return bed_mesh.get_status(self.reactor.monotonic()).get('profiles', {})

    def _stale_meshes(self, names):
        return stale_meshes(self._vars().get('lrt_meshes'), self.placement, self._mesh_profiles(), names)

    def _empty_holders(self):
        '''The holders without their tool now, empty when they can't be read.'''
        if not self.holder:
            return set()
        try:
            return self.holder.tools - self.holder.sample()
        except (OSError, RuntimeError):
            return set()

    def _key_open(self):
        '''The tool lock's endstop triggers with the key fully open: nothing is locked
        on the carriage. None: no such endstop.'''
        query = self.printer.lookup_object('query_endstops', None)
        for endstop, name in getattr(query, 'endstops', ()):
            if name == KEY_ENDSTOP:
                return bool(endstop.query_endstop(self.printer.lookup_object('toolhead').get_last_move_time()))
        return None

    def _guess_carried(self, gcmd, tag):
        '''Before the probe touches the bed: a pen on the carriage would run into the bed,
        or, over the FSR, into the holders. With no tool saved as carried, the key
        locked and only one holder empty, that tool is taken as the carried one, so
        UNDOCK puts it away: undocking it with nothing on the carriage makes the same
        moves as docking, and its holder check stops there. With the key open nothing
        is guessed: an empty carriage is up to whoever emptied it.
        -> the tool on the carriage, 0: none.'''
        empty = self._empty_holders()
        if len(empty) == 1 and not self._carried() and not self._key_open():
            tool, = empty
            gcmd.respond_info(f"[LRT]{tag} Holder {tool} is empty and no tool is saved as carried: "
                              f"taking {tool} as the one on the carriage, to put it away")
            self._save_vars({'currently_docked_tool': tool})
        return self._carried()

    def _run_meshes(self, gcmd, meshes, rebase=True):
        '''Takes the meshes -> the tool that was on the carriage, 0: none. With `rebase`,
        the calibration's bed z too, see _rebase(). BED_MESH_CALIBRATE
        (limn.cfg) puts it away first, see _guess_carried().'''
        key = self.placement
        if key is None:
            raise gcmd.error("[LRT][Mesh] the bed has only just been placed, try again in a moment")
        carried = self._guess_carried(gcmd, '[Mesh]')
        self._set_probe_tip('probe')
        surface = (BEDS.get(self.bed) or {}).get('fsr', {}).get('surface_mesh')
        if any(m['profile'] == surface for m in meshes):
            self._clean_for_probe(gcmd)
        all_tops = dict(self._vars().get('lrt_mesh_tops') or {})
        tops = dict(all_tops.get(self.bed) or {})
        default = self._horizontal_move_z()
        probe = self.printer.lookup_object('probe', None)
        for mesh in meshes:
            gcmd.respond_info(f"[LRT][Mesh] Starting mesh calibration with profile={mesh}")
            top = tops.get(mesh['profile']) if probe else None
            move_z = mesh_move_z(top, probe.get_offsets()[2] if probe else 0.0, default, self.probe_margin)
            travel = ""
            if move_z < default:
                gcmd.respond_info(f"[LRT][Mesh] {mesh['profile']}: travel at Z{move_z:.2f}, the probe "
                                  f"{self.probe_margin:g}mm over its last mesh's highest point")
                travel = f" HORIZONTAL_MOVE_Z={move_z:.2f}"
            if 'origin' in mesh:
                x0, y0 = mesh['origin']
                w, h = mesh['size']
                self.gcode.run_script_from_command(
                    f"BED_MESH_CALIBRATE PROFILE={mesh['profile']} mesh_min={x0},{y0} "
                    f"mesh_max={x0 + w},{y0 + h} probe_count={mesh['probe_count']}{travel}")
            else:
                self.gcode.run_script_from_command(f"BED_MESH_CALIBRATE PROFILE={mesh['profile']}{travel}")
        if rebase and self.bed in BEDS and self.calibrated(BEDS[self.bed]['sensor']):
            self._rebase(gcmd, BEDS[self.bed])
        self._read_bed_id(gcmd)
        if self.placement != key:
            raise gcmd.error("[LRT][Mesh] the bed moved while it was meshed, LRT_MESH_CALIBRATE again")
        profiles = self._mesh_profiles()
        for m in meshes:
            points = (profiles.get(m['profile']) or {}).get('points')
            if points:
                tops[m['profile']] = round(max(float(v) for row in points for v in row), 3)
        all_tops[self.bed] = tops
        self._save_vars({'lrt_mesh_tops': all_tops})
        self._save_vars({'lrt_meshes': {'placement': key, 'profiles': {
            m['profile']: mesh_fingerprint(profiles.get(m['profile'])) for m in meshes}}})
        # The meshes themselves, put back after a restart without SAVE_CONFIG (_restore_meshes).
        # As plain dicts and lists: SAVE_VARIABLE reads its value back as a Python literal, and
        # bed_mesh's mesh_params is an OrderedDict ("Unable to parse", 2026-10-07)
        try:
            self._save_vars({'lrt_mesh_data': json.loads(json.dumps(
                {m['profile']: profiles[m['profile']] for m in meshes if m['profile'] in profiles}))})
        except Exception as e:                  # only a convenience: never stop the meshing for it
            logging.warning("[LRT][Mesh] the meshes weren't saved in the variables: %s", e)
            gcmd.respond_info(f"[LRT][Mesh] the meshes weren't kept over a restart ({e}): SAVE_CONFIG keeps them")
        gcmd.respond_info("[LRT][Mesh] Done (kept over a restart, the saved variables)")
        return carried

    def _horizontal_move_z(self):
        '''bed_mesh's horizontal_move_z as configured (Klipper's default 5).'''
        settings = self.printer.lookup_object('configfile').get_status(self.reactor.monotonic())['settings']
        return float(settings.get('bed_mesh', {}).get('horizontal_move_z', 5.0))

    def _rebase(self, gcmd, bed):
        '''The bed moved: the calibration's bed z (the probe, the carriage empty) again.
        The reference tool in its holder, tagged so: its points too, a full calibration.
        Without it the reference points stay: a tool probed now is a little off in XY
        by how far the bed moved, but still in step with the other tools in Z.'''
        routine = self._routine(gcmd, bed)
        run = self.gcode.run_script_from_command
        run("UNDOCK")                   # the probe touches: nothing lower on the carriage
        run("_CLEAR_OFFSETS")
        try:
            bed_z = routine.probe_bed_z()
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        why = self._no_reference(gcmd)
        if not why:
            run(f"DOCK T={REFERENCE_TOOL}")
            if not self.tag.get('ok'):
                why = f"its tag didn't read ({self.tag.get('error')})"
            elif not self.tag.get('reference'):
                why = f"its tag ({self.tag.get('name')}) isn't the reference's (TOOL_TAG_WRITE REFERENCE=1)"
            else:
                try:
                    self._save_profile(routine.calibrate_reference(bed_z))
                except ROUTINE_ERRORS as e:
                    raise gcmd.error(str(e))
                gcmd.respond_info(f"[LRT] Calibrated again with the reference tool {REFERENCE_TOOL} (saved)")
            run("UNDOCK")
            if not why:
                return
        self._save_profile(routine.bed_z_update(self.profile, bed_z))
        gcmd.respond_info(f"[LRT] New bed z only, the reference tool {REFERENCE_TOOL} can't calibrate: {why}. "
                          f"Tools probed now may be a little off in XY (saved)")

    def _no_reference(self, gcmd):
        '''Why the reference tool can't be docked to read its tag, None when it can.'''
        if not self.holder:
            return "no tool holders to find it and read its tag"
        try:
            if REFERENCE_TOOL not in self.holder.sample():
                return f"holder {REFERENCE_TOOL} is empty"
        except (OSError, RuntimeError) as e:
            return f"can't read the holders ({e})"
        return None

    def _ensure_meshes(self, gcmd):
        '''Meshes the bed again when its meshes aren't of the bed as it sits, then
        takes the carried tool back. The tools' tags stay as they are.'''
        meshes = self._bed_meshes(gcmd)
        stale = self._stale_meshes([m['profile'] for m in meshes])
        if not stale:
            return
        gcmd.respond_info(f"[LRT][Mesh] Meshing the bed again first: {'; '.join(stale)}")
        carried = self._run_meshes(gcmd, meshes)
        if carried:
            self.gcode.run_script_from_command(f"DOCK T={carried}")

    # Test marks (marks.py), where the last one ended, per placement of the bed
    def _marks_record(self):
        '''lrt_marks of this placement, {} when the bed was placed since (a new sheet).'''
        record = self._vars().get('lrt_marks')
        if self.placement is None or not record or record.get('placement') != self.placement:
            return {}
        return record

    def _sheet_status(self):
        bed = BEDS.get(self.bed) or {}
        if 'marks' not in bed:
            return None
        return {'bed': self.bed, **marks.sheet_status(bed['marks'], self._marks_record())}

    def _draw_test_mark(self, gcmd, bed, pen_z=marks.PEN_Z, note=''):
        '''The carried pen's turn on the sheet: its purge, then its test mark. A full sheet
        doesn't stop it (the pens go on over its first slots): it says so, and the UI too.'''
        if 'marks' not in bed:
            return
        why = []
        try:
            self._read_bed_id(gcmd)
        except self.gcode.error as e:
            why.append(str(e))
        if not self._carried():
            why.append("no tool on the carriage")
        why += self._stale_meshes(['lrt_paper'])
        paper = self._mesh_profiles().get('lrt_paper')
        record = self._marks_record()
        full = marks.sheet_status(bed['marks'], record)['full']
        if not why:
            strokes, after, said = marks.plan(bed['marks'], record, self._carried())
            svv = self._vars()
            offsets = tuple(float(svv.get(k, 0) or 0) for k in ('tool_offset_x', 'tool_offset_y', 'tool_offset_z'))
            why += marks.problems(strokes, offsets, mesh_bounds(paper))
        if why:
            gcmd.respond_info(f"[LRT][Mark] Not drawing the test mark: {'; '.join(why)}")
            return
        if full:
            gcmd.respond_info(f"[LRT][Mark] !! The sheet is full ({' and '.join(full)}): drawing over its first "
                              f"slots. A new sheet, then LRT_MARKS RESET=1")
        self._sheet_activity = 'mark'
        self._request_leds()
        try:
            marks.draw(Machine(self.printer, gcmd), strokes, pen_z)
        finally:
            self._sheet_activity = None
            self._request_leds()
        self._save_vars({'lrt_marks': {'placement': self.placement, **after}})
        self._request_leds()
        gcmd.respond_info(f"[LRT][Mark] Drawn: {said}, the pen at Z{pen_z:.2f}{note}")

    def _tags_trim(self, bed):
        '''The dz trim the tags were written with (the FSR calibration's), None off an FSR bed.'''
        if bed['sensor'] != 'fsr':
            return None
        return float(self.profile.get('fsr_ref', {}).get('dz_trim', bed['fsr'].get('dz_trim', 0.0)))

    def cmd_MARK(self, gcmd):
        '''The carried pen draws the next test mark now, at Z1 (as a plot) or deeper/shallower to
        try a trim. A pen's tag dz is its first touch over the probe's z less the trim, and Z1 with it
        presses `trim` past first touch; so a trim t is Z1 - (t - the tags' trim). Z= sets it as is.'''
        bed = self._bed(gcmd)
        trim, z = gcmd.get_float('TRIM', None, minval=-0.5, maxval=1.0), gcmd.get_float('Z', None)
        if trim is not None and z is not None:
            raise gcmd.error("[LRT][Mark] TRIM= or Z=, not both")
        note = ''
        if trim is not None:
            written = self._tags_trim(bed)
            if written is None:
                raise gcmd.error(f"[LRT][Mark] TRIM= is for an FSR bed's tags; this is {self.bed}: Z= instead")
            z = marks.PEN_Z - (trim - written)
            note = f" (a trim of {trim:.2f}: the tags have {written:.2f})"
        z = marks.PEN_Z if z is None else z
        if not 0.3 <= z <= 2.0:
            raise gcmd.error(f"[LRT][Mark] the pen at Z{z:.2f} is out of 0.3 .. 2.0 (Z1 is a plot's)")
        self._draw_test_mark(gcmd, bed, z, note)

    # The wipe area (beds.py `wipe`): slots used one after another, per placement of the bed
    def _wipe(self):
        bed = BEDS.get(self.bed) or {}
        return bed.get('wipe')

    def _wipe_status(self):
        w = self._wipe()
        if not w:
            return None
        n = len(wipe_slots(**w))
        i = next_mark(self._vars().get('lrt_wipe'), self.placement)
        return {'bed': self.bed, 'enabled': bool(w.get('enabled')), 'next': i, 'slots': n, 'full': i >= n}

    def _draw_wipe(self, gcmd, what):
        '''One slot of the wipe area with the carried tool: a prime (zigzag) or a test mark (+).
        Never stops a plot: says why not, and goes on.'''
        w = self._wipe()
        if not w or not w.get('enabled'):
            gcmd.respond_info(f"[Wipe] No {what} drawn: bed {self.bed} has "
                              f"{'no wipe area' if not w else 'its wipe area switched off (beds.py, not measured)'}")
            return False
        slots = wipe_slots(**w)
        i = next_mark(self._vars().get('lrt_wipe'), self.placement)
        why = []
        if self.placement is None:
            why.append("the bed's placement isn't known")
        if i >= len(slots):
            why.append(f"the wipe area is full ({len(slots)} slots): put a fresh pad there, then LRT_WIPE RESET=1")
        if not self._carried():
            why.append("no tool on the carriage")
        why += self._stale_meshes(['lrt_paper'])
        strokes = None
        if not why:
            strokes = prime_strokes(slots[i]) if what == 'prime' else plus_strokes(slots[i])
            svv = self._vars()
            offsets = tuple(float(svv.get(k, 0) or 0) for k in ('tool_offset_x', 'tool_offset_y', 'tool_offset_z'))
            paper = self._mesh_profiles().get('lrt_paper')
            why += marks.wipe_problems(strokes, offsets, (tuple(w['origin']), (w['origin'][0] + w['size'][0],
                                                                              w['origin'][1] + w['size'][1])),
                                       mesh_bounds(paper) if paper else None)
        if why:
            gcmd.respond_info(f"[Wipe] No {what} drawn: {'; '.join(why)}")
            if i >= len(slots):
                self._beep("_BUZZ_RFID_ERR")
            return False
        marks.draw(Machine(self.printer, gcmd), strokes)
        self._save_vars({'lrt_wipe': {'placement': self.placement, 'next': i + 1}})
        left = len(slots) - i - 1
        gcmd.respond_info(f"[Wipe] {what.capitalize()} in slot {i + 1} of {len(slots)}"
                          + ('' if left else ': the wipe area is full now, a fresh pad and LRT_WIPE RESET=1'))
        return True

    def cmd_WIPE(self, gcmd):
        if gcmd.get_int('RESET', 0):
            self._save_vars({'lrt_wipe': {'placement': None, 'next': 0}})
            gcmd.respond_info("[Wipe] The next prime goes in the wipe area's first slot")
            return
        self._read_bed_id(gcmd)
        st = self._wipe_status()
        if not st:
            gcmd.respond_info(f"[Wipe] No wipe area on bed {self.bed}")
            return
        where = 'Full' if st['full'] else f"Next slot: {st['next'] + 1}"
        gcmd.respond_info(f"[Wipe] {where} of {st['slots']} on {self.bed}"
                          f"{'' if st['enabled'] else ' (switched off in beds.py)'}")

    def cmd_TOOL_PRIME(self, gcmd):
        self._read_bed_id(gcmd)
        self._draw_wipe(gcmd, 'prime')

    # A pen swapped into a holder by hand mid-plot, then probed when new (plot: pens of the plan)
    def _pause(self):
        handlers = getattr(self.gcode, 'ready_gcode_handlers', None) or getattr(self.gcode, 'commands', {})
        # pause_resume's own: Fluidd's PAUSE macro parks at its custom spot, over the holders here
        self.gcode.run_script_from_command('PAUSE_BASE' if 'PAUSE_BASE' in handlers else 'PAUSE')

    def _resume(self):
        def run(eventtime):
            handlers = getattr(self.gcode, 'ready_gcode_handlers', None) or getattr(self.gcode, 'commands', {})
            try:
                self.gcode.run_script('RESUME_BASE' if 'RESUME_BASE' in handlers else 'RESUME')
            except Exception:
                logging.exception("[Swap] resume")
        self.reactor.register_callback(run)

    @staticmethod
    def _swap_matches(tag, want):
        '''Whether a tag (tool_tags' or a Tag) is the pen a swap waits for: its pen and colour.'''
        get = (lambda k: tag.get(k)) if isinstance(tag, dict) else (lambda k: getattr(tag, k, None))
        if want['pen'] and (get('pen') or '') != want['pen']:
            return False
        return not want['color'] or (get('color') or '').lower() == want['color']

    def _check_swap(self, holder, tag):
        '''A tool scanned into `holder` by hand while TOOL_SWAP waits: the one asked for resumes the plot.'''
        want = self.swap
        if not want:
            return
        name = getattr(tag, 'name', None) or '?'
        if holder != want['holder']:
            self.gcode.respond_info(f"[Swap] {name} went into holder {holder}: the plot waits for {want['name']} "
                                    f"in holder {want['holder']}")
            self._beep("_BUZZ_RFID_ERR")
            return
        if not self._swap_matches(tag, want):
            got = ' '.join(v for v in (getattr(tag, 'pen', None), getattr(tag, 'color', None)) if v) or 'no pen on its tag'
            self.gcode.respond_info(f"[Swap] Holder {holder} has {name} ({got}): the plot waits for {want['name']} "
                                    f"({' '.join(v for v in (want['pen'], want['color']) if v)}). RESUME takes it anyway")
            self._beep("_BUZZ_RFID_ERR")
            return
        self.swap = None
        if want['calibrate']:
            self._calibrate_next.add(holder)
        self.gcode.respond_info(f"[Swap] Holder {holder} has {name}: going on")
        self._resume()

    def cmd_TOOL_SWAP(self, gcmd):
        self._require_holder(gcmd)
        holder = gcmd.get_int('T')
        if holder not in self.holder.tools:
            raise gcmd.error(f"[Swap] no holder {holder}")
        if self._carried():
            raise gcmd.error(f"[Swap] tool {self._carried()} is on the carriage: UNDOCK first")
        color = (gcmd.get('COLOR', '') or '').strip().lstrip('#').lower()
        want = {'holder': holder, 'pen': (gcmd.get('PEN', '') or '').strip().lower() or None,
                'color': '#' + color if color else None, 'calibrate': bool(gcmd.get_int('CALIBRATE', 0)),
                'since': round(time.time())}
        want['name'] = gcmd.get('NAME', '') or ' '.join(v for v in (want['pen'], want['color']) if v) or 'the pen'
        tag = self._tags().get(str(holder))
        if tag and not tag.get('stale') and self._swap_matches(tag, want) and holder in (self.holder.occupied or ()):
            gcmd.respond_info(f"[Swap] Holder {holder} has {want['name']} already: going on")
            if want['calibrate']:
                self._calibrate_next.add(holder)
            return
        now = self.reactor.monotonic()
        self.swap = want
        out = (tag or {}).get('name')
        gcmd.respond_info(f"[Swap] Holder {holder}: {f'take {out} out, ' if out else ''}hold {want['name']} to the reader "
                          f"until it beeps and put it into holder {holder}. The plot goes on by itself (RESUME: with "
                          f"whatever is in it)")
        m = Machine(self.printer, gcmd)
        m.move(z=max(m.position()[2], PANEL_ZHOME))
        m.move(x=SWAP_PARK[0])                  # out of the dock first, then along it
        m.move(y=SWAP_PARK[1])
        if self.leds:
            self.leds.hand('listening', now, now + 3600)
        self._awake_until = now + 3600          # listening fast until it is in
        self._request_leds()
        self._beep("_BUZZ_DOOP")
        self._pause()

    def cmd_TOOL_PREPARE(self, gcmd):
        '''The carried pen before it plots (plot's tool_begin, {prepare}): probed on the bed's sensor
        when its tag has no offsets (never calibrated) or it was swapped in to be (CALIBRATE=1 too),
        its test mark in the wipe area (the paper has the plot); then primed there with PRIME=1.
        A pen that needs probing on a bed that can't: paused, to calibrate it by hand.'''
        carried = self._carried()
        if self.swap and self.swap['holder'] == carried:
            self.swap = None                    # RESUMEd by hand: whatever is in it
        self._awake_until = 0.0
        if not carried or self.manual:
            gcmd.respond_info("[Tool] Nothing to prepare: no tool from a holder on the carriage")
            return
        how = (gcmd.get('CALIBRATE', 'auto') or 'auto').lower()
        tag = self.tag if self.tag.get('ok') else None
        blank = bool(tag) and not tag.get('reference') and not any(tag.get(k) for k in ('dx', 'dy', 'dz'))
        need = how in ('1', 'yes') or (how == 'auto' and (blank or carried in self._calibrate_next))
        bed = None
        try:
            bed = self._read_bed_id(gcmd)
        except self.gcode.error as e:
            if need:
                gcmd.respond_info(f"[Tool] {e}")
        if need:
            why = None
            if bed not in BEDS or not BEDS[bed]['sensor']:
                why = f"bed {bed} has no sensor to measure it on"
            elif not self.calibrated(BEDS[bed]['sensor']):
                why = f"bed {bed} isn't calibrated (LIMN_SENSOR_CALIBRATE)"
            if why is None:
                gcmd.respond_info(f"[Tool] {carried}: {'its tag has no offsets' if blank else 'swapped in'}, "
                                  f"measuring it on the {BEDS[bed]['sensor'].upper()} first")
                was, self._activity = self._activity, 'probe'
                self._request_leds()
                try:
                    self._ensure_meshes(gcmd)
                    dx, dy, dz = self._routine(gcmd, BEDS[bed]).probe_tool(self.profile)
                except (self.gcode.error,) + ROUTINE_ERRORS as e:
                    why = f"measuring it failed: {e}"
                else:
                    self.gcode.run_script_from_command(f"WRITE_TOOL_TAG DX={dx} DY={dy} DZ={dz}")
                    self._calibrate_next.discard(carried)
                    self._draw_wipe(gcmd, 'test mark')
                finally:
                    self._activity = was
                    self._request_leds()
            if why is not None:
                gcmd.respond_info(f"[Tool] {carried} has no offsets on its tag and {why}: paused. "
                                  f"LIMN_TOOL_CALIBRATE T={carried} (or write them), then RESUME")
                self._beep("_BUZZ_RFID_ERR")
                self._pause()
                return
        if gcmd.get_int('PRIME', 0):
            self._draw_wipe(gcmd, 'prime')

    # Commands
    def cmd_CONNECT(self, gcmd):
        self.dock.connect()

    def cmd_DISCONNECT(self, gcmd):
        if self.dock_is_lit:
            raise gcmd.error("[LRT] the chain is on LIT's serial: LIT's port stays open")
        self.dock.disconnect()

    def cmd_READ_BED_ID(self, gcmd):
        self._read_bed_id(gcmd)

    def cmd_MESH_CALIBRATE(self, gcmd):
        self._read_bed_id(gcmd)
        meshes = self._bed_meshes(gcmd)
        if self.bed == 'NONE':
            gcmd.respond_info("[LRT][Mesh] No bed on the plotter: meshing the whole bed")
        if gcmd.get_int('IF_STALE', 0):
            stale = self._stale_meshes([m['profile'] for m in meshes])
            if not stale:
                gcmd.respond_info("[LRT][Mesh] The meshes are of the bed as it sits, not meshing")
                return
            gcmd.respond_info(f"[LRT][Mesh] Meshing: {'; '.join(stale)}")
        self._run_meshes(gcmd, meshes)

    def cmd_MARKS(self, gcmd):
        if gcmd.get_int('RESET', 0):
            self._save_vars({'lrt_marks': {'placement': None, 'next': 0}})
            self._request_leds()
            gcmd.respond_info("[LRT][Mark] A new sheet: the next pen purges and marks in its first slots")
            return
        self._read_bed_id(gcmd)
        st = self._sheet_status()
        if not st:
            gcmd.respond_info(f"[LRT][Mark] No test marks on bed {self.bed}")
            return
        (used, n), purge = st['marks'], st['purge']
        line = f"[LRT][Mark] {self.bed}: {used} of {n} marks"
        if purge:
            line += f", {purge[0]} of {purge[1]} purges"
        if st['full']:
            line += f". FULL ({' and '.join(st['full'])}): the pens go on over the first slots; a new sheet, LRT_MARKS RESET=1"
        gcmd.respond_info(line)

    def cmd_CALIBRATE(self, gcmd):
        bed = self._bed(gcmd)
        # The meshes of the bed as it sits are taken once (MESH=1: again anyway)
        stale = self._stale_meshes([m['profile'] for m in bed['meshes']])
        if stale or gcmd.get_int('MESH', 0):
            if stale:
                gcmd.respond_info(f"[LRT][Mesh] Meshing first: {'; '.join(stale)}")
            self._run_meshes(gcmd, bed['meshes'], rebase=False)
        else:
            gcmd.respond_info("[LRT][Mesh] The meshes are of the bed as it sits: using them (MESH=1 to take new ones)")
        routine = self._routine(gcmd, bed)
        self._clean_for_probe(gcmd, routine)
        try:
            profile = routine.calibrate()
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        self._save_profile(profile)
        self._draw_test_mark(gcmd, bed)
        self.gcode.run_script_from_command("_BUZZ_DOOP")
        gcmd.respond_info("[LRT] Calibrated and saved (it keeps over a restart). "
                          "Now each pen: LIMN_TOOL_CALIBRATE T=41 .. 44, its offsets go onto its tag")

    def cmd_PROBE_TOOL(self, gcmd):
        bed = self._bed(gcmd)
        if not self.calibrated(bed['sensor']):
            gcmd.respond_info("[LRT] Not calibrated yet, calibrating first.")
            self.cmd_CALIBRATE(gcmd)
        else:
            self._ensure_meshes(gcmd)
        try:
            dx, dy, dz = self._routine(gcmd, bed).probe_tool(self.profile)
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        self.gcode.run_script_from_command(f"WRITE_TOOL_TAG DX={dx} DY={dy} DZ={dz}")
        self._draw_test_mark(gcmd, bed)

    def _fsr_bed_z(self, gcmd, fsr, cell):
        '''Probe z of a cell: from the calibration, or probed now, the carried
        tool put away for it and taken back. The BLTouch sat 34mm left of the pen:
        over the array, the carriage was in the lane of holder 41.'''
        for c in self.profile.get('fsr_ref', {}).get('bed_z', []):
            if tuple(c[:3]) == cell:
                return c[3]
        carried = self._guess_carried(gcmd, '[FSR]')
        self._clean_for_probe(gcmd, fsr)
        run = self.gcode.run_script_from_command
        run("UNDOCK")
        z = fsr.probe_z(cell)
        if carried:
            run(f"DOCK T={carried}")
        return z

    def _need_tool(self, gcmd):
        '''The FSR only feels a tool: nothing on the carriage, nothing to jog down.'''
        if not self._guess_carried(gcmd, '[FSR]'):
            raise gcmd.error("[LRT] no tool on the carriage: DOCK T=<holder> first")

    def cmd_FSR_Z(self, gcmd):
        bed = self._bed(gcmd, 'fsr')
        self._need_tool(gcmd)
        cell = gcmd.get('CELL', None)
        cell = tuple(int(v) for v in cell.split(',')) if cell else tuple(bed['fsr']['z_cell'])
        fsr = self._routine(gcmd, bed)
        try:
            fsr.matrix(True)
            try:
                z, sigma = fsr.contact_z(*cell, self._fsr_bed_z(gcmd, fsr, cell))
            finally:
                fsr.matrix(False)
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        gcmd.respond_info(f"[LRT] contact at z={z:.3f} ±{sigma:.3f} over {cell}")

    def cmd_FSR_EDGE(self, gcmd):
        bed = self._bed(gcmd, 'fsr')
        self._need_tool(gcmd)
        axis = gcmd.get('AXIS', 'X').lower()
        edge = bed['fsr'][axis + '_edges'][gcmd.get_int('INDEX', 0)]
        fsr = self._routine(gcmd, bed)
        hop, (row, col_a), _ = edge
        try:
            fsr.matrix(True)
            try:
                z, _ = fsr.contact_z(hop, row, col_a, self._fsr_bed_z(gcmd, fsr, (hop, row, col_a)))
                point, gap, sigma = fsr.find_edge(edge, z)
            finally:
                fsr.matrix(False)
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        gcmd.respond_info(f"[LRT] {axis} edge {edge}: {point.round(3).tolist()} ±{sigma:.3f} gap={gap:.3f} "
                          f"(contact z={z:.3f})")

    def cmd_FSR_MEASURE(self, gcmd):
        '''What LRT_CALIBRATE and LRT_PROBE_TOOL measure with the carried tool (where
        its tip is, contact z, the edges), only reported: no tag, no profile.'''
        bed = self._bed(gcmd, 'fsr')
        self._need_tool(gcmd)
        self._ensure_meshes(gcmd)              # the taps follow the sheet with lrt_fsr
        fsr = self._routine(gcmd, bed)
        # What is known of the tool already: a precious pen comes down where expected
        # (TIP=x,y as locate reports it), never far past its contact (Z=), gently (PRESS=).
        tip = gcmd.get('TIP', None)
        prior = {'tip': [float(v) for v in tip.split(',')] if tip else None,
                 'z': gcmd.get_float('Z', None)}
        bed_z_given = gcmd.get_float('BED_Z', None)
        try:
            bed_z = {cell: bed_z_given if bed_z_given is not None else self._fsr_bed_z(gcmd, fsr, cell)
                     for cell in fsr.z_cells()}
            self.gcode.run_script_from_command("_CLEAR_OFFSETS")
            m = fsr.measure(bed_z, prior)
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        z_bed = bed_z[tuple(bed['fsr']['z_cell'])]
        gcmd.respond_info(f"[LRT] measured x={m['x']:.3f} y={m['y']:.3f} z={m['z']:.3f} (dz={m['z'] - z_bed:.3f} "
                          f"over bed_z={z_bed:.3f}, {m['z'] - z_bed - fsr.dz_trim:.3f} on a tag with the trim) tip={[round(v, 2) for v in m['tip']]} "
                          f"gaps={[round(g, 3) for g in m['gaps']]} "
                          f"±{ {k: round(v, 3) for k, v in m['sigma'].items()} }")

    def cmd_FSR_MAP(self, gcmd):
        '''Which cell answers where, the sheet touched spot by spot (fsr_map.py): after a swap,
        to set the array's origin (and see a ribbon off by a pin). Writes JSON and SVG to
        `fsr_map_dir` (default ~/printer_data/logs/fsr-maps: Moonraker serves it).'''
        bed = self._bed(gcmd, 'fsr')
        self._need_tool(gcmd)
        self._ensure_meshes(gcmd)
        fsr = self._routine(gcmd, bed)
        fsr.cfg = bed['fsr']                       # the config alone: not a survey
        fsr.arrays = {a['hop']: a for a in bed['fsr']['arrays']}
        tip = gcmd.get('TIP', None)
        tip = tuple(float(v) for v in tip.split(',')) if tip else (0.0, 0.0)
        step = gcmd.get_float('STEP', 1.25, minval=0.5, maxval=5.0)
        args = dict(step=step, margin=gcmd.get_float('MARGIN', 1.0, minval=0.0, maxval=5.0),
                    rise=gcmd.get_float('RISE', 40.0, minval=10.0), depth=gcmd.get_float('DEPTH', 0.02, minval=0.0, maxval=0.1),
                    tip=tip)
        try:
            cell = tuple(bed['fsr']['z_cell'])
            bed_z = self._fsr_bed_z(gcmd, fsr, cell)
            self.gcode.run_script_from_command("_CLEAR_OFFSETS")
            stamp = time.strftime('%Y%m%d-%H%M%S')
            folder = os.path.expanduser(self.fsr_map_dir)
            os.makedirs(folder, exist_ok=True)
            for hop, spec in fsr.arrays.items():
                pitch = bed['fsr']['pitch']
                fsr.matrix(True)
                try:
                    points = fsr.map_sheet(hop, bed_z, **args)
                    result = fsr_map.analyse(points, spec, pitch, bed['fsr']['respond'])
                    if result['origin'] is not None and gcmd.get_int('REFINE', 1):
                        # to a few hundredths with the calibration's edge searches (the map's own
                        # fit is only good to about half its step)
                        refined, borders = fsr.refine_origin(hop, points, result['origin'], tip)
                        if refined is not None:
                            result = {**result, 'origin_coarse': result['origin'], 'origin': refined, 'borders': borders}
                finally:
                    fsr.matrix(False)
                name = f"{self.bed}-hop{hop}-{stamp}"
                meta = {'bed': self.bed, 'hop': hop, 'date': stamp, 'tip': list(tip), 'args': {k: v for k, v in args.items() if k != 'tip'},
                        'config': {'origin': list(spec['origin']), 'pitch': pitch}}
                with open(os.path.join(folder, name + '.json'), 'w') as f:
                    f.write(fsr_map.to_json(points, result, meta))
                with open(os.path.join(folder, name + '.svg'), 'w') as f:
                    f.write(fsr_map.svg(points, result, spec, pitch, bed['fsr']['respond'], step,
                                        title=f"{self.bed} hop {hop}, {stamp}: which cell answers where"
                                              f"{' (toolhead coordinates)' if tip == (0.0, 0.0) else ''}"))
                coords = 'toolhead' if tip == (0.0, 0.0) else 'tip'
                gcmd.respond_info(
                    f"[LRT][Map] hop {hop}: {result['answered']} of {result['spots']} spots answered; "
                    f"fitted origin {result['origin']} ({coords} coordinates; beds.py has {list(spec['origin'])}"
                    f"{' for the tip' if coords == 'toolhead' else ''}), pitch {result['pitch']} (config {pitch}); "
                    f"silent {result['silent'] or 'none'}; answering far from their place {result['far'] or 'none'}; "
                    f"touch z {result['touch']}")
                gcmd.respond_info(f"[LRT][Map] saved: logs/fsr-maps/{name}.svg and .json")
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))

    def cmd_FSR_SURVEY(self, gcmd):
        '''Every cell pressed with the carried tool: after a sensor swap, what the config can't
        know. Saved per bed (`lrt_fsr_survey`); CLEAR=1 drops it.'''
        bed = self._bed(gcmd, 'fsr')
        surveys = dict(self._vars().get('lrt_fsr_survey') or {})
        if gcmd.get_int('CLEAR', 0):
            surveys.pop(self.bed, None)
            self._save_vars({'lrt_fsr_survey': surveys})
            gcmd.respond_info(f"[LRT][Survey] dropped for {self.bed}: the config alone from now on")
            return
        self._need_tool(gcmd)
        self._ensure_meshes(gcmd)
        fsr = self._routine(gcmd, bed)
        fsr.cfg = bed['fsr']                       # the config alone: not an older survey
        fsr.arrays = {a['hop']: a for a in bed['fsr']['arrays']}
        try:
            bed_z = {cell: self._fsr_bed_z(gcmd, fsr, cell) for cell in fsr.z_cells()}
            self.gcode.run_script_from_command("_CLEAR_OFFSETS")
            hops = {}
            for hop in fsr.arrays:
                result = fsr.survey(hop, bed_z)
                judged = judge_survey(result, fsr.cfg, hop)
                hops[str(hop)] = json.loads(json.dumps({
                    **judged, 'faulty': [list(c) for c in judged['faulty']], 'weak': [list(c) for c in judged['weak']],
                    'cells': {f'{c[0]},{c[1]}': [v['rest'], v['z'], v['s04'], v['s08'], v['ok']]
                              for c, v in result['cells'].items()}}))
                gcmd.respond_info(
                    f"[LRT][Survey] hop {hop}: noise at rest {judged['noise']:.0f}, early {judged['early']}, "
                    f"median 0.08mm in {judged['median']:.0f}; faulty {judged['faulty'] or 'none'}, "
                    f"weak {judged['weak'] or 'none'}; aim {judged['aim']}")
                for w in judged['warnings']:
                    gcmd.respond_info(f"[LRT][Survey] !! {w}")
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        surveys[self.bed] = {'date': time.strftime('%Y-%m-%d %H:%M'), 'placement': self.placement, 'hops': hops}
        self._save_vars({'lrt_fsr_survey': surveys})
        self._survey_said = None
        gcmd.respond_info(f"[LRT][Survey] saved for {self.bed}: LRT_CALIBRATE and LRT_PROBE_TOOL go by it "
                          f"(SURVEY=0: not; LRT_FSR_SURVEY CLEAR=1: drop it)")

    def cmd_FSR_CLEAN(self, gcmd):
        '''The FSR sheet wiped by hand, the carried tool parked away from it meanwhile.'''
        self._wipe_sheet(gcmd, self._bed(gcmd, 'fsr'))
        gcmd.respond_info("[LRT] The FSR sheet is clean: the probe can touch it")

    def cmd_FSR_MATRIX(self, gcmd):
        '''The bed's arrays in matrix mode for SECONDS: what arrives, per hop. Nothing moves.'''
        bed = self._bed(gcmd, 'fsr')
        fsr = self._routine(gcmd, bed)
        seconds = gcmd.get_float('SECONDS', 1.0, minval=0.1, maxval=10.0)
        start = self.reactor.monotonic()
        try:
            fsr.matrix(True)
            self.reactor.pause(start + seconds)
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        finally:
            try:
                fsr.matrix(False)
            except ROUTINE_ERRORS:
                pass
        heard = {}
        for s in self.samples.since(start):
            heard.setdefault((s.hop, s.kind, s.state), []).append(s)
        for hop in fsr.arrays:
            if not any(key[0] == hop and key[1:] == (FSR, S_MATRIX) for key in heard):
                gcmd.respond_info(f"[LRT] hop {hop}: no matrix frames (FSR state {S_MATRIX}) in {seconds:.1f}s")
        if not heard:
            gcmd.respond_info("[LRT] nothing at all from the chain: LRT_CHAIN")
        for (hop, kind, state), frames in sorted(heard.items()):
            cells = max(len(f.values) for f in frames)
            strongest = max((v[2] for f in frames for v in f.values if len(v) == 3), default=0)
            gcmd.respond_info(f"[LRT] hop {hop} kind {kind} state {state}: {len(frames)} frames "
                              f"({len(frames) / seconds:.0f}/s), up to {cells} cells, strongest {strongest}")
            if (kind, state) == (FSR, S_MATRIX):
                # median of each cell over the frames, strongest first: what the routines go by
                per_cell = {}
                for f in frames:
                    for row, col, v in f.values:
                        per_cell.setdefault((row, col), []).append(v)
                median = {c: sorted(v)[len(v) // 2] for c, v in per_cell.items()}
                top = sorted(median, key=lambda c: -median[c])[:6]
                gcmd.respond_info(f"[LRT] hop {hop} cells: " + ', '.join(f"{c}={median[c]}" for c in top)
                                  + (grid(median) if gcmd.get_int('DEBUG', 0) else ''))

    def cmd_CHAIN(self, gcmd):
        if not self.dock.connect():
            raise gcmd.error(f"[LRT] Failed to connect to the {self.dock.name}.")
        self._chain_report_until = self.reactor.monotonic() + 2
        self.dock.send('ping()')
        self.dock.send('stats()')

    def cmd_DEBUG(self, gcmd):
        self.debug = bool(gcmd.get_int('ON', 0 if self.debug else 1))
        gcmd.respond_info(f"[LRT] debug {'on' if self.debug else 'off'}; bed={self.bed} "
                          f"calibrated rtp={self.calibrated('rtp')} fsr={self.calibrated('fsr')}")

    # LIT: the head's load cell
    def _lit(self, gcmd):
        if not self.lit:
            raise gcmd.error("LIT: no lit_serial in [limn]")
        if not self.lit.connect():
            raise gcmd.error("LIT: not connected")
        return self.lit

    def cmd_LIT_STATUS(self, gcmd):
        st = self._lit(gcmd).status(self.reactor.monotonic())
        gcmd.respond_info("[LIT] " + ', '.join(f"{k} {v}" for k, v in st.items()))

    def cmd_LIT_TARE(self, gcmd):
        lit = self._lit(gcmd)
        try:
            gcmd.respond_info(f"[LIT] tare {lit.tare()}")
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))

    def _probe_endstop(self):
        probe = self.printer.lookup_object('probe', None)
        es = getattr(getattr(probe, 'mcu_probe', None), 'mcu_endstop', None)
        return es if hasattr(es, 'add_stepper') else None

    @staticmethod
    def _drop_steppers(es, steppers):
        '''Klipper has no remove_stepper: its trsyncs keep a plain list, sent at each probing move's
        start (mcu.MCU_trsync._steppers, Klipper 0.13).'''
        for trsync in es._dispatch._trsyncs:
            for s in steppers:
                if s in trsync._steppers:
                    trsync._steppers.remove(s)

    def cmd_PROBE_XY(self, gcmd):
        '''The probe's pin stops the X/Y steppers too for this one move, as it does Z's (added, then
        taken off again: on for good, every Z probe failed "triggered prior to movement", X and Y
        not moving; 2026-11-19). LIT's cell feels a push from the side (the printed cell twists): the
        2026-11-19 bench (Stabilo) read sideways motion alone 0 +- 0.4 g, a contact ~+20 g/mm of push; the
        plain 5 g took ~0.3-0.5 mm of push (it pulled the tip hard), so the line trips at G for this move,
        LIT's own put back after (the host's copy: LIT's diag() would start a 2 s noise job, no arm then).'''
        if self._probe_endstop() is None:
            raise gcmd.error("PROBE_XY: no probe pin")
        axis = gcmd.get('AXIS').upper()
        if axis not in ('X', 'Y'):
            raise gcmd.error("PROBE_XY: AXIS=X or Y")
        sign = gcmd.get_int('DIR')
        if sign not in (-1, 1):
            raise gcmd.error("PROBE_XY: DIR=1 or -1")
        dist = gcmd.get_float('DIST', 1.0, above=0., maxval=3.)
        speed = gcmd.get_float('SPEED', 0.5, above=0., maxval=3.)
        back = gcmd.get_float('BACK', 0.2, minval=0., maxval=1.)
        grams = gcmd.get_float('G', 2.0, minval=1.0, maxval=20.)
        sustain = gcmd.get_float('SUSTAIN', self.probe_xy_sustain, minval=0., maxval=200.) if self.lit else 0.
        air = gcmd.get_int('AIR', 2, minval=0, maxval=5)
        if self.lit:
            try:
                # + only: at -2 g the noise (sd 0.9 g, dips to -3.5) tripped 83 of 242 bench probes early
                # (2026-11-19 eve); NEG= on LIT_THRESHOLD stays for a hand-set larger pull
                self.lit.threshold(grams, grams * 0.7)
            except ROUTINE_ERRORS as e:
                raise gcmd.error(f"PROBE_XY: LIT's threshold: {e}")
        try:
            self._probe_xy(gcmd, axis, sign, dist, speed, back, grams, sustain, air)
        finally:
            if self.lit:
                if sustain:
                    self.lit.trip('off')
                self.lit.threshold(*self.lit_threshold)

    def _arm_xy(self, grams, sustain):
        '''PROBE_XY's rule on LIT's line: over `grams` for `sustain` ms in a row (LIT's band trip, latched),
        0: the threshold, at once.'''
        if sustain:
            self.lit.trip('band', 0.0, grams, sustain)

    def _held_xy(self, wait=0.12):
        '''After PROBE_XY's stop: LIT's mean force while still (None: no LIT, no samples). A pen stopped
        against a wall stays bent into it: the 12-08 contacts held 1.3-5.9 g; trips in the air ~0 +- 1.'''
        if not self.lit:
            return None
        self.reactor.pause(self.reactor.monotonic() + wait)
        return self.lit.mean(wait - 0.02)

    def _probe_xy(self, gcmd, axis, sign, dist, speed, back, grams=2.0, sustain=0.0, air=0):
        es = self._probe_endstop()
        i = 'XY'.index(axis)
        toolhead = self.printer.lookup_object('toolhead')
        self.gcode.run_script_from_command('M400\nLIT_ARM')
        if self.lit:
            self._arm_xy(grams, sustain)
        start = toolhead.get_position()
        kin = toolhead.get_kinematics()
        lifted, held, at = [], None, list(start)
        while True:
            target = list(at)
            target[i] = start[i] + sign * dist
            have = es.get_steppers()
            added = [s for s in kin.get_steppers()
                     if (s.is_active_axis('x') or s.is_active_axis('y')) and s not in have]
            for s in added:
                es.add_stepper(s)
            try:
                # Klipper's own check would fail on Z, standing still on the same pin: travel checked here
                epos = self.printer.lookup_object('homing').probing_move(es, target, speed, check_movement=False)
            finally:
                self._drop_steppers(es, added)
            contact = list(epos[:3])
            if abs(contact[i] - at[i]) < 0.005:
                raise gcmd.error("PROBE_XY: triggered before moving (touching already?)")
            held = self._held_xy()
            if held is None or held >= grams * 0.5 or sustain:
                # held 30 ms, a trip is a contact: 2026-12-09 none in free air (0/12, old rule 5/12), and a felt nib
                # (Stabilo) let go of a real wall once stopped (4.8 g, then -1.6 g held): going on pushed 0.17 mm in
                break
            # the plain rule (SUSTAIN=0): nothing holds the pen, the trip was the motion's noise, not a wall. On from
            # here, re-armed (no tare: it may be near a wall), as often as AIR allows
            lifted.append(round(sign * (contact[i] - start[i]), 4))
            gcmd.respond_info(f"[PROBE_XY] {axis}{'+' if sign > 0 else '-'} tripped in the air after "
                              f"{lifted[-1]:.3f} mm ({held:+.1f} g held): on")
            if len(lifted) > air or dist - lifted[-1] < 0.02:
                raise gcmd.error(f"PROBE_XY: {len(lifted)} trips in the air, no wall within {dist:.3f} mm "
                                 f"(after {', '.join(f'{v:.3f}' for v in lifted)})")
            at = contact
            if sustain:
                self.lit.trip('off')
            self._arm_xy(grams, sustain)
        # the line tripped `sustain` ms after the force crossed G: the contact was that much earlier
        contact[i] -= sign * speed * sustain / 1000.0
        if back:
            away = list(toolhead.get_position())
            away[i] = contact[i] - sign * back
            toolhead.manual_move(away[:3], speed)
        gm = self.printer.lookup_object('gcode_move', None)
        if gm is not None:
            gm.reset_last_position()
        self.probe_xy = {'axis': axis, 'dir': sign, 'x': round(contact[0], 4), 'y': round(contact[1], 4),
                         'z': round(contact[2], 4), 'travel': round(sign * (contact[i] - start[i]), 4),
                         'held': None if held is None else round(held, 2), 'air': lifted}
        gcmd.respond_info(f"[PROBE_XY] {axis}{'+' if sign > 0 else '-'} contact X{contact[0]:.4f} Y{contact[1]:.4f} "
                          f"Z{contact[2]:.3f} after {self.probe_xy['travel']:.3f} mm"
                          + ('' if held is None else f", {held:+.1f} g held")
                          + (f", {len(lifted)} in the air" if lifted else ''))

    def _trip_args(self, gcmd, mode):
        '''GUARDED_MOVE's / LIT_TRIP's mode -> (LIT's trip mode, its values).'''
        if mode == 'off':
            return 'off', ()
        if mode in ('band', 'above'):
            lo = 0.0 if mode == 'above' else gcmd.get_float('LO', 0.0, minval=0.)
            values = (lo, gcmd.get_float('HI', 40.0, above=lo))
            # out for SUSTAIN ms in a row (a knock rings, 2026-11-22); hi rising by RAMP g/s (a drift)
            sustain = gcmd.get_float('SUSTAIN', 0.0, minval=0.)
            ramp = gcmd.get_float('RAMP', 0.0, minval=0., maxval=1000.)
            if sustain or ramp:
                values += (sustain, ramp)
            return 'band', values
        if mode == 'pierce':
            low = gcmd.get_float('MIN', 5.0, above=0.)
            drop = gcmd.get_float('DROP', 1.5, above=0.)
            return 'pierce', (low, drop, gcmd.get_float('FLAT', 300.0, minval=0.),
                              gcmd.get_float('RISE', drop / 2, minval=0.), gcmd.get_float('MAX', 0.0, minval=0.))
        raise gcmd.error(f"MODE={mode}: off, band, pierce or above")

    def cmd_LIT_TRIP(self, gcmd):
        lit = self._lit(gcmd)
        mode, values = self._trip_args(gcmd, gcmd.get('MODE').lower())
        try:
            gcmd.respond_info(f"[LIT] trip {lit.trip(mode, *values)}")
        except (ValueError,) + ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))

    def cmd_GUARDED_MOVE(self, gcmd):
        '''The knife's dig and cut (2026-11-20): a move LIT's touch line stops within ms, the X/Y steppers
        on the probe's pin with Z's for this move (PROBE_XY's way), LIT's trip mode for its rule (taken off
        again after, LIT's threshold rule back). Not tripping is no error: the result says which.'''
        es = self._probe_endstop()
        if es is None:
            raise gcmd.error("GUARDED_MOVE: no probe pin")
        lit = self._lit(gcmd)
        toolhead = self.printer.lookup_object('toolhead')
        st = toolhead.get_status(self.reactor.monotonic()) if hasattr(toolhead, 'get_status') else {'homed_axes': 'xyz'}
        if st.get('homed_axes') != 'xyz':
            raise gcmd.error("GUARDED_MOVE: home first")
        mode, values = self._trip_args(gcmd, gcmd.get('MODE', 'band').lower())
        if mode == 'off':
            raise gcmd.error("GUARDED_MOVE: MODE=band, pierce or above")
        speed = gcmd.get_float('F', 120.0, above=0., maxval=3000.) / 60.0
        drift = gcmd.get_float('DRIFT', 0.0, minval=0.)        # g/mm the move adds by itself (the cable)
        if drift and mode == 'band':
            values = values[:2] + (values[2] if len(values) > 2 else 0.0, drift * speed)
        self.gcode.run_script_from_command('M400')
        start = toolhead.get_position()
        target = list(start)
        for i, axis in enumerate('XYZ'):
            target[i] = gcmd.get_float(axis, start[i])
        if sum((b - a) ** 2 for a, b in zip(start[:3], target[:3])) ** 0.5 < 0.001:
            # nowhere to go (a pen's ride after its dig tripped right at the target): a homing move of no steps
            # shut the MCU down, "Rescheduled timer in the past" (2026-11-26, Micron prime)
            grams = lit.grams
            self.guard = {'tripped': False, 'mode': gcmd.get('MODE', 'band').lower(), 'x': round(start[0], 4),
                          'y': round(start[1], 4), 'z': round(start[2], 4), 'travel': 0.0, 'of': 0.0,
                          'grams': None if grams is None else round(grams, 2), 'at': self.reactor.monotonic()}
            gcmd.respond_info(f"[GUARD] no move at X{start[0]:.3f} Y{start[1]:.3f} Z{start[2]:.3f}")
            return
        if gcmd.get_int('ARM', 0):
            self.gcode.run_script_from_command('LIT_ARM')       # LIT's arm takes a trip mode off: set after
        self._wait_lit(gcmd, 'the guarded move')
        try:
            lit.trip(mode, *values)
        except (ValueError,) + ROUTINE_ERRORS as e:
            raise gcmd.error(f"GUARDED_MOVE: LIT's trip: {e}")
        kin = toolhead.get_kinematics()
        have = es.get_steppers()
        added = [s for s in kin.get_steppers()
                 if (s.is_active_axis('x') or s.is_active_axis('y')) and s not in have]
        grams = None
        try:
            for s in added:
                es.add_stepper(s)
            epos = self.printer.lookup_object('homing').manual_home(
                toolhead, [(es, 'probe')], target, speed, True, True, False)
        finally:
            self._drop_steppers(es, added)
            grams = lit.grams
            try:
                lit.trip('off')
            except (ValueError,) + ROUTINE_ERRORS as e:
                gcmd.respond_info(f"[GUARD] LIT's trip not taken off: {e}")
        gm = self.printer.lookup_object('gcode_move', None)
        if gm is not None:
            gm.reset_last_position()
        whole = sum((b - a) ** 2 for a, b in zip(start[:3], target[:3])) ** 0.5
        done = sum((b - a) ** 2 for a, b in zip(start[:3], epos[:3])) ** 0.5
        tripped = whole - done > 0.005
        self.guard = {'tripped': tripped, 'mode': gcmd.get('MODE', 'band').lower(),
                      'x': round(epos[0], 4), 'y': round(epos[1], 4), 'z': round(epos[2], 4),
                      'travel': round(done, 4), 'of': round(whole, 4),
                      'grams': None if grams is None else round(grams, 2), 'at': self.reactor.monotonic()}
        gcmd.respond_info(f"[GUARD] {'tripped' if tripped else 'done'} at X{epos[0]:.3f} Y{epos[1]:.3f} "
                          f"Z{epos[2]:.3f} after {done:.3f} of {whole:.3f} mm"
                          + ('' if grams is None else f", {grams:.1f} g"))

    def _lit_sink(self, row):
        self._lit_rows.append(row)

    def _lit_dump_start(self):
        '''limn/dump_lit's first client: LIT's own samples, 600/s.'''
        lit = self.lit
        lit.sinks.append(self._lit_sink)
        lit.rate(LOG_HZ)
        lit.link.send('raw(on)')
        lit.raw_on = True

    def _lit_dump_stop(self):
        lit = self.lit
        if self._lit_sink in lit.sinks:
            lit.sinks.remove(self._lit_sink)
        self._lit_rows = []
        if not (lit.log and lit.log.get('raw')):
            lit.link.send('raw(off)')
            lit.raw_on = False
        if not lit.log:
            lit.rate(STREAM_HZ)

    def _lit_batch(self, eventtime):
        rows, self._lit_rows = self._lit_rows, []
        if not rows:
            return None
        out = []
        for t, g, flags, n in rows:
            pos = self._toolhead_at(t)
            out.append([round(t, 4), round(g, 3), flags, n] + ([round(v, 4) for v in pos] if pos else [None] * 4))
        return {'data': out}

    def cmd_LIT_GUARD(self, gcmd):
        self._guard_g = gcmd.get_float('G', 0.0, minval=0.0)
        self._guard_until = self.reactor.monotonic() + gcmd.get_float('S', 60.0, above=0.0)
        gcmd.respond_info(f"[LIT] guard {self._guard_g:g} g" if self._guard_g else "[LIT] guard off")

    def cmd_BOOP_CHECK(self, gcmd):
        self._guard_g = 0.0
        if self._boop_pending:
            self._boop_pending = False
            raise gcmd.error("[boop] booped: pausing")

    def cmd_BOOP_HANDS_OFF(self, gcmd):
        secs = gcmd.get_float('S', 3.0, minval=0.0)
        limit = gcmd.get_float('G', 15.0, minval=1.0)
        lit = self._lit(gcmd)
        self._boop_pending = False
        g0, n = lit.grams, 0
        end = self.reactor.monotonic() + secs
        while True:
            now = self.reactor.monotonic()
            if abs(lit.grams - g0) > limit:
                self._play(392, 300)
                raise gcmd.error(f"[boop] {lit.grams - g0:+.0f} g on the head: hands off, then boop again")
            if now >= end:
                break
            if now >= end - secs + n:
                self._play(1318, 40)
                n += 1
            self.reactor.pause(now + 0.02)
        self._play(2637, 120)

    def cmd_LIT_RESET(self, gcmd):
        if not self.lit:
            raise gcmd.error("LIT: no lit_serial in [limn]")
        if self.lit.reset():
            gcmd.respond_info(f"[LIT] reset: streaming again, {self.lit.grams:.1f} g")
        else:
            raise gcmd.error("LIT: no samples within 12 s of its reset")

    def cmd_LIT_ARM(self, gcmd):
        lit = self._lit(gcmd)
        self._wait_lit(gcmd, 'the arm')
        try:
            armed = lit.arm()
        except ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        if not armed:
            raise gcmd.error("LIT: tare failed, not armed")
        if gcmd.get_int('PROBE', 0, minval=0, maxval=1) and self.probe_sustain > 0:
            try:                    # over the threshold for probe_sustain ms in a row: a touch (latched)
                lit.trip('band', 0.0, self.lit_threshold[0], self.probe_sustain)
            except (ValueError,) + ROUTINE_ERRORS as e:
                raise gcmd.error(f"LIT: the probe's sustain not set: {e}")
            gcmd.respond_info(f"[LIT] armed: a touch holds {self.probe_sustain:g} ms")
            return
        gcmd.respond_info("[LIT] armed")

    def cmd_LIT_THRESHOLD(self, gcmd):
        lit = self._lit(gcmd)
        grams = gcmd.get_float('G', 3.0, above=0.)
        release = gcmd.get_float('RELEASE', None, above=0.)
        negative = gcmd.get_float('NEG', None, minval=0.)
        try:
            gcmd.respond_info(f"[LIT] threshold {lit.threshold(grams, release, negative)}")
        except (ValueError,) + ROUTINE_ERRORS as e:
            raise gcmd.error(str(e))
        self.lit_threshold = (grams, grams * 0.7 if release is None else release, negative)

    def cmd_LIT_DEBUG(self, gcmd):
        lit = self._lit(gcmd)
        on = gcmd.get_int('ON', 0 if lit.debug_every else 1)
        lit.debug(gcmd.get_float('EVERY', 0.5, minval=0.1) if on else 0)
        gcmd.respond_info(f"[LIT] debug {'every %.1f s' % lit.debug_every if on else 'off'}")

    def cmd_LIT_LOG(self, gcmd):
        lit = self._lit(gcmd)
        if not gcmd.get_int('START', 0 if lit.log else 1):
            done = lit.log_stop()
            gcmd.respond_info(f"[LIT] log saved: {done[0]} ({done[1]} samples)" if done else "[LIT] no log running")
            return
        name = gcmd.get('NAME', time.strftime('cell-%Y%m%d-%H%M%S'))
        try:
            path = lit.log_start(name, self._toolhead_at, raw=bool(gcmd.get_int('RAW', 0)))
        except ROUTINE_ERRORS as e:
            raise gcmd.error(f"LIT_LOG: {e}")
        gcmd.respond_info(f"[LIT] logging to {path}")

    def _toolhead_at(self, eventtime):
        '''(x, y, z, speed) of the toolhead at eventtime, from Klipper's trapq; None if not known.'''
        report = self.printer.lookup_object('motion_report', None)
        mcu = self.printer.lookup_object('mcu', None)
        trapqs = getattr(report, 'dtrapqs', None) or getattr(report, 'trapqs', None) or {}    # renamed in Klipper
        if mcu is None or 'toolhead' not in trapqs:
            return None
        pos, speed = trapqs['toolhead'].get_trapq_position(mcu.estimated_print_time(eventtime))
        return None if pos is None else (pos[0], pos[1], pos[2], speed)

    def _queue_start(self, seconds):
        '''On the motion queue's clock, as the old PWM beeper was: -> when the moves queued
        before are done (reactor time); `seconds` are then a dwell in the queue (M300's G4).'''
        toolhead = self.printer.lookup_object('toolhead')
        mcu = self.printer.lookup_object('mcu')
        now = self.reactor.monotonic()
        start = now + max(0., toolhead.get_last_move_time() - mcu.estimated_print_time(now))
        toolhead.dwell(seconds)
        self._sound_until = max(self._sound_until, start + seconds)
        return start

    def cmd_LIT_TONE(self, gcmd):
        '''MS + GAP dwell, so a melody's notes follow each other. Never an error: beeps run
        inside the routines.'''
        freq = gcmd.get_float('F', 2000., minval=0.)
        ms = gcmd.get_int('MS', 100, minval=0, maxval=10000)
        gap = gcmd.get_int('GAP', 0, minval=0, maxval=10000)
        address = self._i2c_address(gcmd, 'ADDR', None)
        start = self._queue_start((ms + gap) / 1000.)
        if freq > 0 and ms > 0 and self.buzzers:
            self.buzzers.note(freq, ms, start, address)

    def cmd_BUZZ_TUNE(self, gcmd):
        '''Every note written at its own time from the start: none waits on the one before.'''
        try:
            voices = [parse_voice(gcmd.get(f'V{i}'), gcmd.get_int(f'OCT{i}', 0, minval=-3, maxval=3))
                      for i in (1, 2, 3, 4) if gcmd.get(f'V{i}', None)]
        except ValueError as e:
            raise gcmd.error(f"[Buzzer] {e}")
        length = max((sum(ms + gap for _, ms, gap in v) for v in voices), default=0) / 1000.
        start = self._queue_start(length)
        if self.buzzers:
            self.buzzers.play(voices, start)

    def cmd_MOTOR_TUNE(self, gcmd):
        '''The X/Y motors play a tune (motor_tune.py). Not in a plot, nor with motion locked.'''
        if self.maint.locked:
            raise gcmd.error(self.maint.refusal())
        if self._plotting():
            raise gcmd.error("[Motor tune] a plot runs")
        mode, wave = gcmd.get('MODE', 'shake').lower(), gcmd.get('WAVE', 'tri').lower()
        modes = tuple(gcmd.get(f'MODE{i}', mode).lower() for i in (1, 2, 3))
        if any(m not in TUNE_MODES for m in modes) or wave not in TUNE_WAVES:
            raise gcmd.error(f"[Motor tune] MODE: {'|'.join(TUNE_MODES)}, WAVE: {'|'.join(TUNE_WAVES)}")
        amp = gcmd.get_int('AMP', 4, minval=1, maxval=32)
        amps = (amp,) + tuple(gcmd.get_int(f'AMP{i}', amp, minval=1, maxval=32) for i in (2, 3))
        try:
            voices = [parse_voice(gcmd.get(f'V{i}'), gcmd.get_int(f'OCT{i}', 0, minval=-4, maxval=3))
                      if gcmd.get(f'V{i}', None) else [] for i in (1, 2, 3)]
            buzz = parse_voice(gcmd.get('BUZZ', ''), gcmd.get_int('BUZZOCT', 0, minval=-3, maxval=3))
        except ValueError as e:
            raise gcmd.error(f"[Motor tune] {e}")
        buzz_s = sum(ms + gap for _, ms, gap in buzz) / 1000.

        def piezo(print_time):
            '''The piezo's voice from the motors' start (print time -> reactor time), on LIT's clock.'''
            if not (buzz and self.buzzers):
                return
            mcu = self.printer.lookup_object('mcu')
            now = self.reactor.monotonic()
            start = now + max(0., print_time - mcu.estimated_print_time(now))
            self._sound_until = max(self._sound_until, start + buzz_s)
            self.buzzers.play([buzz], start)
        if not any(voices):
            raise gcmd.error("[Motor tune] V1=, V2= or V3=: NAME:MS[:GAP] notes")
        shaken = [(v, turn_bytes(wave, a)) for v, m, a in zip(voices, modes, amps) if v and m == 'shake']
        load, backlog = link_load(shaken), link_backlog(shaken, self.tune_link)
        if backlog > self.tune_backlog:
            raise gcmd.error(f"[Motor tune] the shakes would queue {backlog / 1000:.1f} KB for the Melzi (at "
                             f"{load / 1000:.1f} KB/s, the link ~{self.tune_link / 1000:.0f}), over "
                             f"{self.tune_backlog / 1000:.1f}: fewer, shorter or lower shake notes (OCT1=-1)")
        names = (('stepper_y', 'stepper_x') if gcmd.get_int('SWAP', 0) else ('stepper_x', 'stepper_y')) + ('stepper_z',)
        toolhead = self.printer.lookup_object('toolhead')
        moving = any(v and m == 'move' for v, m in zip(voices, modes))
        plans, reach = [], None
        try:
            if moving:
                if toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
                    raise gcmd.error("[Motor tune] MODE=move: home first (G28)")
                pos = toolhead.get_position()
                if pos[2] < self.tune_min_z:
                    raise gcmd.error(f"[Motor tune] MODE=move at Z{pos[2]:.2f}: Z{self.tune_min_z:g} or higher first")
                reach = reach_in(pos, self.tune_area)
                if reach < 10.:
                    raise gcmd.error(f"[Motor tune] X{pos[0]:.0f} Y{pos[1]:.0f}: {reach:.0f} mm inside "
                                     f"motor_tune_area {self.tune_area}, move toward its middle first")
                z_max = toolhead.get_status(self.reactor.monotonic())['axis_maximum'][2] - 0.5
                if voices[2] and modes[2] == 'move' and not (
                        pos[2] - self.tune_z_reach >= self.tune_min_z and pos[2] + self.tune_z_reach <= z_max):
                    raise gcmd.error(f"[Motor tune] V3 moved at Z{pos[2]:.2f}: needs Z "
                                     f"{self.tune_min_z + self.tune_z_reach:g}..{z_max - self.tune_z_reach:g}")
            moved_xy = {}       # index in plans -> how to plan it again
            for name, notes, m, a in zip(names, voices, modes, amps):
                if not notes:
                    continue
                s = self.motors.stepper(name)
                if m == 'move' and name == 'stepper_z':
                    plans.append((s, *move_plan(notes, self.tune_z_full_step, self.tune_z_reach, self.tune_z_accel,
                                                return_v=1., v_max=self.tune_z_max_v)))
                elif m == 'move':
                    full_step = s.get_rotation_distance()[0] / self.tune_full_steps
                    v_max = toolhead.get_status(self.reactor.monotonic())['max_velocity']
                    moved_xy[len(plans)] = lambda r, s=s, n=notes, f=full_step, v=v_max: (
                        s, *move_plan(n, f, r, self.tune_accel, v_max=v))
                    plans.append(moved_xy[len(plans)](reach))
                else:
                    plans.append((s, *shake_plan(notes, a * s.get_step_dist(), wave)))
            if moved_xy:
                # A and B share the head's room: it is off (a + b) / 2 in X and (a - b) / 2 in Y, so the
                # motor running wider may have 2 x reach less what the other runs (the other idle: all of
                # it). A long note then runs in one go instead of turning back mid-note (fmart's F#).
                xy = [i for i, p in enumerate(plans) if p[0].get_name() != 'stepper_z']
                wide = max(moved_xy, key=lambda i: excursion(plans[i][1]))
                others = [excursion(plans[i][1]) for i in xy if i != wide]
                plans[wide] = moved_xy[wide](2. * reach - max(others, default=0.))
        except ValueError as e:
            raise gcmd.error(f"[Motor tune] {e}")
        off = self.motors.play(plans, enable=not moving, at_start=piezo, length=buzz_s if self.buzzers else 0.)
        if any(off):
            toolhead.get_kinematics().clear_homing_state('xy')
            raise gcmd.error(f"[Motor tune] the motors ended {off} microsteps off where they began: XY "
                             f"unhomed, G28 before moving")
        used = [m for v, m in zip(voices, modes) if v]
        gcmd.respond_info(f"[Motor tune] {'/'.join(used)}" + (f" {wave}" if 'shake' in used else '')
                          + f", {max(p[2] for p in plans):.1f} s" + (f", {load / 1000:.1f} KB/s" if load else ''))

    def _singing(self):
        save_variables = self.printer.lookup_object('save_variables', None)
        return bool(save_variables and save_variables.allVariables.get('motor_sing'))

    def cmd_MOTOR_SING(self, gcmd):
        on = gcmd.get_int('ON', None, minval=0, maxval=1)
        if on is not None:
            self._save_vars({'motor_sing': bool(on)})
        gcmd.respond_info(f"[Motor tune] singing {'on' if self._singing() else 'off'}: moves (SING_MOVE) and chirps "
                          f"(MOTOR_CHIRP)")

    def cmd_SING_MOVE(self, gcmd):
        '''A G1, singing into its stop (motor_tune.sing_points). The G1s check the move as any would; F stays
        the speed for the G1s after it.'''
        target = {a: gcmd.get_float(a, None) for a in 'XYZ'}
        feed = gcmd.get_float('F', above=0.)
        text = gcmd.get('NOTES', '')
        gcode_move = self.printer.lookup_object('gcode_move')
        st = gcode_move.get_status(self.reactor.monotonic())
        axes = [a for a in 'XYZ' if target[a] is not None]
        plain = 'G1 ' + ' '.join(f"{a}{target[a]:.4f}" for a in axes) + f" F{feed:g}"
        if not (text and axes and st['absolute_coordinates'] and self._singing()):
            self.gcode.run_script_from_command(plain)
            return
        try:
            notes = parse_notes(text)
        except ValueError as e:
            raise gcmd.error(f"[Motor tune] SING_MOVE: {e}")
        start = tuple(st['gcode_position'][:3])
        end = tuple(target[a] if target[a] is not None else start[i] for i, a in enumerate('XYZ'))
        points = sing_points(start, end, feed / 60., notes, gcmd.get_float('BEAT', self.sing_beat, above=0.),
                             0.16, self.tune_z_full_step, self.tune_z_max_v)
        lines = ['G1 ' + ' '.join(f"{a}{p[i]:.4f}" for i, a in enumerate('XYZ') if a in axes) + f" F{v * 60.:.2f}"
                 for p, v in points]
        self.gcode.run_script_from_command('\n'.join(lines + [f"G1 F{feed:g}"]))

    def cmd_MOTOR_CHIRP(self, gcmd):
        '''A short shake on the motors in place, or ELSE: in a plot too (the head moves under 0.05 mm),
        and never an error, as a beep in a routine mustn't stop it.'''
        other = gcmd.get('ELSE', '')

        def instead(why=''):
            if why:
                logging.info("[Motor tune] chirp: %s, %s instead", why, other or 'nothing')
            if other:
                self.gcode.run_script_from_command(other)

        if not self._singing() or self.maint.locked or self.printer.is_shutdown():
            return instead()
        try:
            amp = gcmd.get_int('AMP', 4, minval=1, maxval=16)
            voices = [parse_voice(gcmd.get(f'V{i}', '') or '') for i in (1, 2, 3)]
            per_turn = turn_bytes('tri', amp)
            if link_backlog([(v, per_turn) for v in voices if v], self.tune_link) > self.tune_backlog:
                return instead("over the link's backlog")
            plans = []
            for name, notes in zip(('stepper_x', 'stepper_y', 'stepper_z'), voices):
                if notes:
                    s = self.motors.stepper(name)
                    plans.append((s, *shake_plan(notes, amp * s.get_step_dist(), 'tri')))
            if not plans:
                return instead('no notes')
            off = self.motors.play(plans, enable=True)
        except Exception as e:      # a beep in a routine never stops it
            return instead(str(e))
        if any(off):
            self.printer.lookup_object('toolhead').get_kinematics().clear_homing_state('xy')
            self.gcode.respond_info(f"[Motor tune] chirp: the motors ended {off} microsteps off: XY unhomed")

    def _play(self, freq, ms, address=None):
        if self.buzzers:
            self.buzzers.tone(freq, ms, address)

    @staticmethod
    def _i2c_address(gcmd, name, *default):
        return gcmd.get(name, *default, parser=lambda v: int(v, 0), minval=0x08, maxval=0x77)

    def cmd_LIT_BUZZER_ADDRESS(self, gcmd):
        '''Moves a Modulino, checked by a scan before and after. Not during a print: the
        write resets the module and a failed one makes LIT recover the whole bus.'''
        new = self._i2c_address(gcmd, 'NEW')
        old = self._i2c_address(gcmd, 'OLD', self.buzzer_address)
        if self._printing():
            raise gcmd.error("[LIT] not while printing")
        lit = self._lit(gcmd)
        try:
            found = self._qwiic_scan(lit)
            if old not in found:
                raise gcmd.error(f"[LIT] nothing at 0x{old:02x}")
            if new in found:
                raise gcmd.error(f"[LIT] 0x{new:02x} is taken")
            try:
                set_address(lit, new, old)
            except OSError as e:
                logging.info("[LIT] buzzer address: %s", e)
            self.reactor.pause(self.reactor.monotonic() + 1.)
            found = self._qwiic_scan(lit)
        except OSError as e:
            raise gcmd.error(f"[LIT] {e}")
        if new not in found or old in found:
            raise gcmd.error("[LIT] not moved, Qwiic: " + ', '.join(f'0x{a:02x}' for a in found))
        gcmd.respond_info(f"[LIT] buzzer moved 0x{old:02x} -> 0x{new:02x}")

    # Night: every light of limn's off. _UI.night says it (dipanel, the key panels' bridge read it); the dock
    # strip is ours. Idle (motors off) -> night, motion -> day; a boop and the panels' keys wake it too.
    def _night(self):
        ui = self.printer.lookup_object('gcode_macro _UI', None)
        return bool(ui and ui.variables.get('night'))

    def _set_night(self, on):
        if on == self._night():
            return
        self._set_macro_vars('_UI', {'night': 1 if on else 0})
        self._strip_sent = None
        if self.leds and self._leds_from is not None:
            self.reactor.register_callback(lambda e: self._render_leds())
        logging.info("[night] %s", 'lights off' if on else 'lights on')

    def _night_later(self, on):
        if on and not self.night_when_idle:
            return
        self.reactor.register_callback(lambda e: self._set_night(on))

    def cmd_NIGHT(self, gcmd):
        self._set_night(True)
        gcmd.respond_info("[night] lights off: a key, a pad, a boop, any motion or WAKE brings them back")

    def cmd_WAKE(self, gcmd):
        self._set_night(False)

    def cmd_LIT_PX(self, gcmd):
        lit = self._lit(gcmd)
        colors = None if gcmd.get_int('OFF', 0) else gcmd.get('COLORS').replace(' ', '').split(',')
        try:
            gcmd.respond_info(f"[LIT] {lit.px(gcmd.get_int('FIRST', 0, minval=0), colors)}")
        except (ValueError, TimeoutError) as e:
            raise gcmd.error(str(e))

    def cmd_LIT_SERVO(self, gcmd):
        if self.maint.locked:
            raise gcmd.error(self.maint.refusal())
        lit = self._lit(gcmd)
        us = gcmd.get_int('US', minval=500, maxval=2500)
        ms = gcmd.get_int('MS', 500, minval=0, maxval=3000)
        try:
            gcmd.respond_info(f"[LIT] {lit.servo(us, ms)}")
        except TimeoutError as e:
            raise gcmd.error(str(e))

    def _qwiic_scan(self, lit):
        '''LIT's Qwiic addresses, a read each, the tag reader never probed and no tag listen
        on its way (ToolHolder.without_tags).'''
        if self.holder is None:
            return lit.i2c_probe()
        return self.holder.without_tags(lambda: lit.i2c_probe(skip=(self.holder.nfc.address,)))

    def cmd_LIT_QWIIC_SCAN(self, gcmd):
        lit = self._lit(gcmd)
        try:
            found = self._qwiic_scan(lit)
        except OSError as e:
            raise gcmd.error(f"[LIT] {e}")
        tag = '' if self.holder is None else \
            f" (0x{self.holder.nfc.address:02x} tag reader not probed: {'ready' if self.holder.nfc_ready else 'not answering'})"
        gcmd.respond_info("[LIT] Qwiic: " + (', '.join(f'0x{a:02x}' for a in found) or 'nothing answers') + tag)

    # The vacuum bed (vacuum.py)
    def _vacuum_fans(self):
        '''The fans on (output_pin vacuum), None: no such pin. Off through a shutdown (its shutdown_value).'''
        pin = self.printer.lookup_object('output_pin vacuum', None)
        if pin is None:
            return None
        if self.printer.is_shutdown():
            return False
        return bool(pin.get_status(self.reactor.monotonic()).get('value'))

    def cmd_VACUUM_STATUS(self, gcmd):
        if self.vacuum is None:
            raise gcmd.error("[Vacuum] no sensor: vacuum_sensor_address in [limn]")
        gcmd.respond_info(self.vacuum.describe(self.reactor.monotonic()))

    # Docking with LIT (docking.py)
    def _holder_geometry(self, tool):
        '''Holder `tool`: the saved calibration (dock_holders) over _DOCK_HOME's variables.'''
        macro = self.printer.lookup_object('gcode_macro _DOCK_HOME', None)
        v = macro.variables if macro else {}
        p = f'tool_{tool}_'
        if p + 'x' not in v:
            raise DockError(f"no holder {tool} in _DOCK_HOME")
        z = float(v[p + 'z'])
        h = Holder(tool, float(v[p + 'x']), float(v[p + 'y']), z, float(v[p + 'dx']), float(v.get(p + 'zc', z)))
        saved = (self._vars().get('dock_holders') or {}).get(str(tool))
        if isinstance(saved, dict):
            for k in ('x', 'y', 'z', 'dx', 'zc', 'a'):
                if k in saved:
                    setattr(h, k, float(saved[k]))
        return h, isinstance(saved, dict)

    def _docking(self, gcmd):
        lit = self._lit(gcmd)
        if self.manual:
            raise gcmd.error("[Dock] a tool docked by hand is on the carriage: DOCK_CLEAR first")
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic())['homed_axes'] != 'xyz':
            raise gcmd.error("[Dock] home first")
        return Docking(_KlipperDockIO(self, gcmd, lit)), lit

    def _dock_run(self, gcmd, fn, motors_off=True):
        '''Runs fn() with LIT at the log rate; a DockError becomes the command's error. motors_off: a
        failure turns them off (a pick: the tool may hang anywhere); a return leaves the head out of the
        dock and homed, the motors on (2026-11-19: M84 there left a pen on and nothing homed).'''
        dock, lit = self._docking(gcmd)
        if not lit.log:
            lit.rate(LOG_HZ)
        self._dock_busy = True      # docking has its own force guards; the crash watch steps aside
        try:
            return fn(dock)
        except DockError as e:
            if motors_off and 'motors off' not in str(e):   # a pick gone wrong: free to clear it by hand
                try:
                    dock.give_up()
                except Exception:
                    pass
                e = f"{e} (motors off: clear it by hand, then home)"
            raise gcmd.error(f"[Dock] {e}")
        except (OSError,) + ROUTINE_ERRORS as e:
            raise gcmd.error(f"[Dock] {e}")
        finally:
            self._dock_busy = False
            if not lit.log:
                lit.rate(STREAM_HZ)

    def cmd_TOOL_PICK(self, gcmd):
        tool = gcmd.get_int('T')
        push = gcmd.get_float('PUSH', 0.3, minval=0., maxval=1.)
        second = gcmd.get('SECOND', 'auto').lower()
        if second not in ('auto', 'holder', 'air'):
            raise gcmd.error("[Dock] SECOND=auto|holder|air")
        h, saved = self._holder_geometry(tool)
        r = self._dock_run(gcmd, lambda d: d.pick_safe(h, push=push, second=second))
        gcmd.respond_info(f"[Dock] picked {tool} ({'calibrated' if saved else '_DOCK_HOME'}): tool {r['kind']}, "
                          f"lock 2 in the {r['second']}, lock 1 at {r['lock1_g']:+.0f} g, carried "
                          f"{r['carried_g']:+.0f} g, peak {r['peak_g']:.0f} g")

    def cmd_TOOL_RETURN(self, gcmd):
        tool = gcmd.get_int('T')
        depth = gcmd.get_float('DEPTH', 0., minval=0., maxval=1.)
        unlock_at = gcmd.get_float('UNLOCK_AT', -1., maxval=9.)
        unlock_at = unlock_at if unlock_at >= 0 else None
        # holder: K opens inside, UNLOCK_AT mm before the lock X (the rack's jaws hold the tool); approach: before
        # going in, the head's magnets alone carry it (2026-12-06: a top-heavy th7 tool fell off that way)
        open_first = gcmd.get('OPEN', 'holder').lower() == 'approach'
        seat_it = bool(gcmd.get_int('SEAT', 1))     # on from the switch to the lock X before leaving (2026-12-06)
        h, saved = self._holder_geometry(tool)
        r = self._dock_run(gcmd, lambda d: d.put_back_safe(h, depth=depth, unlock_at=unlock_at, open_first=open_first,
                                                           seat_it=seat_it), motors_off=False)
        gcmd.respond_info(f"[Dock] returned {tool}: switch at X{r['switch_x']:g}, seated to X{r['seat_x']:g}, key opened "
                          f"at X{r['unlocked_at']:g}, ride {r['ride_g']:.0f} g")

    def cmd_TOOL_HANDOFF(self, gcmd):
        '''The carried tool into a hand: the head to X Y at Z (homed, out of the dock), beeps, WAIT s,
        then the key opens (twice) and the tool is no longer carried: back into its holder by hand.
        The way out when a return fails (2026-11-19: before, the motors went off with the pen on).'''
        tool = self._carried()
        if not tool:
            raise gcmd.error("[Dock] no tool is carried")
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic())['homed_axes'] != 'xyz':
            raise gcmd.error("[Dock] home first (G28: the tool can stay on)")
        x, y = gcmd.get_float('X', 60.0), gcmd.get_float('Y', 60.0)
        z = gcmd.get_float('Z', 9.0, minval=self.safe_z)
        wait = gcmd.get_float('WAIT', 8.0, minval=2.0, maxval=60.0)
        self.gcode.run_script_from_command(f"G90\nG1 Z{z:.2f} F600\nG1 X{x:.2f} Y{y:.2f} F6000\nM400")
        gcmd.respond_info(f"[Dock] hold tool {tool}: the key opens in {wait:g} s")
        self._beep_twice()
        self.reactor.pause(self.reactor.monotonic() + wait)
        self.gcode.run_script_from_command("K_UNLOCK IN_HOLDER=1\nK_UNLOCK IN_HOLDER=1\nDOCK_RESET")
        gcmd.respond_info(f"[Dock] {tool} handed off: put it into its holder by hand")

    def cmd_TOOL_HOLDER_ADJUST(self, gcmd):
        tool = gcmd.get_int('T')
        moves = {k: gcmd.get_float(k.upper(), 0., minval=-3., maxval=3.) for k in ('x', 'y', 'z', 'zc')}
        if not any(moves.values()):
            raise gcmd.error("[Dock] give X=, Y=, Z= or ZC= (mm, -3..3)")
        try:
            h, _ = self._holder_geometry(tool)
        except DockError as e:
            raise gcmd.error(f"[Dock] {e}")
        before = (h.lock_x, h.y, h.z, h.zc)
        h.dx, h.y, h.z, h.zc = (round(h.dx + moves['x'], 3), round(h.y + moves['y'], 3), round(h.z + moves['z'], 3),
                                round(h.zc + moves['zc'] + moves['z'], 3))
        saved = dict(self._vars().get('dock_holders') or {})
        saved[str(tool)] = dict(holder_dict(h), at=time.strftime('%Y-%m-%d %H:%M'), by='adjust')
        self._save_vars({'dock_holders': saved})
        gcmd.respond_info(f"[Dock] holder {tool}: lock X{before[0]:g} -> {h.lock_x:g}, Y{before[1]:g} -> {h.y:g}, "
                          f"Z{before[2]:g} -> {h.z:g}, carried Z{before[3]:g} -> {h.zc:g} (saved)")

    def cmd_TOOL_HOLDER_CALIBRATE(self, gcmd):
        tool = gcmd.get_int('T')
        saved = dict(self._vars().get('dock_holders') or {})
        if gcmd.get_int('RESET', 0):
            saved.pop(str(tool), None)
            self._save_vars({'dock_holders': saved})
            gcmd.respond_info(f"[Dock] {tool}: back to _DOCK_HOME's values")
            return
        if self._carried():
            raise gcmd.error(f"[Dock] tool {self._carried()} is carried: UNDOCK first")
        h, _ = self._holder_geometry(tool)
        h.y = gcmd.get_float('Y', h.y)
        h.z = h.zc = gcmd.get_float('Z', h.z)
        h.dx = gcmd.get_float('X', h.lock_x) - h.x
        proof = gcmd.get_int('PROOF', 1)
        if self.holder:
            try:
                occupied = self.holder.sample()
            except (OSError, RuntimeError) as e:
                raise gcmd.error(f"[Dock] can't read the holders: {e}")
            if tool not in occupied:
                raise gcmd.error(f"[Dock] holder {tool} is empty: its tool goes in first")
            self.holder.quiet(tool)     # in and out of the holder all along: ours
        try:
            found = self._dock_run(gcmd, lambda d: d.calibrate(h, proof=proof))
        finally:
            if self.holder:
                self.holder.forget(tool)
                try:
                    self.holder.resync()
                except (OSError, RuntimeError):
                    pass
        saved[str(tool)] = dict(holder_dict(found), at=time.strftime('%Y-%m-%d %H:%M'))
        self._save_vars({'dock_holders': saved})
        gcmd.respond_info(
            f"[Dock] holder {tool}: Y{found.y:g} Z{found.z:g} lock X{found.lock_x:g} carried Z{found.zc:g} (saved). "
            f"For limn.cfg: variable_tool_{tool}_y: {found.y:g} / _z: {found.z:g} / _dx: {found.dx:g} / _zc: {found.zc:g}")

    # Tool holder
    def _attach_holder(self, holder):
        self.holder = holder
        self.leds = ToolLeds(holder.tools)
        self.leds.tags_on = self._tags_on()
        holder.on('ready', self._on_holders_ready)
        holder.on('change', self._on_holders_change)
        holder.on('status', self._on_holders_status)
        holder.on('scan', self._on_scan)

    def _probe_tag_reader(self):
        try:
            self.holder.begin_tag_reader()
        except TAG_ERRORS as e:
            self.gcode.respond_info(f"[Tag] no PN532: {e}")

    def _vars(self):
        return self.printer.lookup_object('save_variables').allVariables

    def _save_vars(self, values):
        save_variables = self.printer.lookup_object('save_variables')
        for key, value in values.items():
            gcmd = self.gcode.create_gcode_command(
                'SAVE_VARIABLE', 'SAVE_VARIABLE', {'VARIABLE': key, 'VALUE': repr(value)})
            save_variables.cmd_SAVE_VARIABLE(gcmd)

    def _reconcile(self, occupied, startup=False):
        '''The saved carried tool against the holders.'''
        carried = int(self._vars().get('currently_docked_tool', 0) or 0)
        if carried and carried in occupied:
            self._save_vars(CARRIAGE_VARS)
            self.gcode.respond_info(f"[Tool holder] {carried} is in its holder, not on the carriage: "
                                    f"cleared the carried tool")
        elif startup and not carried and self.holder.tools - occupied:
            self.leds.manual((), self.reactor.monotonic())
            self.gcode.respond_info(f"[Tool holder] holders {sorted(self.holder.tools - occupied)} are "
                                    f"empty and no tool is saved as carried")

    def _on_holders_status(self, ok):
        if not ok:
            self.leds.lost(self.reactor.monotonic())
        self._request_leds()

    def _on_holders_ready(self, occupied):
        logging.info("[Tool holder] occupied: %s", sorted(occupied))
        if self.leds:
            self.leds.tags_on = self._tags_on()     # the saved switch is in by now
        self._reconcile(occupied, startup=True)
        gone = self._prune_tags(occupied)
        if gone:
            self.gcode.respond_info(f"[Tag] holders {gone} are empty: their old tag entries dropped")
        self._sync_drying()
        self._request_leds()

    def _on_holders_change(self, occupied, added, removed, manual):
        for tool in sorted(added | removed):
            how = 'manual' if tool in manual else 'expected'
            what = 'returned' if tool in added else 'removed'
            msg = f"[Tool holder] {tool}: tool {what} ({how})"
            logging.info(msg)
            self.gcode.respond_info(msg)
        if manual:
            now = self.holder.changed_at
            self.last_manual = {'at': now, 'added': sorted(added & manual),
                                'removed': sorted(removed & manual)}
            scanned = self._take_scan(sorted(added & manual), now)
            tags = self._tags()
            if scanned or any(str(t) in tags and not tags[str(t)].get('stale') for t in manual):
                for t in manual:
                    if str(t) in tags:
                        tags[str(t)]['stale'] = True
                if scanned:
                    holder, tag = scanned
                    tags[str(holder)] = self._tag_entry(tag, 'hand')
                self._save_vars({'tool_tags': tags})
            if scanned and self.swap:
                self._check_swap(*scanned)
            elif self.swap and self.swap['holder'] in added and not self._tags_on():
                want, self.swap = self.swap, None           # tags off: the tool put in is the one asked for
                if want['calibrate']:
                    self._calibrate_next.add(want['holder'])
                self.gcode.respond_info(f"[Swap] Holder {want['holder']} has a tool (tags off: taken as "
                                        f"{want['name']}): going on")
                self._resume()
            elif self.swap and self.swap['holder'] in added and not scanned:
                self.gcode.respond_info(f"[Swap] Holder {self.swap['holder']} has a tool, but it wasn't scanned: "
                                        f"take it out, hold it to the reader until it beeps, put it back")
            self.leds.manual(manual, now)
            self._wake(now)
            if not self.holder.busy():
                self._reconcile(occupied)
        self._follow_tags(added - manual)
        self._prune_tags(occupied, keep=removed - manual)
        self._sync_drying()
        self._request_leds()
        self.printer.send_event("limn:tool_holder_changed", occupied, added, removed, manual)

    def _follow_tags(self, ours):
        '''The carried tool put into another holder by our own move (SWAP_HOLDER): its entry goes with it.'''
        carried = self._carried()
        tags = self._tags()
        moved = [t for t in ours if carried and t != carried and str(carried) in tags]
        for t in moved[:1]:
            tags[str(t)] = tags.pop(str(carried))
            self._save_vars({'tool_tags': tags})

    def _prune_tags(self, occupied, keep=()):
        '''An empty holder has no tag entry: its tool is gone (by hand, or moved), whatever was read
        there before. Kept: the carried tool's holder, and `keep` (a pick under way: emptied by our
        own move, the carried tool not saved yet). User 2026-12-08: empty holders still said "knife".'''
        if not self.holder:
            return []
        carried = self._carried()
        tags = self._tags()
        gone = [h for h in tags if h.isdigit() and int(h) in self.holder.tools and int(h) not in occupied
                and int(h) != carried and int(h) not in keep]
        for h in gone:
            del tags[h]
        if gone:
            self._save_vars({'tool_tags': tags})
            logging.info("[Tag] holders %s are empty: their tag entries dropped", gone)
        return gone

    def _require_holder(self, gcmd):
        if not self.holder:
            raise gcmd.error("[Tool holder] not configured, see tool_holder_i2c_bus in [limn]")

    def _wait_moves(self):
        self.printer.lookup_object('toolhead').wait_moves()

    def cmd_TOOL_HOLDERS(self, gcmd):
        self._require_holder(gcmd)
        try:
            occupied = self.holder.sample()
        except (OSError, RuntimeError) as e:
            raise gcmd.error(f"[Tool holder] can't read the holders: {e}")
        gcmd.respond_info(f"[Tool holder] occupied: {sorted(occupied)}, "
                          f"empty: {sorted(self.holder.tools - occupied)}")

    def cmd_TOOL_HOLDER_CHECK(self, gcmd):
        tool = gcmd.get_int('T')
        expect = gcmd.get('EXPECT').lower()
        if expect not in ('occupied', 'empty'):
            raise gcmd.error("[Tool holder] EXPECT=occupied|empty")
        if not self.holder:
            gcmd.respond_info("[Tool holder] not configured, not checking")
            return
        if tool not in self.holder.tools:
            raise gcmd.error(f"[Tool holder] no holder for tool {tool}")
        self._wait_moves()
        arm = gcmd.get_int('ARM', 0)
        try:
            occupied = tool in self.holder.sample()
        except (OSError, RuntimeError) as e:
            self._check_failed(tool)
            raise gcmd.error(f"[Tool holder] can't read the holders: {e}")
        if occupied != (expect == 'occupied'):
            self._check_failed(tool)
            raise gcmd.error(f"[Tool holder] holder {tool} is {'occupied' if occupied else 'empty'}, "
                             f"expected {expect}")
        if arm:
            self.holder.expect(tool, not occupied)
            self.leds.start(tool)
        elif tool == self.leds.active and self.leds.phase in ('approach', 'engage', 'leave'):
            self.leds.done(self.reactor.monotonic())
        self._request_leds()

    def _check_failed(self, tool):
        self.holder.forget(tool)
        self.leds.failed(tool, self.reactor.monotonic())
        self._request_leds()

    def cmd_TOOL_CHANGE_PHASE(self, gcmd):
        phase = gcmd.get('PHASE').lower()
        if phase not in ('engage', 'leave', 'idle'):
            raise gcmd.error("[Tool holder] PHASE=engage|leave|idle")
        if self.leds:
            self.leds.set_phase(phase)
            self._request_leds()

    def cmd_TOOL_LEDS(self, gcmd):
        if not self.leds:
            raise gcmd.error("[Tool holder] not configured, no LEDs to draw")
        self._led_states.clear()
        states = self._render_leds()
        gcmd.respond_info("[LEDs] " + ", ".join(f"{k}={v}" for k, v in states.items() if v))

    # LEDs: ToolLeds says what, the led_effect sections of leds.cfg how
    def _knife_on(self):
        '''Whether the carried tool is a knife (its tag's pen's kind in the library); looked up at most once
        a second (every LIT sample asks).'''
        now = self.reactor.monotonic()
        carried = self._carried()
        when, was, knife = self._knife_seen
        if now - when < 1.0 and was == carried:
            return knife
        knife = False
        if carried:
            self._pen_dry()
            tag = self._tags().get(str(carried)) or {}
            knife = self._pens[4].get(tag.get('pen') or '') == 'knife'
        self._knife_seen = (now, carried, knife)
        return knife

    def _carried(self):
        try:
            return int(self._vars().get('currently_docked_tool', 0) or 0)
        except (KeyError, ValueError, TypeError):
            return 0

    def _request_leds(self):
        '''Redraw soon: after the command running now, so saved variables are in.'''
        if self.leds and self._leds_from is not None and not self._led_pending \
                and self.reactor.monotonic() >= self._leds_from:
            self._led_pending = True
            self.reactor.register_callback(lambda e: self._render_leds())

    def _on_led_timer(self, eventtime):
        self._request_leds()
        return self.reactor.NEVER

    def _render_leds(self):
        self._led_pending = False
        now = self.reactor.monotonic()
        sheet = self._sheet_status()
        states = self.leds.desired(now, self.holder.occupied, self.holder.ok, self._carried(), self._dry_stages,
                                   activity=self._wipe_wait or self._sheet_activity or self._activity,
                                   sheet_full=bool(sheet and sheet['full']), progress=self._led_progress)
        for name, state in states.items():
            self._set_led(name, state)
        self._set_strip(states)
        for tool, button in tool_buttons(states, self._carried()).items():
            if tool in self.tool_macros:
                self._set_macro_vars(self.tool_macros[tool], button)
        next_change = self.leds.next_change(now)
        if next_change is not None and self._led_timer is not None:
            self.reactor.update_timer(self._led_timer, next_change + 0.05)
        return states

    def _set_macro_vars(self, name, values):
        '''Sets the macro's variables that changed; they must be declared (variable_color: '').'''
        macro = self.printer.lookup_object('gcode_macro ' + name, None)
        if macro is None:
            return
        for key, value in values.items():
            if macro.variables.get(key) == value:
                continue
            try:
                macro.cmd_SET_GCODE_VARIABLE(self.gcode.create_gcode_command(
                    'SET_GCODE_VARIABLE', 'SET_GCODE_VARIABLE', {'VARIABLE': key, 'VALUE': repr(value)}))
            except self.gcode.error:
                if (name, key) not in self._macro_missing:
                    self._macro_missing.add((name, key))
                    logging.info("[Tool holder] [gcode_macro %s] has no variable_%s, not showing it", name, key)

    def _set_strip(self, states):
        '''The holder states on LIT's dock strip: one px() when they change, not waited for.'''
        if not (self.lit and self.strip_segments and self.lit.link.connected):
            return
        colors = strip_colors(states, self.strip_segments, self.strip_len)
        if self._night():
            colors = ['000000'] * len(colors)
        if colors != self._strip_sent:
            try:
                self.lit.link.send(f"px(0,{','.join(colors)})")
                self._strip_sent = colors
            except ConnectionError:
                self._strip_sent = None

    def _set_led(self, name, state):
        effect = self.printer.lookup_object('led_effect ' + name, None)
        if effect is None:
            # Exported all the same (printer.limn.leds): the UI matrix is dipanel's, not Klipper's
            self._led_states[name] = state
            if name not in self._led_missing and not name.startswith('ui_'):
                self._led_missing.add(name)
                logging.info("[LEDs] no [led_effect %s], not showing it", name)
            return
        if name in self._led_states and self._led_states[name] == state \
                and bool(getattr(effect, 'enabled', False)) == (state is not None):
            return
        params = {'STOP': '1', 'FADETIME': '0.3'} if state is None else {'STATE': state}
        if state is not None and name.startswith(STAGE_LEDS):
            params['FADETIME'] = '0.4'      # the stage's turns cross-fade (leds.py)
        effect.cmd_SET_LED_EFFECT(self.gcode.create_gcode_command('SET_LED_EFFECT', 'SET_LED_EFFECT', params))
        self._led_states[name] = state

    def _at_reader(self, gcmd, attempt, state='reading'):
        '''Goes to the reader and runs `attempt` (-> Tag, None: no tag), nudging the
        reader between tries: it doesn't always extend all the way. state: what the UI
        shows meanwhile, reading or writing. -> (Tag, tries, error)'''
        self._at_reader_now = True
        try:
            return self._at_reader_tries(gcmd, attempt, state)
        finally:
            self._at_reader_now = False

    def _at_reader_tries(self, gcmd, attempt, state='reading'):
        move = gcmd.get_int('MOVE', 1)
        tries = 1 + (self.tag_retries if move else 0)
        if move:
            self.gcode.run_script_from_command("_RFID_HOME")
        self._wait_moves()
        self._set_tag(self.tag, state)
        error = None
        for n in range(1, tries + 1):
            if n > 1:
                gcmd.respond_info(f"[Tag] {error}, nudging the reader ({n}/{tries})")
                self._nudge_reader(n - 1)
            try:
                tag = attempt()
            except TAG_ERRORS as e:
                error = str(e)
                continue
            if tag is not None:
                if n > 1:
                    logging.info("[Tag] read on try %d/%d", n, tries)
                return tag, n, None
            error = 'no tag'
        return None, tries, error

    def _set_tag(self, tag, state):
        self.tag = tag
        self.leds.tag(state, self._carried(), self.reactor.monotonic())
        self._request_leds()

    def _nudge_reader(self, attempt):
        '''_RFID_NUDGE: with T= it goes into the carried tool's holder and out again,
        which pushes the reader out. Only when that holder reads empty.'''
        tool = self._carried()
        try:
            reenter = tool in self.holder.tools and tool not in self.holder.sample()
        except (OSError, RuntimeError):
            reenter = False
        if not reenter:
            tool = 0
        if tool:
            self.holder.quiet(tool)         # the tool in its holder for a moment is ours
        try:
            self.gcode.run_script_from_command(f"_RFID_NUDGE ATTEMPT={attempt} T={tool}")
            self._wait_moves()
        finally:
            if tool:
                try:
                    self.holder.resync()
                except (OSError, RuntimeError):
                    pass
                self.holder.forget(tool)
                self._request_leds()

    def _tags(self):
        '''The last tag read of each holder's tool, by holder (as a string: it goes through
        JSON), kept as `tool_tags` in the saved variables: the web UI takes the pens from
        it. `stale`: a hand changed that holder since, it may hold another tool now.'''
        if self._holder_tags is None:
            saved = self._vars().get('tool_tags') or {}
            self._holder_tags = {str(k): dict(v) for k, v in saved.items()} if isinstance(saved, dict) else {}
        return self._holder_tags

    @staticmethod
    def _tag_entry(tag, by):
        '''A holder's entry in `tool_tags`; by: dock (read on the carriage) or hand (scanned).'''
        return {'uid': tag.uid, 'name': tag.name, 'pen': tag.pen, 'color': tag.color,
                'dx': tag.dx, 'dy': tag.dy, 'dz': tag.dz, 'reference': tag.reference,
                'pump': tag.pump, 'pumps': tag.pumps, 'pump_every': tag.pump_every, 'format': tag.format,
                'at': round(time.time()), 'stale': False, 'by': by}

    def _apply_tag(self, tag, tries):
        self._save_vars({'tool_offset_x': tag.dx, 'tool_offset_y': tag.dy, 'tool_offset_z': tag.dz,
                         'tool_name': tag.name, 'tool_tag_uid': tag.uid})
        holder = self._carried()
        if holder:
            tags = self._tags()
            tags[str(holder)] = self._tag_entry(tag, 'dock')
            self._save_vars({'tool_tags': tags})
            self._sync_drying()
        self._set_tag({'ok': True, 'uid': tag.uid, 'dx': tag.dx, 'dy': tag.dy, 'dz': tag.dz,
                       'name': tag.name, 'reference': tag.reference, 'pen': tag.pen, 'color': tag.color,
                       'tries': tries, 'read_at': self.reactor.monotonic()}, 'ok')

    @staticmethod
    def _describe(tag):
        extra = ''.join(f" {v}" for v in (tag.pen, tag.color) if v)
        return (f"{tag.name}{' (reference)' if tag.reference else ''}{extra}: "
                f"dx={tag.dx} dy={tag.dy} dz={tag.dz}")

    # Tags held to the reader by hand (ToolHolder.start_scanning)
    def _printing(self):
        stats = self.printer.lookup_object('print_stats', None)
        return stats is not None and stats.get_status(self.reactor.monotonic()).get('state') == 'printing'

    def _scan_gate(self):
        '''-> s until the next listen, None: not now. Never in a tool change or a read
        at the reader: the carriage brings its own tool there. Nor under a tune: a listen polls
        the PN532 with a 250 ms bus timeout and the notes wait behind it.'''
        if self._at_reader_now or self.holder.busy() or (self.leds and self.leds.phase in CHANGE_PHASES):
            return None
        if not self._tags_on():
            return None                 # tags off: no hand scans
        now = self.reactor.monotonic()
        if now < self._sound_until:
            return None
        if now < self._awake_until or self.swap or (self.scan and now - self.scan['seen'] < SCAN_WINDOW):
            return SCAN_FAST
        return (self.scan_printing if self._printing() else self.scan_idle) or None

    def _wake(self, now):
        '''A hand on the holders: listen fast for a while, the tag LED says so.'''
        self._awake_until = now + SCAN_AWAKE
        if not (self.leds.hand_state != 'listening' and now < self.leds.hand_until):
            self.leds.hand('listening', now, self._awake_until)
        self._request_leds()

    def _beep(self, macro):
        '''From a timer: the G-code runs when Klipper has a moment, between a plot's lines.'''
        def run(eventtime):
            try:
                self.gcode.run_script(macro)
            except Exception:
                logging.exception("[Tag] %s", macro)
        self.reactor.register_callback(run)

    def _on_scan(self, tag):
        now = self.reactor.monotonic()
        if self.manual and tag.uid == self.manual['uid']:
            self._manual_clear(f"{tag.name} was held to the reader again")      # taken off by hand
            self._cleared = {'uid': tag.uid, 'seen': now}
            return
        if self._cleared and self._cleared['uid'] == tag.uid and now - self._cleared['seen'] < SCAN_SAME:
            self._cleared['seen'] = now         # still held there after taking it off: no new scan
            return
        if self._carried() and tag.uid in (self.tag.get('uid'), self._vars().get('tool_tag_uid')):
            return                  # the carried tool, near the reader
        last = self.scan
        self.scan = {'tag': tag, 'seen': now}
        self.leds.hand('scanned', now, now + SCAN_WINDOW)
        self._request_leds()
        if last and last['tag'].uid == tag.uid and now - last['seen'] < SCAN_SAME:
            return                  # still held there
        carriage = '' if self._carried() else f", or onto the carriage within {self.manual_window:.0f} s"
        self.gcode.respond_info(f"[Tag] Scanned {self._describe(tag)}: put it into its holder "
                                f"within {SCAN_WINDOW:.0f} s{carriage}")
        self._beep("_BUZZ_RFID_OK")
        if not self._carried():
            self._watch_key()

    def _take_scan(self, added, now):
        '''The holders a hand just filled -> (holder, Tag) when one took the scanned tool.'''
        scan = self.scan
        if not scan or not added:
            return None
        age = now - scan['seen']
        if age > SCAN_LATE:
            self.scan = None
            return None
        self.scan = None
        name = scan['tag'].name
        if age > SCAN_WINDOW:
            why = f"{name} was scanned {age:.0f} s ago, over {SCAN_WINDOW:.0f} s"
        elif len(added) > 1:
            why = f"{len(added)} holders filled at once ({', '.join(map(str, added))}), which one has {name}?"
        else:
            holder, = added
            self.gcode.respond_info(f"[Tag] Holder {holder} has {self._describe(scan['tag'])}")
            self.leds.hand('taken', now, now + SCAN_WINDOW)
            self._beep("_BUZZ_711")
            return holder, scan['tag']
        self.gcode.respond_info(f"[Tag] Not taking the scan: {why}. Scan it again and put it back, "
                                f"or TOOL_SCAN")
        self.leds.hand('late', now, now + SCAN_WINDOW)
        self._beep("_BUZZ_RFID_ERR")
        return None

    def _no_manual(self, gcmd, what):
        if self.manual:
            raise gcmd.error(f"[Dock] {self.manual['name']} was docked by hand: {what} would take it into the "
                             f"dock. Take it off and DOCK_CLEAR (or hold it to the reader) first")

    def _tags_on(self):
        '''RFID in use (TOOL_TAG_USE; on unless switched off, user 2026-12-09: "make rfid completely optional").'''
        try:
            return not self._vars().get('tags_off')
        except Exception:
            return True

    def cmd_TOOL_TAG_USE(self, gcmd):
        on = gcmd.get_int('ON', None, minval=0, maxval=1)
        if on is not None and bool(on) != self._tags_on():
            self._save_vars({'tags_off': not on})
            if not on:
                self.scan = None
            if self.leds:
                self.leds.tags_on = bool(on)
            self._request_leds()
        gcmd.respond_info("[Tag] tags on: read after each pick, hand scans heard" if self._tags_on() else
                          "[Tag] tags off: no reads, no hand scans; the plot takes the pens as set by hand "
                          "(TOOL_TAG_USE ON=1 to use them again)")

    def cmd_TOOL_TAG_READ(self, gcmd):
        self._require_holder(gcmd)
        if not self._tags_on():
            gcmd.respond_info("[Tag] tags off (TOOL_TAG_USE ON=1): not read")
            return
        self._no_manual(gcmd, "reading its tag")
        tag, tries, error = self._at_reader(gcmd, self.holder.read_tag)
        if tag is None:
            self._set_tag({'ok': False, 'error': error, 'tries': tries}, 'error')
            gcmd.respond_info(f"[Tag] read failed after {tries} tries: {error}")
            return
        self._apply_tag(tag, tries)
        gcmd.respond_info(f"[Tag] {self._describe(tag)}")
        self._tag_unfiled(gcmd)

    def cmd_TOOL_TAG_WRITE(self, gcmd):
        self._require_holder(gcmd)
        self._no_manual(gcmd, "writing its tag")
        # COLOR without the # (it starts a comment in G-code); COLOR=none clears it
        color = gcmd.get('COLOR', None)
        if color is not None:
            color = '' if color.strip().lower() in ('', 'none') else '#' + color.strip().lstrip('#')
        fields = {'dx': gcmd.get_float('DX', None), 'dy': gcmd.get_float('DY', None),
                  'dz': gcmd.get_float('DZ', None), 'name': gcmd.get('NAME', None),
                  'reference': gcmd.get_int('REFERENCE', None), 'pen': gcmd.get('PEN', None), 'color': color,
                  'pump': gcmd.get_float('PUMP', None), 'pumps': gcmd.get_int('PUMPS', None),
                  'pump_every': gcmd.get_float('PUMP_EVERY', None)}
        if all(v is None for v in fields.values()):
            raise gcmd.error("[Tag] nothing to write, give DX, DY, DZ, NAME, REFERENCE, PEN, COLOR, PUMP, PUMPS or PUMP_EVERY")
        try:
            from .tool_holder import encode_color, encode_flags, encode_pen
            if fields['pen'] is not None:
                encode_pen(fields['pen'])
            if color is not None:
                encode_color(color)
            encode_flags(False, fields['pump'], fields['pumps'], fields['pump_every'])
        except ValueError as e:
            raise gcmd.error(f"[Tag] {e}")
        tag, tries, error = self._at_reader(gcmd, lambda: self.holder.write_tag(**fields), 'writing')
        if tag is None:
            self._set_tag({'ok': False, 'error': error, 'tries': tries}, 'error')
            raise gcmd.error(f"[Tag] write failed after {tries} tries: {error}")
        self._apply_tag(tag, tries)
        gcmd.respond_info(f"[Tag] wrote {self._describe(tag)}")
        self._tag_unfiled(gcmd)

    def _tag_unfiled(self, gcmd):
        '''A tag read or written with no carried tool on record goes to no holder (printer.limn.tools, the pens the
        plot uses): say so (2026-12-05: written after a bare TOOL_PICK, the holder kept its old pen).'''
        if not self._carried():
            gcmd.respond_info("[Tag] no carried tool on record: not filed under a holder. "
                              "TOOL_SCAN T=<holder> reads it into the table")

    def cmd_TOOL_TAGS(self, gcmd):
        tags = self._tags()
        holders = sorted(self.holder.tools) if self.holder else sorted(int(k) for k in tags)
        lines = []
        for h in holders:
            t = tags.get(str(h))
            if not t:
                lines.append(f"{h}: not read")
                continue
            pen = ' '.join(v for v in (t.get('pen'), t.get('color')) if v) or 'no pen/colour (format 1)'
            lines.append(f"{h}: {t['name']}{' (reference)' if t.get('reference') else ''}, {pen}, "
                         f"dx={t['dx']} dy={t['dy']} dz={t['dz']}{', scanned by hand' if t.get('by') == 'hand' else ''}"
                         f"{', STALE: rescan' if t.get('stale') else ''}")
        gcmd.respond_info("[Tag] " + "\n".join(lines))

    def _swap_status(self):
        '''The swap waiting, while the print is paused for it (a cancelled one forgets it).'''
        if self.swap:
            stats = self.printer.lookup_object('print_stats', None)
            state = stats.get_status(self.reactor.monotonic()).get('state') if stats is not None else 'paused'
            if state not in ('paused', 'printing'):
                self.swap = None
        return dict(self.swap) if self.swap else None

    def _scan_status(self, eventtime):
        '''The tag held to the reader last, while a holder can still take it.'''
        if not self.scan or eventtime - self.scan['seen'] > SCAN_WINDOW:
            return None
        t = self.scan['tag']
        return {'uid': t.uid, 'name': t.name, 'pen': t.pen, 'color': t.color,
                'left': round(SCAN_WINDOW - (eventtime - self.scan['seen']), 1)}

    # Docked by hand: no holder, the key turned off open says it is on (MANUAL_TOOL)
    def _key_open_at(self, eventtime):
        '''The key's switch now, without waiting on the moves (as _key_open() does):
        for a timer. None: no such endstop.'''
        query = self.printer.lookup_object('query_endstops', None)
        mcu = self.printer.lookup_object('mcu', None)
        for endstop, name in getattr(query, 'endstops', ()):
            if name == KEY_ENDSTOP:
                when = mcu.estimated_print_time(eventtime) if mcu else 0.0
                return bool(endstop.query_endstop(when))
        return None

    def _watch_key(self):
        '''After a scan with the carriage empty: the key's switch going from triggered
        (open) to not (turned ~1 mm towards locked, not fully locked: the motor can't
        tell) within manual_dock_window docks the scanned tool.'''
        self._key_open_seen = False
        if self._manual_timer is None:
            self._manual_timer = self.reactor.register_timer(self._manual_tick, self.reactor.NOW)
        else:
            self.reactor.update_timer(self._manual_timer, self.reactor.NOW)

    def _manual_tick(self, eventtime):
        scan = self.scan
        if not scan or self._carried() or eventtime - scan['seen'] > self.manual_window:
            return self.reactor.NEVER
        if self.holder.busy() or self.leds.phase in CHANGE_PHASES or self._printing():
            self._key_open_seen = False         # the key moved by G-code isn't a hand
            return eventtime + MANUAL_POLL
        try:
            key = self._key_open_at(eventtime)
        except Exception as e:
            logging.info("[Dock] the key's switch: %s", e)
            return eventtime + MANUAL_POLL
        if key is None:
            return self.reactor.NEVER
        if not key and self._key_open_seen:
            self._manual_dock(scan['tag'])
            return self.reactor.NEVER
        self._key_open_seen = self._key_open_seen or key
        return eventtime + MANUAL_POLL

    def _manual_dock(self, tag):
        now = self.reactor.monotonic()
        self.scan = None
        entry = self._tag_entry(tag, 'hand')
        self.manual = entry
        self._save_vars({'currently_docked_tool': MANUAL_TOOL, 'tool_offset_x': tag.dx, 'tool_offset_y': tag.dy,
                         'tool_offset_z': tag.dz, 'tool_name': tag.name, 'tool_tag_uid': tag.uid,
                         'manual_tool': entry})
        tags = self._tags()
        tags[str(MANUAL_TOOL)] = entry
        self._save_vars({'tool_tags': tags})
        self.tag = {'ok': True, 'uid': tag.uid, 'dx': tag.dx, 'dy': tag.dy, 'dz': tag.dz, 'name': tag.name,
                    'reference': tag.reference, 'pen': tag.pen, 'color': tag.color, 'tries': 1, 'read_at': now}
        self._fence(True)
        self.leds.hand('taken', now, now + SCAN_WINDOW)
        self._sync_drying()
        self._request_leds()
        self.gcode.respond_info(f"[Dock] {self._describe(tag)} docked by hand. The dock is off limits "
                                f"(X up to {self.manual_x_max:g}) until it is taken off: DOCK_CLEAR, "
                                f"or hold it to the reader again")
        self._beep("_BUZZ_711")
        self.printer.send_event("limn:manual_dock", entry)

    def _manual_clear(self, why):
        name = self.manual['name'] if self.manual else ''
        self.manual = None
        self._save_vars({**CARRIAGE_VARS, 'tool_tag_uid': '', 'manual_tool': None})
        tags = self._tags()
        if tags.pop(str(MANUAL_TOOL), None) is not None:
            self._save_vars({'tool_tags': tags})
        self.tag = {'ok': False}
        self._fence(False)
        self._sync_drying()
        self._request_leds()
        self.gcode.respond_info(f"[Dock] {name} is off the carriage ({why}): the dock is free again")
        self._beep("_BUZZ_RFID_OK")
        self.printer.send_event("limn:manual_dock", None)

    def _manual_restore(self):
        '''After a restart: the tool docked by hand is still on, the dock still fenced off.'''
        svv = self._vars()
        entry = svv.get('manual_tool')
        if self._carried() == MANUAL_TOOL and isinstance(entry, dict):
            self.manual = entry
            self._fence(True)
            self.gcode.respond_info(f"[Dock] {entry.get('name')} is still docked by hand: the dock is off limits "
                                    f"until DOCK_CLEAR")
        elif entry:
            self._save_vars({'manual_tool': None})

    def _fence(self, on):
        '''Keeps the carriage out of the dock (X over manual_dock_x_max) while a tool docked by
        hand is on.'''
        self._fenced = on
        self._guard_moves()

    def _guard_moves(self):
        '''Wraps the kinematics' check_move (homing doesn't reset it, unlike its limits): the
        manual dock's fence, and a carried tool's safe height outside the bed (move_error).'''
        toolhead = self.printer.lookup_object('toolhead', None)
        kin = toolhead.get_kinematics() if hasattr(toolhead, 'get_kinematics') else None
        if kin is None or self._check_move is not None:
            return
        check = self._check_move = kin.check_move

        def check_move(move):
            if self.maint.locked:
                raise move.move_error(self.maint.refusal())
            if self._fenced and move.end_pos[0] > self.manual_x_max:
                raise move.move_error(f"A tool docked by hand is on: the dock is off limits, X up to "
                                      f"{self.manual_x_max:g} (DOCK_CLEAR once it is off)")
            # the end only: a move starts where the last one ended (checked then), or where homing
            # pretends it does (G28 Z starts from ~Z-8.5: refused it, 2026-11-15)
            low = self._pointer_low(move.end_pos)
            if low is not None:
                raise move.move_error(f"The pointer's tip at X{low[0]:.1f} Y{low[1]:.1f} is outside pointer_low_area: "
                                      f"Z{low[2]:.2f} too low, Z{self.safe_z - self.pointer[2]:g} or higher there")
            if self.posts and not self._pushing and 'y' in kin.get_status(self.reactor.monotonic()).get('homed_axes', ''):
                err = self.posts.move_error(move.start_pos, move.end_pos)     # (unhomed Y reads 0: next to one)
                if err:
                    raise move.move_error(f"[key posts] {err}")
            low = self._low_outside(move.end_pos)
            if low is not None:
                raise move.move_error(f"A tool may be on (carried, or the key locked): Z {low[2]:.2f} at X{low[0]:.1f} Y{low[1]:.1f}, outside the "
                                      f"bed only at Z{self.safe_z:g} or higher ({self.bed}'s low_areas, or carried_low_area)")
            check(move)
        kin.check_move = check_move

    def _on_force(self, grams):
        if self.boop.feed(self.reactor.monotonic(), grams):
            self._booped()
        self._watch_force(grams)

    def _live_phase(self):
        '''A live plot's phase (plot/live.py via _UI.live), '' none.'''
        ui = self.printer.lookup_object('gcode_macro _UI', None)
        return str(ui.variables.get('live', '') or '').strip('"\'') if ui else ''

    def _booped(self):
        self.boops += 1
        g, phase = self.boop.peak, self._live_phase()
        now = self.reactor.monotonic()
        # Off LIT's reader (we are in its sample callback): a tone waits for LIT's reply, which that
        # reader brings, so it timed out after 3 s with the samples (the crash watch) held up.
        self.reactor.register_callback(lambda e: self._play(1760, 50))
        self.reactor.register_callback(lambda e: self._play(2349, 70), now + 0.09)
        if self._night():
            self.reactor.register_callback(lambda e: self._set_night(False))
            if not phase:
                self.gcode.respond_info(f"[boop] {g:.0f} g: good morning (lights on)")
                return
        if phase and phase != 'pause':
            self._boop_pending = True
            self.gcode.respond_info(f"[boop] {g:.0f} g: pausing at the next piece of the stroke")
        elif phase:
            self.gcode.respond_info(f"[boop] {g:.0f} g: resuming (hands off)")
        else:
            self.gcode.respond_info(f"[boop] {g:.0f} g")

    def _watch_force(self, grams):
        '''Every LIT sample: past crash_g with a tool on, in a plot (or a guard), while moving -> Klipper
        shuts down (motion stops at once). Once; FIRMWARE_RESTART clears it.'''
        self._rail_said = False
        if not self.crash_g or self._crashed or self._dock_busy:
            return
        knife = self._knife_on()
        limit = min(self.crash_g, self.knife_crash_g) if knife else self.crash_g
        guarded = 0 < self._guard_g < limit and self.reactor.monotonic() < self._guard_until
        if guarded:
            limit = self._guard_g
        if abs(grams) < limit:
            self._over_since = None
            return
        if not guarded and not self._plotting():
            return      # only in a plot or a guard (2026-11-22); docking has its own guards
        if not (guarded or self.pointer or self._carried() or self._key_locked()):
            return
        hold = ((self.homing_guard_s if self._homing_guard else self.guard_s) if guarded
                else (self.crash_neg_s if grams < 0 else 0.0))
        if hold:
            now = self.reactor.monotonic()
            if self._over_since is None:
                self._over_since = now
            if now - self._over_since < hold:
                return
        toolhead = self.printer.lookup_object('toolhead')
        if not self._moving(toolhead):
            if not self._idle_said:
                self._idle_said = True
                self.gcode.respond_info(f"[LIT] {grams:+.0f} g while idle: a hand? No shutdown until the next move")
            return
        st = toolhead.get_status(self.reactor.monotonic()) if hasattr(toolhead, 'get_status') else {'homed_axes': 'xyz'}
        if not guarded and st.get('homed_axes') == 'xyz' and toolhead.get_position()[2] >= self.rail_travel_z:
            # in travel, over everything: logged, no shutdown (2026-11-20: too strict, a dropped-out
            # reading shut a settle run down at Z8)
            logging.info("[LIT] %+.0f g in travel (Z%.1f): no shutdown", grams, toolhead.get_position()[2])
            return
        self._crashed = True
        what = f"a knife on (knife_crash_g {limit:g}): a jam?" if knife else f"a tool on (crash_g {limit:g}): a crash?"
        if guarded:
            what = (f"homing (homing_guard_g {limit:g}): into something (a key post?)" if self._homing_guard
                    else f"the guard on (LIT_GUARD G={limit:g}): caught on something?")
        self.printer.invoke_shutdown(f"LIT: {grams:+.0f} g on the head with {what} Look, then FIRMWARE_RESTART")

    # Maintenance: the level (maintenance.py), its motion lock over what check_move doesn't see
    def cmd_MAINTENANCE(self, gcmd):
        level = gcmd.get('LEVEL', None)
        m = self.maint
        if level is None:
            since = time.strftime('%Y-%m-%d %H:%M', time.localtime(m.since)) if m.since else 'the start'
            gcmd.respond_info(f"[maintenance] {m.level} since {since}" + (f" ({m.by})" if m.by else '')
                              + (f": {m.note}" if m.note else '') + (f"\n{m.refusal()}" if m.locked else ''))
            return
        level = level.strip().lower()
        if level not in LEVELS:
            raise gcmd.error(f"[maintenance] LEVEL: one of {', '.join(LEVELS)}")
        if level in ('locked', 'offline') and not m.locked and self._plotting():
            raise gcmd.error("[maintenance] a plot runs: end it first (a lock mid-stroke leaves the pen down)")
        if level in ('locked', 'offline'):
            self.printer.lookup_object('toolhead').wait_moves()     # what's queued ends first
        try:
            m.save(level, gcmd.get('BY', 'gcode'), gcmd.get('NOTE', ''))
        except OSError as e:
            raise gcmd.error(f"[maintenance] not saved: {e}")
        logging.info("[maintenance] %s (%s)", level, m.by)
        gcmd.respond_info(f"[maintenance] {level}" + (f": {m.refusal()}" if m.locked else ''))

    def _maint_tick(self, eventtime):
        '''The file changed under us (written while Klipper was down, or by hand): its level now.'''
        try:
            if self.maint.load():
                self.gcode.respond_info(f"[maintenance] {self.maint.level} (from {MAINT_FILE})")
        except Exception:
            logging.exception("[maintenance] file")
        return eventtime + 1.0

    def _guard_steppers(self):
        '''K, FORCE_MOVE and STEPPER_BUZZ, which check_move never sees: refused while motion is locked.
        K is also turned off as soon as each of its moves ends (2026-11-28, the user: never left on).'''
        mux = getattr(self.gcode, 'mux_commands', {}).get('MANUAL_STEPPER')
        if mux and 'axis_k' in mux[1] and not getattr(mux[1]['axis_k'], 'limn_guard', False):
            mux[1]['axis_k'] = self._k_command(mux[1]['axis_k'])
        for name in ('FORCE_MOVE', 'STEPPER_BUZZ'):
            old = self.gcode.register_command(name, None)
            if old is not None:
                self.gcode.register_command(name, self._unless_locked(old))

    def _unless_locked(self, handler):
        def run(gcmd):
            if self.maint.locked:
                raise gcmd.error(self.maint.refusal())
            return handler(gcmd)
        return run

    def _k_command(self, handler):
        def run(gcmd):
            moves = gcmd.get('MOVE', None) is not None or gcmd.get('GCODE_AXIS', None) is not None
            on = moves or gcmd.get_int('ENABLE', 0) == 1
            if on and self.maint.locked:
                raise gcmd.error(self.maint.refusal())
            try:
                handler(gcmd)
            finally:
                # SYNC=0 runs beside the head's next move (a key post push): off at its own end, by its caller
                if on and gcmd.get_int('SYNC', 1) and gcmd.get('GCODE_AXIS', None) is None \
                        and not self.printer.is_shutdown():
                    handler(self.gcode.create_gcode_command(
                        'MANUAL_STEPPER', 'MANUAL_STEPPER STEPPER=axis_k ENABLE=0', {'STEPPER': 'axis_k', 'ENABLE': '0'}))
        run.limn_guard = True
        return run

    def _k_tick(self, eventtime):
        '''K enabled for k_off_s in a row -> MANUAL_STEPPER ENABLE=0, whatever left it on.'''
        se = self.printer.lookup_object('stepper_enable', None)
        if se is None or 'axis_k' not in se.get_steppers():
            return self.reactor.NEVER
        if not se.lookup_enable('axis_k').is_motor_enabled():
            self._k_on_since = None
        elif self._k_on_since is None:
            self._k_on_since = eventtime
        elif eventtime - self._k_on_since >= self.k_off_s:
            self._k_on_since = None
            self.reactor.register_callback(lambda e: self._k_off())
        return eventtime + 2.0

    def _k_off(self):
        if self.printer.is_shutdown():
            return
        self.gcode.run_script("MANUAL_STEPPER STEPPER=axis_k ENABLE=0")
        self.gcode.respond_info(f"[K] on {self.k_off_s:g} s: turned off")

    def _plotting(self):
        '''A live plot (plot/live.py sets _UI.live) or a print running: the crash watch's time.'''
        return bool(self._live_phase()) or self._printing()

    def _moving(self, toolhead):
        '''Moves queued, or the last one ended under idle_grace_s ago (K's too: they sync the toolhead).'''
        if not hasattr(toolhead, 'check_busy'):
            return True
        print_time, est_print_time, lookahead_empty = toolhead.check_busy(self.reactor.monotonic())
        moving = not lookahead_empty or est_print_time < print_time + self.idle_grace_s
        if moving:
            self._idle_said = False
        return moving

    def _watch_rail(self, seconds):
        '''Every railed LIT sample: LIT can't read the force (an open wire to the cell). Past
        rail_shutdown_s with a tool on, outside a tool change, with the head low: blind with a pen
        maybe on the paper, Klipper shuts down. In travel the next arm or touch waits for it instead.'''
        if not self.rail_shutdown_s or self._crashed or self._dock_busy or seconds < self.rail_shutdown_s:
            return
        if not (self.pointer or self._carried() or self._key_locked()):
            return
        toolhead = self.printer.lookup_object('toolhead')
        if not self._moving(toolhead):
            return      # idle: blind is no crash
        st = toolhead.get_status(self.reactor.monotonic()) if hasattr(toolhead, 'get_status') else {'homed_axes': 'xyz'}
        if st.get('homed_axes') != 'xyz':
            return      # unhomed (after a restart: Z reads 0): nothing moves but a homing; blind is no crash
        z = toolhead.get_position()[2]
        if z >= self.rail_travel_z:
            if not self._rail_said:
                self._rail_said = True
                self.gcode.respond_info(f"[LIT] railed {seconds:.0f} s in travel (Z{z:.1f}): the next arm or touch "
                                        f"waits for the cell, up to {self.rail_wait_s:g} s")
            return
        self._crashed = True
        self.printer.invoke_shutdown(f"LIT: the cell's reading railed for {seconds:.1f} s with a tool on at Z{z:.2f}: a "
                                     f"wire to the cell? Look, then FIRMWARE_RESTART")

    def _wait_lit(self, gcmd, what):
        '''LIT railed: `what` (an arm, a touch) waits for the cell to read again, at most rail_wait_s.'''
        lit = self.lit
        if not lit or not lit.flags & RAIL:
            return
        gcmd.respond_info(f"[LIT] railed: {what} waits for the cell to read again (up to {self.rail_wait_s:g} s)")
        end = self.reactor.monotonic() + self.rail_wait_s
        while lit.flags & RAIL:
            now = self.reactor.monotonic()
            if now >= end:
                raise gcmd.error(f"[LIT] still railed after {self.rail_wait_s:g} s, {what} not done: the cell's wires?")
            self.reactor.pause(now + 0.05)
        gcmd.respond_info("[LIT] reading again")

    # -- the key posts (keyposts.py) ------------------------------------------

    def _all_home(self):
        '''Every holder has its tool: True / False; None: no holders, or unreadable.'''
        if not self.holder:
            return None
        try:
            return not (self.holder.tools - self.holder.sample())
        except (OSError, RuntimeError):
            return None

    def _k_unlocks(self):
        '''_K_STATE.unlocks: None unknown, 0 locked, 1+ open.'''
        macro = self.printer.lookup_object('gcode_macro _K_STATE', None)
        try:
            n = int(macro.variables.get('unlocks', -1)) if macro else -1
        except (TypeError, ValueError):
            n = -1
        return None if n < 0 else n

    def _k_to(self, kind):
        '''K_LOCK / K_UNLOCK unless _K_STATE says it is there already (another stroke stalls K at its end).'''
        k = self._k_unlocks()
        if (k == 0) if kind == LOCK else (k is not None and k >= 1):
            return
        self.gcode.run_script_from_command("K_LOCK" if kind == LOCK else "K_UNLOCK")

    def _set_k_state(self, n):
        self.gcode.run_script_from_command(f"SET_GCODE_VARIABLE MACRO=_K_STATE VARIABLE=unlocks VALUE={n}")

    def _key_push(self, gcmd, kind):
        posts = self.posts
        if posts is None:
            raise gcmd.error("[key posts] off: key_posts: True in [limn] once they are on the machine")
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
            raise gcmd.error("[key posts] home first (G28)")
        carried = self._carried()
        if kind == UNLOCK and (carried or self.manual):
            raise gcmd.error(f"[key posts] tool {carried} is on: the unlock push only with an empty head "
                             f"(UNDOCK first)")
        # A tool docked by hand is neither carried nor manual: opening K would let it go. Only when every
        # holder has its tool is the head surely empty; else the user looks (2026-11-23)
        if kind == UNLOCK and self._all_home() is not True and not gcmd.get_int('EMPTY', 0):
            raise gcmd.error("[key posts] a holder reads empty (or unread): a tool may be on the head and opening K "
                             "lets it go. Look; K_PUSH_UNLOCK EMPTY=1 when the head is empty")
        # how far K goes: from the sensed place, else the whole stroke from the other end, never from unknown
        # (a full stroke from the wrong end stalls K at it: the motor of 2026-11-22)
        f, k = self._k_fraction, self._k_unlocks()
        if f is None:
            if k is None:
                raise gcmd.error("[key posts] K's place is unknown: KEY_POSTS_SENSE first")
            if (k == 0) if kind == LOCK else (k >= 1):
                raise gcmd.error(f"[key posts] K is {'locked' if k == 0 else 'open'} already: another stroke "
                                 f"stalls it at its end")
            f = 0.0 if kind == LOCK else 1.0
        units = posts.k_units(kind, f)
        if units < 0.5:
            gcmd.respond_info(f"[key posts] the rack is {f:.0%} locked: nothing to push")
            return
        toolhead.wait_moves()
        try:
            steps = posts.plan(kind, toolhead.get_position()[:3], f)
        except ValueError as e:
            raise gcmd.error(f"[key posts] {e}")
        a, b = (posts.k_move - units, posts.k_move) if kind == LOCK else (units, 0.0)
        if gcmd.get_int('DRY', 0):
            gcmd.respond_info(f"[key posts] {kind} push from {f:.0%} locked, K {a:g} -> {b:g}:\n" + "\n".join(
                f"  K {kind}" if s[0] == 'k' else f"  Y{s[2]:.2f} Z{s[3]:.2f} at {s[4]:.1f} mm/s" for s in steps))
            return
        self._set_k_state(-1)       # unknown until it ends
        self._k_fraction = None
        guard = self.posts_guard_g if self.lit else 0.0
        if guard:
            self._guard_g, self._guard_until = guard, self.reactor.monotonic() + 60.0
        self._pushing = True
        try:
            for step in steps:
                if step[0] == 'k':
                    # SYNC=0: the head's next move runs alongside, from the same print time
                    self.gcode.run_script_from_command(
                        f"MANUAL_STEPPER STEPPER=axis_k ENABLE=1 SET_POSITION={a:g} MOVE={b:g} "
                        f"SPEED={posts.k_speed:g} SYNC=0")
                else:
                    self._post_move(toolhead, step)
            toolhead.wait_moves()
        finally:
            self._pushing = False
            if guard:
                self._guard_g = 0.0
            self.gcode.run_script_from_command("MANUAL_STEPPER STEPPER=axis_k ENABLE=0")
            gm = self.printer.lookup_object('gcode_move', None)
            if gm is not None:
                gm.reset_last_position()
        self._set_k_state(0 if kind == LOCK else 1)
        self._k_fraction = 1.0 if kind == LOCK else 0.0
        gcmd.respond_info(f"[key posts] {'locked' if kind == LOCK else 'open'} (the {kind} post, K {units:.1f} units)")
        self._beep("_BUZZ_K_LOCK" if kind == LOCK else "_BUZZ_K_UNLOCK")

    def cmd_K_PUSH_LOCK(self, gcmd):
        self._key_push(gcmd, LOCK)

    def cmd_K_PUSH_UNLOCK(self, gcmd):
        self._key_push(gcmd, UNLOCK)

    def cmd__HOMING_GUARD(self, gcmd):
        '''G28 under LIT's watch (2026-11-23, user: homing must be absolutely safe; positions after a reboot
        are a guess, so the cell judges): past homing_guard_g either way, for guard_s, while moving -> shutdown.
        No cell reading -> no homing, unless G28 UNGUARDED=1.'''
        on = gcmd.get_int('ON', 1)
        if on and not gcmd.get_int('UNGUARDED', 0):
            st = self.lit.status(self.reactor.monotonic()) if self.lit else None
            if not st or not st['connected'] or st['age'] is None or st['age'] > 1.0 or st['railed']:
                raise gcmd.error("[LIT] not reading the cell: G28 not started (the head would home blind). "
                                 "LIT_STATUS / LIT_RESET; G28 UNGUARDED=1 to home anyway, watching")
            # From zero here, still: a push leaves the printed cell a step off (+40 g after K_PUSH_UNLOCK,
            # 2026-11-23), past LIT's idle tracking. Already pressed on something: the first move changes it
            g = st['grams'] or 0.0
            self.gcode.run_script_from_command('M400')
            try:
                self.lit.tare()
            except ROUTINE_ERRORS as e:
                raise gcmd.error(f"[LIT] no tare before homing ({e}): G28 not started. G28 UNGUARDED=1 to home anyway")
            if abs(g) > 15.0:
                gcmd.respond_info(f"[LIT] {g:+.0f} g before homing, tared here (a pen or a post pressing? the "
                                  f"first move tells)")
            if not self.homing_guard_g:
                gcmd.respond_info("[LIT] homing_guard_g 0: homing unguarded")
        if not self.homing_guard_g or not self.lit:
            return
        if on:
            self._homing_guard = True
            self._guard_g = min(self.homing_guard_g, self.crash_g - 1.0)
            self._guard_until = self.reactor.monotonic() + 300.0
        elif self._homing_guard:
            self._homing_guard = False
            self._guard_g = 0.0

    def _pen_lock(self, pen):
        '''How far locked the pen's tool must be (pens.toml `lock`, 0..1); 1: fully.'''
        self._pen_dry()
        return float(self._pens[5].get(pen or '', 1.0))

    def cmd_KEY_LOCK_CHECK(self, gcmd):
        '''After a pick (2026-11-23, the T0 knife holder that won't close): the right post reads how far the
        rack is locked (up to 86%: past that "86% or more"), pushes the rest when it's under the tool's `lock`.'''
        if self.posts is None:
            raise gcmd.error("[key posts] off: key_posts: True in [limn]")
        carried = self._carried()
        tag = self._tags().get(str(carried), {}) if carried else {}
        need = gcmd.get_float('MIN', None, minval=0., maxval=1.)
        need = self._pen_lock(tag.get('pen')) if need is None else need
        f = self._key_sense(gcmd, LOCK)
        reach = self.posts.fraction(LOCK, self.posts.lock_end)
        if f is not None and f < need:
            gcmd.respond_info(f"[key posts] {f:.0%} locked, the tool needs {need:.0%}: pushing the rest")
            self._key_push(gcmd, LOCK)
            f = self._key_sense(gcmd, LOCK)
        if f is None:
            note = "" if need <= reach else f" (it needs {need:.0%}: past what this post can tell; K's own lock is it)"
            gcmd.respond_info(f"[key posts] locked {reach:.0%} or more{note}")
            return
        if f < need:
            raise gcmd.error(f"[key posts] only {f:.0%} locked after the push, the tool needs {need:.0%}: the tool may "
                             f"be loose. Back to its holder, or by hand")
        gcmd.respond_info(f"[key posts] {f:.0%} locked: enough (the tool needs {need:.0%})")

    @staticmethod
    def _post_move(toolhead, step):
        '''A planned key post move: coordinates it doesn't change go as None (X homes at -0.01, under
        position_min: float noise read as an X move out of range failed G28's sense, 2026-11-23).'''
        cur = toolhead.get_position()
        toolhead.manual_move([None if abs(v - c) < 1e-6 else v for v, c in zip(step[1:4], cur)], step[4])

    def cmd__KEY_POSTS_HOMED(self, gcmd):
        if self.posts is None:
            return
        k, carried, home = self._k_unlocks(), self._carried(), self._all_home()
        act = homing_action(k, carried, home)
        if act is None:
            gcmd.respond_info(f"[key posts] K {'locked' if k == 0 else 'open'}: nothing to do")
            return
        what, kind = act
        if what == 'sense':
            f = self._key_sense(gcmd, kind)
            if f is None or (kind == UNLOCK and f <= 0.05) or (kind == LOCK and f >= 0.95):
                return
        self._key_push(gcmd, kind)

    def _key_sense(self, gcmd, kind):
        '''Feel where the rack meets the `kind` post (K still): -> its fraction locked, None: no touch (the
        right post: locked as far as it reaches). Sets _K_STATE when that's clear.'''
        posts = self.posts or self._posts_cfg
        toolhead = self.printer.lookup_object('toolhead')
        toolhead.wait_moves()
        try:
            before, end, after = posts.sense_plan(kind, toolhead.get_position()[:3])
        except ValueError as e:
            raise gcmd.error(f"[key posts] {e}")
        self._pushing = True
        try:
            for s in before:
                self._post_move(toolhead, s)
            touched, at, g = self._feel(gcmd, [None, end, None], 5.0, 20.0)
        finally:
            for s in after:
                self._post_move(toolhead, s)
            toolhead.wait_moves()
            self._pushing = False
        f = min(1.0, max(0.0, posts.fraction(kind, at[1]))) if touched else None
        self._k_fraction = f if touched else (1.0 if kind == LOCK else 0.0)
        state = sensed_state(kind, f)
        self._set_k_state(state)
        where = (f"the rack met it at Y{at[1]:.2f} ({g:+.0f} g): {f:.0%} locked" if touched else
                 f"no touch to Y{end:g}: "
                 + (f"locked ({posts.fraction(LOCK, end):.0%} or more)" if kind == LOCK else 'open'))
        gcmd.respond_info(f"[key posts] the {'right' if kind == LOCK else 'left'} post: {where}; K "
                          f"{({1: 'open', 0: 'locked', -1: 'between'})[state]}")
        return f

    def cmd_KEY_POSTS_SENSE(self, gcmd):
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
            raise gcmd.error("[key posts] home first (G28)")
        side = gcmd.get('SIDE', 'auto').lower()
        empty = not (self._carried() or self.manual) and (self._all_home() is True or gcmd.get_int('EMPTY', 0))
        if side == 'auto':
            side = 'left' if empty else 'right'
        if side == 'left' and not empty:
            raise gcmd.error("[key posts] the left post opens the key: only with the head empty (EMPTY=1 once "
                             "you looked); SIDE=right is safe with a tool on")
        if side not in ('left', 'right'):
            raise gcmd.error("[key posts] SIDE=auto|left|right")
        self._key_sense(gcmd, UNLOCK if side == 'left' else LOCK)

    def cmd__KEY_POSTS_CLEAR(self, gcmd):
        '''G28's, before Z homes up: the head homed and next to a post -> along Y out of its zone at this Z
        (at or under free_z there: the move guard keeps it so). Z homing up there met the post or was refused
        (G28 from T4's dock, 2026-11-23). Unknown position: nothing to do here, LIT's homing guard watches.'''
        posts = self.posts
        toolhead = self.printer.lookup_object('toolhead')
        if posts is None or toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
            return
        x, y, z = toolhead.get_position()[:3]
        kind = posts.zone(y)
        if kind is None:
            return
        h = self._dock_slot(x, y)
        if h is not None:
            # In a holder's slot: out along it first, Y only there (2026-11-23: Y from X169.75 in T4's
            # slot dragged its tool out sideways, then Z homing jammed it: -648 g)
            gcmd.respond_info(f"[key posts] in holder {h.tool}'s slot: out along it to X{h.x:g} first")
            toolhead.manual_move([h.x, round(h.y_at(h.x), 4), None], 5.0)
            toolhead.wait_moves()
        edge = posts.left_y + 1.0 if kind == UNLOCK else posts.right_y - 1.0
        gcmd.respond_info(f"[key posts] next to the {'left' if kind == UNLOCK else 'right'} post: to Y{edge:g} before "
                          f"Z homes")
        toolhead.manual_move([None, edge, None], 20.0)
        toolhead.wait_moves()

    def _dock_slot(self, x, y, reach=10.0):
        '''The holder whose slot (X past its approach point, Y within `reach` of its line) has the head, or None.'''
        macro = self.printer.lookup_object('gcode_macro _DOCK_HOME', None)
        tools = sorted(int(k[5:-2]) for k in (macro.variables if macro else {})
                       if k.startswith('tool_') and k.endswith('_x') and k[5:-2].isdigit())
        for tool in tools:
            h, _ = self._holder_geometry(tool)
            if x > h.x + 0.5 and abs(y - h.y_at(x)) < reach:
                return h
        return None

    def cmd__KEY_POSTS_LOW(self, gcmd):
        # The posts are on the machine with key_posts off too (2026-11-23: Y no longer homes at Z8). After
        # X homed: lowering before that, at any X, could press an empty head onto a docked tool
        posts = self.posts or self._posts_cfg
        toolhead = self.printer.lookup_object('toolhead')
        z = min(posts.free_left, posts.free_right) - 1.0
        if toolhead.get_position()[2] > z:
            toolhead.manual_move([None, None, z], 5.0)
            toolhead.wait_moves()

    def _feel(self, gcmd, target, speed, grams):
        '''A move LIT's touch line stops, all axes (PROBE_XY's way), over `grams` either way from a tare at
        its start: (touched, end [x, y, z], grams). The probe's threshold back after.'''
        es = self._probe_endstop()
        if es is None:
            raise gcmd.error("[key posts] no probe pin")
        lit = self._lit(gcmd)
        toolhead = self.printer.lookup_object('toolhead')
        self.gcode.run_script_from_command('M400')
        self._wait_lit(gcmd, 'the check')
        start = toolhead.get_position()
        full = list(start)
        full[:3] = [s if v is None else v for s, v in zip(start, target)]     # None: stays (X homes at -0.01)
        target = full[:3]
        kin = toolhead.get_kinematics()
        have = es.get_steppers()
        added = [s for s in kin.get_steppers()
                 if (s.is_active_axis('x') or s.is_active_axis('y')) and s not in have]
        try:
            self.gcode.run_script_from_command('LIT_ARM')
            lit.threshold(grams, grams * 0.7, grams)
            for s in added:
                es.add_stepper(s)
            epos = self.printer.lookup_object('homing').manual_home(
                toolhead, [(es, 'probe')], full, speed, True, True, False)
        finally:
            self._drop_steppers(es, added)
            g = lit.grams
            try:
                lit.threshold(*self.lit_threshold)
            except (ValueError,) + ROUTINE_ERRORS as e:
                gcmd.respond_info(f"[key posts] the probe's threshold not set back: {e} (LIT_THRESHOLD)")
        gm = self.printer.lookup_object('gcode_move', None)
        if gm is not None:
            gm.reset_last_position()
        whole = sum((b - a) ** 2 for a, b in zip(start[:3], target)) ** 0.5
        done = sum((b - a) ** 2 for a, b in zip(start[:3], epos[:3])) ** 0.5
        return whole - done > 0.005, list(epos[:3]), g

    def cmd_KEY_POSTS_CHECK(self, gcmd):
        '''Setting the posts up (2026-11-22): the steps the user runs once they are on, guarded.'''
        step = gcmd.get('STEP').lower()
        if step not in ('stroke', 'stroke_open', 'left', 'right', 'find_left', 'find_right', 'base', 'survey'):
            raise gcmd.error("KEY_POSTS_CHECK STEP=stroke|stroke_open|left|right|find_left|find_right|base|survey")
        posts = self._posts_cfg
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
            raise gcmd.error("[key posts] home first (K_UNLOCK, then G28)")
        carried = self._carried()
        if carried or self.manual:
            raise gcmd.error(f"[key posts] tool {carried} is on (K locks and opens here): UNDOCK first")
        if self._all_home() is not True and not gcmd.get_int('EMPTY', 0):
            raise gcmd.error("[key posts] a holder reads empty (or unread): that tool may be on the head. Look; "
                             "EMPTY=1 when the head is empty")
        x = toolhead.get_position()[0]
        if x > posts.x_max:
            raise gcmd.error(f"[key posts] X{x:.1f}: out of the dock first (X{posts.x_max:g} or less)")
        grams = gcmd.get_float('G', 20.0, minval=5., maxval=100.)
        low = gcmd.get_float('LOW', CHECK_LOW, minval=4.0, maxval=8.0)     # the way in
        top = gcmd.get_float('TOP', 9.3, minval=low + 0.5, maxval=9.5)
        run = self.gcode.run_script_from_command
        self._pushing = True        # its own moves: the zones' guard steps aside
        try:
            toolhead.wait_moves()
            if toolhead.get_position()[2] > low:
                toolhead.manual_move([None, None, low], 5.0)
            if step == 'stroke':
                toolhead.manual_move([None, 88.0, None], 50.0)
                toolhead.wait_moves()
                self._k_to(LOCK)
                gcmd.respond_info("[key posts] K locked at Y88: measure how far the rack sticks out on the Y0 "
                                  "(left) side, then KEY_POSTS_CHECK STEP=stroke_open")
                return
            if step == 'stroke_open':
                if posts.zone(toolhead.get_position()[1]):
                    toolhead.manual_move([None, 88.0, None], 50.0)
                    toolhead.wait_moves()
                self._k_to(UNLOCK)
                gcmd.respond_info("[key posts] K open: measure the left stick-out again. The difference is the "
                                  "stroke (the model: 7.5)")
                return
            if step == 'base':
                self._posts_base(gcmd, posts, low, grams)
                return
            if step == 'survey':
                self._posts_survey(gcmd, posts, low, grams)
                return
            if step.startswith('find_'):
                self._posts_find(gcmd, posts, LOCK if step == 'find_right' else UNLOCK, low, grams)
                return
            kind = UNLOCK if step == 'left' else LOCK
            out_y, in_y = CHECK_Y[kind]
            toolhead.manual_move([None, out_y, None], 50.0)
            toolhead.wait_moves()
            self._k_to(LOCK if kind == UNLOCK else UNLOCK)     # the rack out on that side
            try:
                touched, at, g = self._feel(gcmd, [None, in_y, low], 5.0, grams)
                if touched:
                    raise gcmd.error(f"[key posts] {g:+.0f} g going in at Y{at[1]:.1f} Z{low:g}: the rack meets the "
                                     f"screw that low (the post sits low, or the screw is too far out); out at "
                                     f"Y{out_y:g}. LOW= lower finds where it passes")
                touched, at, g = self._feel(gcmd, [None, None, top], 0.5, grams)
                z = round(at[2], 3) if touched else None
            finally:
                # out the way it came in: down to the entry height (it passed there), back along Y
                toolhead.wait_moves()
                if toolhead.get_position()[2] > low:
                    toolhead.manual_move([None, None, low], 2.0)
                toolhead.manual_move([None, out_y, None], 10.0)
                toolhead.wait_moves()
                if kind == UNLOCK:
                    self._k_to(UNLOCK)
            self.posts_check[step] = z
            dock = (self._vars().get('dock_holders') or {}).get('45', {}).get('z')
            zmax = toolhead.get_status(self.reactor.monotonic())['axis_maximum'][2]
            _, _, lines = touch_report(kind, z, top, zmax, dock)
            gcmd.respond_info("[key posts] " + "\n".join(lines) + ("" if z is None else f" ({g:+.0f} g)"))
        finally:
            self._pushing = False
            gm = self.printer.lookup_object('gcode_move', None)
            if gm is not None:
                gm.reset_last_position()

    def _posts_base(self, gcmd, posts, low, grams):
        '''T4's margin: at its dock Z the rack passes under the right arm; the head's base meets the right
        screw's head near the Y end (v3 sweep: Y176.78, T4 at 176.5). Feel toward Y177 there.'''
        toolhead = self.printer.lookup_object('toolhead')
        h45 = (self._vars().get('dock_holders') or {}).get('45', {})
        z, t4 = float(h45.get('z', 7.4)), float(h45.get('y', 176.5))
        y_max = toolhead.get_status(self.reactor.monotonic())['axis_maximum'][1]
        toolhead.manual_move([None, 165.0, None], 50.0)
        toolhead.manual_move([None, None, z], 5.0)
        try:
            touched, at, g = self._feel(gcmd, [None, y_max, None], 3.0, grams)
        finally:
            toolhead.manual_move([None, 165.0, None], 10.0)
            toolhead.manual_move([None, None, low], 5.0)
            toolhead.wait_moves()
        if not touched:
            gcmd.respond_info(f"[key posts] base: clear to Y{y_max:g} at Z{z:g} (T4 docks at Y{t4:g})")
            return
        y = round(at[1], 2)
        self.posts_check['base'] = y
        gcmd.respond_info(f"[key posts] base: meets the right screw at Y{y:.2f} ({g:+.0f} g, Z{z:g}); T4 docks at "
                          f"Y{t4:g}: {y - t4:+.2f} mm"
                          + ("" if y - t4 >= 0.2 else " -- too close: screw the right pusher in that much more "
                             "(the lock push ends earlier with it)"))

    def _posts_load_survey(self):
        saved = self._vars().get('key_posts_survey') or {}
        if not saved:
            return
        try:
            self._posts_cfg.apply(saved)
        except (ValueError, TypeError) as e:
            self._posts_cfg.apply(self._posts_config)
            self.gcode.respond_info(f"[key posts] the saved survey is not used: {e} (printer.cfg's numbers)")

    def cmd_KEY_POSTS_SURVEY(self, gcmd):
        """Both posts felt (2026-11-23): their numbers, saved over printer.cfg's with SAVE=1."""
        posts = self._posts_cfg
        if gcmd.get_int('CLEAR', 0):
            self._save_vars({'key_posts_survey': {}})
            posts.apply(self._posts_config)
            gcmd.respond_info("[key posts] the saved survey dropped: printer.cfg's numbers")
            return
        toolhead = self.printer.lookup_object('toolhead')
        st = toolhead.get_status(self.reactor.monotonic())
        if st.get('homed_axes') != 'xyz':
            raise gcmd.error("[key posts] home first (G28)")
        carried = self._carried()
        if carried or self.manual:
            raise gcmd.error(f"[key posts] tool {carried} is on (K locks and opens here): UNDOCK first")
        if self._all_home() is not True and not gcmd.get_int('EMPTY', 0):
            raise gcmd.error("[key posts] a holder reads empty (or unread): that tool may be on the head. Look; "
                             "EMPTY=1 when the head is empty")
        if self._k_unlocks() is None:
            raise gcmd.error("[key posts] K's place unknown: set _K_STATE (or KEY_POSTS_SENSE) first")
        if toolhead.get_position()[0] > posts.x_max:
            raise gcmd.error(f"[key posts] out of the dock first (X{posts.x_max:g} or less)")
        grams = gcmd.get_float('G', 20.0, minval=5., maxval=100.)
        g_free = gcmd.get_float('GF', 10.0, minval=5., maxval=grams)    # the free height's feel: a graze
        low = gcmd.get_float('LOW', 6.0, minval=4.0, maxval=8.0)
        y_max, z_max = st['axis_maximum'][1], st['axis_maximum'][2]
        top = round(z_max - 0.2, 2)
        h45 = (self._vars().get('dock_holders') or {}).get('45')
        t4 = (float(h45['y']), float(h45['z'])) if h45 else None
        l_out, r_out = 25.0, y_max - 25.0
        say = lambda msg: gcmd.respond_info(f"[key posts] survey: {msg}")

        def feel(out_y, z, end_y, g=grams):
            """Along Y at Z from out of the zone toward end_y: where the head met something, None: clear."""
            toolhead.manual_move([None, out_y, None], 50.0)
            toolhead.manual_move([None, None, z], 5.0)
            touched, at, g = self._feel(gcmd, [None, end_y, None], 3.0, g)
            toolhead.manual_move([None, out_y, None], 10.0)
            return round(at[1], 2) if touched else None

        def clear_z(out_y, end_y, side):
            """The highest Z the rack passes at (0.1), at g_free. Rising only: the rack's top grazes the arm
            softly near there (-20 g at 20 g's edge: a bisection read 7.69 where it met from 7.3, 2026-11-23)."""
            last, z, step = None, low, 0.4
            while True:
                if feel(out_y, z, end_y, g_free) is None:
                    last = z
                elif last is None:
                    raise gcmd.error(f"[key posts] {side}: met at Z{low:g} already: the post sits low (LOW= lower)")
                elif step > 0.1:
                    toolhead.manual_move([None, None, low], 5.0)      # back under, rising again in 0.1s
                    z, step = last, 0.1
                else:
                    return round(last, 2)
                if z >= top:
                    raise gcmd.error(f"[key posts] {side}: clear at Z{top:g}: the post sits high, or its screw is in")
                z = round(min(z + step, top), 2)

        def face(out_y, end_y, side):
            """Where the end face meets the screw at top, and the lowest Z it still meets it flat (0.2)."""
            y = feel(out_y, top, end_y)
            if y is None:
                raise gcmd.error(f"[key posts] {side}: nothing at Z{top:g}")
            flat, z = top, round(top - 0.2, 2)
            while z > low:
                at = feel(out_y, z, end_y)
                if at is None or abs(at - y) > 0.15:
                    break
                flat, z = z, round(z - 0.2, 2)
            return y, flat

        def to(out_y):
            toolhead.manual_move([None, None, low], 5.0)
            toolhead.manual_move([None, out_y, None], 50.0)
            toolhead.wait_moves()

        m = {'push_z': top}
        self._pushing = True
        try:
            to(l_out)
            self._k_to(LOCK)
            m['clear_left'] = clear_z(l_out, 0.0, 'left')
            m['unlock_touch'], m['flat_left'] = face(l_out, 0.0, 'left')
            say(f"left (K locked): clear to Z{m['clear_left']:g}, the face at Y{m['unlock_touch']:g} "
                f"flat from Z{m['flat_left']:g}")
            to(r_out)
            m['lock_locked'] = feel(r_out, top, y_max)
            to(r_out)
            self._k_to(UNLOCK)
            m['clear_right'] = clear_z(r_out, min(y_max, t4[0] + 0.3) if t4 else y_max, 'right')
            m['lock_touch'], m['flat_right'] = face(r_out, y_max, 'right')
            bz = min(t4[1], m['clear_right']) if t4 else m['clear_right']
            m['base'] = feel(r_out, bz, y_max)
            say(f"right (K open): clear to Z{m['clear_right']:g}, the face at Y{m['lock_touch']:g} flat from "
                f"Z{m['flat_right']:g}; K locked at Z{top:g}: "
                + (f"met at Y{m['lock_locked']:g}" if m['lock_locked'] is not None else f"clear to Y{y_max:g}")
                + f"; at Z{bz:g}: " + (f"the base at Y{m['base']:g}" if m['base'] is not None else "clear"))
            to(l_out)
            m['unlock_end'] = feel(l_out, top, 0.0)
            say("left (K open): " + (f"met at Y{m['unlock_end']:g}" if m['unlock_end'] is not None else "clear to Y0"))
        finally:
            self._pushing = False
            toolhead.wait_moves()
            if toolhead.get_position()[2] > low:
                toolhead.manual_move([None, None, low], 2.0)
            toolhead.wait_moves()
            gm = self.printer.lookup_object('gcode_move', None)
            if gm is not None:
                gm.reset_last_position()
        v, lines = survey_params(m, posts, y_max, t4)
        self.posts_check['survey'] = m
        now = ', '.join(f"{k} {v[k]:g} (now {getattr(posts, k):g})" for k in SURVEY_KEYS)
        gcmd.respond_info("[key posts] survey: " + now + ("\n" + "\n".join(lines) if lines else ""))
        if not gcmd.get_int('SAVE', 0):
            gcmd.respond_info("[key posts] survey: SAVE=1 to use them (KEY_POSTS_SURVEY SAVE=1 runs it again)")
            return
        if any(l.lstrip().startswith('!!') for l in lines) and not gcmd.get_int('FORCE', 0):
            raise gcmd.error("[key posts] survey: not saved, see the !! lines (FORCE=1 saves anyway)")
        posts.apply(v)
        self._save_vars({'key_posts_survey': dict(v)})
        gcmd.respond_info("[key posts] survey: saved, in use now and after restarts (CLEAR=1 drops them)")

    def _posts_survey(self, gcmd, posts, low, grams):
        '''A post's shape as the head meets it (2026-11-23, for the next posts): K set once (K=lock|open; left
        default lock, right open), then per Z from Z0 to Z1 by DZ a feel along Y from out of the zone to the
        end, and per Y in YS= a feel up from LOW to Z1. One line each: where it met, or clear.'''
        toolhead = self.printer.lookup_object('toolhead')
        side = gcmd.get('SIDE').lower()
        if side not in ('left', 'right'):
            raise gcmd.error("[key posts] survey: SIDE=left|right")
        k = gcmd.get('K', 'lock' if side == 'left' else 'open').lower()
        if k not in ('lock', 'open'):
            raise gcmd.error("[key posts] survey: K=lock|open")
        z0 = gcmd.get_float('Z0', low, minval=4.0, maxval=9.8)
        z1 = gcmd.get_float('Z1', 9.6, minval=z0, maxval=9.8)
        dz = gcmd.get_float('DZ', 0.2, minval=0.05)
        ys = [float(v) for v in gcmd.get('YS', '').split(',') if v.strip()]
        y_max = toolhead.get_status(self.reactor.monotonic())['axis_maximum'][1]
        out_y, end_y = (posts.left_y + 12.0, 0.0) if side == 'left' else (posts.right_y - 18.0, y_max)
        if any((y > out_y) if side == 'left' else (y < out_y) for y in ys):
            raise gcmd.error(f"[key posts] survey: YS= between Y{out_y:g} and the end")
        toolhead.manual_move([None, out_y, None], 50.0)
        toolhead.manual_move([None, None, low], 5.0)
        toolhead.wait_moves()
        self._k_to(LOCK if k == 'lock' else UNLOCK)
        rows, x = [], toolhead.get_position()[0]
        try:
            n = int(round((z1 - z0) / dz))
            for i in range(n + 1):
                z = round(z0 + i * dz, 3)
                toolhead.manual_move([None, None, z], 5.0)
                touched, at, g = self._feel(gcmd, [None, end_y, None], 3.0, grams)
                toolhead.manual_move([None, out_y, None], 10.0)
                rows.append(f"Z{z:.2f} along Y: " + (f"met at Y{at[1]:.2f} ({g:+.0f} g)" if touched
                                                     else f"clear to Y{end_y:g}"))
                gcmd.respond_info(f"[key posts] survey {side} K {k}: {rows[-1]}")
            for y in ys:
                toolhead.manual_move([None, None, low], 5.0)
                touched, at, g = self._feel(gcmd, [None, y, None], 3.0, grams)
                if touched:
                    rows.append(f"Y{y:g} going in at Z{low:g}: met at Y{at[1]:.2f} ({g:+.0f} g)")
                else:
                    touched, at, g = self._feel(gcmd, [None, None, z1], 0.5, grams)
                    rows.append(f"Y{y:g} going up: " + (f"met at Z{at[2]:.2f} ({g:+.0f} g)" if touched
                                                        else f"clear to Z{z1:g}"))
                    toolhead.manual_move([None, None, low], 2.0)
                toolhead.manual_move([None, out_y, None], 10.0)
                gcmd.respond_info(f"[key posts] survey {side} K {k}: {rows[-1]}")
        finally:
            toolhead.wait_moves()
            if toolhead.get_position()[2] > low:
                toolhead.manual_move([None, None, low], 2.0)
            toolhead.manual_move([None, out_y, None], 10.0)
            toolhead.wait_moves()
        self.posts_check[f'survey_{side}_{k}_x{x:.0f}'] = rows
        gcmd.respond_info(f"[key posts] survey {side} K {k} X{x:.1f} done: {len(rows)} feels")

    def _posts_find(self, gcmd, posts, kind, low, grams):
        '''A post as an endstop: at Z= (the rack's end face on the screw) the head feels along Y to where the
        rack meets it: the rack out on that side (left: locked, right: open), K still. -> how far the screw
        is off: the locked rack should meet the left one at unlock_touch, the open one the right at lock_touch.'''
        toolhead = self.printer.lookup_object('toolhead')
        z = gcmd.get_float('Z', 9.0, minval=low, maxval=9.5)
        out_y, end_y, want = ((posts.left_y + 12.0, posts.unlock_end, posts.unlock_touch) if kind == UNLOCK else
                              (posts.right_y - 18.0, posts.lock_end, posts.lock_touch))
        toolhead.manual_move([None, out_y, None], 50.0)
        toolhead.manual_move([None, None, z], 5.0)
        toolhead.wait_moves()
        self._k_to(LOCK if kind == UNLOCK else UNLOCK)
        try:
            touched, at, g = self._feel(gcmd, [None, end_y, None], 3.0, grams)
        finally:
            toolhead.manual_move([None, out_y, None], 10.0)
            toolhead.manual_move([None, None, low], 5.0)
            toolhead.wait_moves()
            if kind == UNLOCK:
                self._k_to(UNLOCK)
        side, what = ('left', 'the locked') if kind == UNLOCK else ('right', 'the open')
        if not touched:
            raise gcmd.error(f"[key posts] {side}: nothing up to Y{end_y:g} at Z{z:g}: the screw is in too far, or "
                             f"the rack passes under it (Z= higher)")
        y = round(at[1], 2)
        off = (y - want) if kind == UNLOCK else (want - y)      # + : the screw sticks out that much too far
        self.posts_check[f'find_{side}'] = y
        turn = 'screw it in' if off > 0 else 'unscrew it'
        gcmd.respond_info(f"[key posts] {side}: {what} rack meets the screw at Y{y:.2f} ({g:+.0f} g, Z{z:g}); "
                          f"wanted Y{want:g}: {turn} {abs(off):.1f} mm (~{abs(off) / 0.8:.1f} turns of a BT2)")

    def cmd__KEY_POSTS_K_CHECK(self, gcmd):
        if not self._pushing:
            self._k_fraction = None     # a K macro moves it: the sensed place is gone
        if self.posts is None or self._pushing:
            return
        toolhead = self.printer.lookup_object('toolhead')
        if toolhead.get_status(self.reactor.monotonic()).get('homed_axes') != 'xyz':
            return      # nothing known; the switch end is open (K_UNLOCK) or a lock: both pull the rack in
        err = self.posts.k_error(toolhead.get_position()[:3])
        if err:
            raise gcmd.error(f"[key posts] {err}")

    def _key_locked(self):
        '''K_LOCK ran last (_K_STATE.unlocks 0): a tool may be on whatever the variables say
        (TOOL_PICK, the bare motion of DOCK, doesn't set currently_docked_tool).'''
        k = self.printer.lookup_object('gcode_macro _K_STATE', None)
        return getattr(k, 'variables', {}).get('unlocks') == 0

    def _pointer_low(self, p):
        '''The pointer's tip (x, y, head z) when the head is too low for it outside pointer_low_area.'''
        if self.pointer is None or self.pointer_area is None:
            return None
        x, y = p[0] + self.pointer[0], p[1] + self.pointer[1]
        x0, y0, x1, y1 = self.pointer_area
        if p[2] + self.pointer[2] < self.safe_z and not (x0 <= x <= x1 and y0 <= y <= y1):
            return (x, y, p[2])
        return None

    def _low_outside(self, *points):
        '''The first point below safe_z outside the low areas while a tool may be on, else None: the
        bed's `low_areas` (beds.py), carried_low_area for a bed without.'''
        areas = (BEDS.get(self.bed) or {}).get('low_areas') or ([self.low_area] if self.low_area else [])
        if not areas or not (self._carried() or self._key_locked()):
            return None
        for p in points:
            if p[2] < self.safe_z and not any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for x0, y0, x1, y1 in areas):
                return p
        return None

    def cmd_DOCK_MANUAL(self, gcmd):
        self._require_holder(gcmd)
        if self._carried():
            what = self.manual['name'] if self.manual else f"tool {self._carried()}"
            raise gcmd.error(f"[Dock] {what} is on the carriage: UNDOCK (or DOCK_CLEAR) first")
        self._wake(self.reactor.monotonic())
        gcmd.respond_info(f"[Dock] Hold the tool's tag to the reader, wait for the beep, then push it onto "
                          f"the carriage within {self.manual_window:.0f} s")

    def cmd_DOCK_CLEAR(self, gcmd):
        if not self.manual and self._carried() != MANUAL_TOOL:
            gcmd.respond_info("[Dock] No tool docked by hand")
            return
        self._manual_clear("DOCK_CLEAR")

    # Pens drying out (drying.py): a known pen in the machine is out of its cap
    def _pens_in(self):
        '''The known pens in the machine now: a tag that isn't stale, in its holder or on the carriage.'''
        occupied = self.holder.occupied or frozenset()
        carried = self._carried()
        self._pen_dry()
        never = self._pens[2]                   # no ink: a camera, a laser, a knife
        return {int(h) for h, t in self._tags().items()
                if not t.get('stale') and t.get('pen') not in never and (int(h) in occupied or int(h) == carried)}

    def _pens_wanted(self):
        '''The machine is using the pens: a print, G-code running (a calibration, a
        homing, a move) or one of our tool changes. A paused print isn't.'''
        if self._printing() or self.gcode.get_mutex().test():
            return True
        if self.holder.busy() or (self.leds and self.leds.phase in CHANGE_PHASES):
            return True
        idle = self.printer.lookup_object('idle_timeout', None)
        return idle is not None and idle.get_status(self.reactor.monotonic())['state'] == 'Printing'

    def _sync_drying(self, busy=None):
        '''busy: the pens are wanted (_pens_wanted), None: as the last tick saw it (a
        G-code like TOOL_DRY is itself running).'''
        if not self.holder or self.holder.occupied is None:
            return
        if self.drying is None:
            self.drying = Drying(self.dry_idle, self._vars().get('pen_since'))
            self.drying.off = bool(self._vars().get('dry_off'))
        if self.drying.update(self._pens_in(), self.clock(), busy):
            self._save_vars({'pen_since': self.drying.saved()})
        dry = self._pen_dry()
        self.drying.limits = {int(h): dry[t['pen']] * 60 for h, t in self._tags().items()
                              if t.get('pen') in dry}

    def _pen_dry(self):
        '''{pen key: minutes uncapped} from the pen library (plot/profiles/pens.toml),
        read again when it changes; {} without it.'''
        try:
            mtime = os.path.getmtime(self.dry_pens)
            if mtime != self._pens[0]:
                import tomllib
                with open(self.dry_pens, 'rb') as f:
                    lib = tomllib.load(f)
                lib = {k: v for k, v in lib.items() if isinstance(v, dict)}
                self._pens = (mtime, {k: float(v['dry']) for k, v in lib.items() if v.get('dry')},
                              {k for k, v in lib.items() if v.get('kind', 'pen') not in INKY},
                              {k: float(v['press_max']) for k, v in lib.items() if v.get('press_max')},
                              {k: v.get('kind', 'pen') for k, v in lib.items()},
                              {k: float(v['lock']) for k, v in lib.items() if v.get('lock') is not None})
        except (OSError, ImportError, ValueError) as e:
            if self._pens[0] != 'missing':
                logging.info("[Tool holder] no pen library for drying times (%s): %s", self.dry_pens, e)
            self._pens = ('missing', {}, set(), {}, {}, {})
        return self._pens[1]

    def _plot_progress(self):
        '''A plot's progress, 0..1, the LEDs' steps of it; None: no plot.'''
        if not self._printing():
            return None
        sd = self.printer.lookup_object('virtual_sdcard', None)
        p = float(sd.get_status(self.reactor.monotonic()).get('progress', 0.0) or 0.0) if sd else 0.0
        return int(p * 8) / 8

    def _dry_tick(self, eventtime):
        progress = self._plot_progress()
        if progress != self._led_progress:
            self._led_progress = progress
            self._request_leds()
        if not self.holder or self.holder.occupied is None:
            return eventtime + 1.0
        busy = self._pens_wanted()
        self._sync_drying(busy)
        if self.drying is None:
            return eventtime + 1.0
        now = self.clock()
        carried = self._carried()
        if self._printing() and carried in self.drying.since:
            self.drying.reset(now, carried)     # drawing: its tip is wet
        stages = self.drying.stages(now)        # none while the pens are wanted
        turn = len(stages) > 1 and int(eventtime) % 2 == 0          # several: their digits take turns
        worse = any(s > self._dry_stages.get(t, 0) for t, s in stages.items())
        if stages != self._dry_stages or turn:
            self._dry_stages = stages
            self._request_leds()
        self._dry_silenced &= set(stages)
        loud = set(stages) - self._dry_silenced
        if loud and self.dry_beep > 0 and (worse or eventtime - self._dry_beep_at >= self.dry_beep):
            self._dry_beep_at = eventtime
            self._beep_twice()
        self._idle_prime_check(eventtime, busy)
        return eventtime + 1.0

    def _prime_due(self, now):
        '''Holders whose pen wants priming: past prime_idle_at of its dry time, fineliners (the
        shortest dry time) first, then the driest.'''
        d = self.drying
        if d.off:
            return []                           # capped
        occupied = (self.holder.occupied or set()) if self.holder else set()
        due = [(d.limit(t), -(now - since) / d.limit(t), t) for t, since in d.since.items()
               if t in occupied and now - since >= self.prime_idle_at * d.limit(t)]
        return [t for *_, t in sorted(due)]

    def _idle_prime_check(self, eventtime, busy):
        '''Debug mode: the machine idle for prime_idle_quiet s, nothing carried -> the due pens primed.'''
        if not self.prime_idle or self._priming:
            return
        state = self.printer.get_state_message()[1] if hasattr(self.printer, 'get_state_message') else 'ready'
        if busy or state != 'ready' or self._crashed or self._carried() or self.manual or self._swap_status():
            self._prime_quiet_since = None
            return
        if self._prime_quiet_since is None:
            self._prime_quiet_since = eventtime
        if eventtime - self._prime_quiet_since < self.prime_idle_quiet or eventtime < self._prime_retry_at:
            return
        due = self._prime_due(self.clock())
        if due:
            self._priming = True
            self.reactor.register_callback(lambda e: self._idle_prime(due))

    def _idle_prime(self, tools):
        '''PRIME_PEN for each of `tools`, one pen a script, quick: no homing after each dock (DOCK
        HOME=0). Interruptible between pens: G-code that came meanwhile (it waited for the pen in
        hand) stops the rest, for the next quiet minute. A pen always goes back, also when its prime fails.'''
        try:
            for i, tool in enumerate(tools):
                if i:
                    self.reactor.pause(self.reactor.monotonic() + 0.3)     # a waiting command gets in
                    if not self.prime_idle or self._pens_wanted() or self._carried():
                        self.gcode.respond_info(f"[Prime] idle: stopped for other G-code; "
                                                f"{', '.join(map(str, tools[i:]))} later")
                        return
                self.gcode.respond_info(f"[Prime] idle: priming {tool} (PRIME_IDLE ON=0 stops this)")
                try:
                    self.gcode.run_script(f"LAZY_HOME\nPRIME_PEN T={tool} HOME=0")
                except Exception as e:
                    logging.exception("[Prime] idle priming %s", tool)
                    self._prime_retry_at = self.reactor.monotonic() + 600.0
                    self.gcode.respond_info(f"[Prime] idle priming {tool} failed ({e}): again in 10 min")
                    if self._carried():
                        try:
                            self.gcode.run_script("UNDOCK\nLRT_PROBE_TIP TIP=probe")
                        except Exception as e2:
                            self.gcode.respond_info(f"[Prime] couldn't dock it back: {e2}")
                    return
        finally:
            self._priming = False
            self._prime_quiet_since = None

    def cmd_PRIME_IDLE(self, gcmd):
        on = gcmd.get_int('ON', None, minval=0, maxval=1)
        if on is not None:
            self.prime_idle = bool(on)
            self._prime_quiet_since, self._prime_retry_at = None, 0.0
        self.prime_idle_at = gcmd.get_float('AT', self.prime_idle_at, minval=0.1, maxval=2.0)
        self.prime_idle_quiet = gcmd.get_float('QUIET', self.prime_idle_quiet, minval=5.0)
        due = self._prime_due(self.clock()) if self.drying else []
        gcmd.respond_info(f"[Prime] idle priming {'ON' if self.prime_idle else 'off'}: at {self.prime_idle_at:g} of a "
                          f"pen's dry time, after {self.prime_idle_quiet:g} s idle; due now: "
                          f"{', '.join(map(str, due)) or 'none'}")

    def _beep_twice(self):
        '''Beep beep on LIT's buzzer, off the motion queue: M300 and LIT_TONE dwell (G4),
        which would stall a plot that is running.'''
        now = self.reactor.monotonic()
        for i in range(2):
            def run(eventtime):
                self._play(3000., 120)
                return self.reactor.NEVER
            self.reactor.register_timer(run, now + 0.24 * i)

    def cmd_TOOL_DRY(self, gcmd):
        self._require_holder(gcmd)
        self._sync_drying()
        if self.drying is None:
            raise gcmd.error("[Tool holder] the holders haven't been read yet")
        now = self.clock()
        on = gcmd.get_int('ON', None, minval=0, maxval=1)
        if on is not None and self.drying.switch(bool(on), now):
            self._save_vars({'dry_off': self.drying.off, 'pen_since': self.drying.saved()})
            self._dry_stages, self._dry_silenced = self.drying.stages(now), set()
            self._request_leds()
        if self.drying.off:
            gcmd.respond_info("[Tool holder] Dry watch off: the pens are capped (TOOL_DRY ON=1 once they're uncapped)")
            return
        if gcmd.get_int('RESET', 0):
            tool = gcmd.get_int('T', None)
            self.drying.reset(now, tool)
            self._save_vars({'pen_since': self.drying.saved()})
            self._dry_stages = self.drying.stages(now)
            self._request_leds()
        if gcmd.get_int('SILENCE', 0):
            self._dry_silenced = set(self.drying.stages(now))
        status = self.drying.status(now)
        if not status:
            gcmd.respond_info("[Tool holder] No known pen is out of its cap")
            return
        gcmd.respond_info("[Tool holder] Out of their caps:\n" + "\n".join(
            f"{h}: {s['uncapped'] // 60} min of {s['limit'] // 60:.0f}"
            + (f", OVERDUE (stage {s['stage']})" if s['stage'] else '') for h, s in status.items())
            + ("\n(the clocks stand still while the pens are in use)" if self.drying.busy else ''))

    def get_status(self, eventtime):
        holder = self.holder
        return {
            'tags_on': self._tags_on(),
            'bed': self.bed,
            'placement': self.placement,
            'rtp_calibrated': self.calibrated('rtp'),
            'fsr_calibrated': self.calibrated('fsr'),
            'connected': self.dock.connected,
            'tool_holder': {
                'enabled': holder is not None,
                'ok': bool(holder and holder.ok),
                'occupied': sorted(holder.occupied) if holder and holder.occupied is not None else None,
                'changed_at': holder.changed_at if holder else 0,
                'last_manual': self.last_manual,
                'phase': self.leds.phase if self.leds else None,
                'changing': self.leds.active if self.leds else None,
            },
            'tag': self.tag,
            'scan': self._scan_status(eventtime),
            'drying': self.drying.status(self.clock()) if self.drying else {},
            'dry_off': bool(self.drying and self.drying.off),
            'sing': self._singing(),
            'probe_xy': self.probe_xy,
            'guard': self.guard,
            # a copy: the tags change in place, and Klipper sends subscribers only fields unequal to the
            # last sent (the same dict: never; 2026-11-25 the panel showed the knife for the Staedtler)
            'tools': {k: dict(v) for k, v in self._tags().items()}
                     if self._holder_tags is not None or self.holder else {},
            'manual': self.manual,      # the tool docked by hand (its tags entry; also tools['90']), None: none
            'swap': self._swap_status(),    # TOOL_SWAP waiting for a pen by hand, None: not
            'wipe': self._wipe_status(),
            'sheet': self._sheet_status(),     # the test marks' and purges' sheet: how full (marks.py)
            'leds': {k: v for k, v in self._led_states.items() if v},     # what the UI and dock LEDs show (leds.py)
            'lit': self.lit.status(eventtime) if self.lit else None,     # the head's load cell (lit.py)
            'vacuum': self.vacuum.status(eventtime) if self.vacuum else None,     # the vacuum bed (vacuum.py)
            'boop': {'count': self.boops, 'pending': self._boop_pending, 'g': round(self.boop.peak, 1)},
            # the key posts (keyposts.py) for the macros: _TRAVEL_Z keeps Z at free_z or lower in the zones
            'key_posts': {'enabled': bool(self.posts), 'pushing': self._pushing,
                          **({'left_y': self.posts.left_y, 'right_y': self.posts.right_y,
                              'free_left': self.posts.free_left, 'free_right': self.posts.free_right,
                              'push_z': self.posts.push_z} if self.posts else
                             {'left_y': -1e9, 'right_y': 1e9, 'free_left': 1e9, 'free_right': 1e9, 'push_z': 1e9})},
            'key_posts_check': self.posts_check,
            'maintenance': self.maint.status(self._activity in ('calibrate', 'probe', 'mesh')),
            'k_fraction': self._k_fraction,     # the rack's place as KEY_POSTS_SENSE read it (or a push left it)     # KEY_POSTS_CHECK's touches {left, right: Z or None}
        }


class _KlipperDockIO(DockIO):
    '''docking.py's machine: raw toolhead moves (no offsets, no mesh), LIT, the holders' switches.'''

    def __init__(self, limn, gcmd, lit):
        self.limn, self.gcmd, self.lit = limn, gcmd, lit
        self.toolhead = limn.printer.lookup_object('toolhead')
        self.reactor = limn.reactor

    def move(self, x=None, y=None, z=None, speed=50.0):
        self.toolhead.manual_move([None if v is None else float(v) for v in (x, y, z)], float(speed))

    def position(self):
        return list(self.toolhead.get_position()[:3])

    def wait(self):
        self.toolhead.wait_moves()

    def pause(self, seconds):
        self.reactor.pause(self.reactor.monotonic() + seconds)

    def grams(self, seconds=0.06):
        return self.lit.mean(seconds)

    def tare(self):
        return self.lit.tare()

    def tool_kind(self):
        try:
            return self.lit.tool()[0]
        except (TimeoutError, RuntimeError, ValueError) as e:
            self.say(f"[Dock] LIT doesn't say the tool's ID ({e}): taken as slotted")
            return 'none'

    def in_holder(self, tool):
        holder = self.limn.holder
        if not holder:
            return None
        try:
            return tool in holder.read()
        except OSError:
            return None

    def k_unlocks(self):
        macro = self.limn.printer.lookup_object('gcode_macro _K_STATE', None)
        try:
            n = int(macro.variables.get('unlocks', -1)) if macro else -1
        except (TypeError, ValueError):
            n = -1
        return None if n < 0 else n

    def k_open(self):
        '''K's switch as K_UNLOCK's own QUERY_ENDSTOPS left it (_K_REPORT): triggered = the unlock end.'''
        qe = self.limn.printer.lookup_object('query_endstops', None)
        if qe is None:
            return None
        state = qe.get_status(self.reactor.monotonic()).get('last_query', {}).get('manual_stepper axis_k')
        return None if state is None else bool(state)

    def y_limits(self):
        st = self.toolhead.get_status(self.reactor.monotonic())
        return st['axis_minimum'][1], st['axis_maximum'][1]

    def z_max(self, y):
        return self.limn.posts.z_max(y) if self.limn.posts else float('inf')

    def run(self, script):
        self.limn.gcode.run_script_from_command(script)

    def say(self, msg):
        self.gcmd.respond_info(msg)


def load_config(config):
    return Limn(config)
