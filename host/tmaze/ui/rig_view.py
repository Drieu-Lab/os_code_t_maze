"""
rig_view.py - live maze illustration module for experiment_control.py.

Draws a schematic of the Y/T maze and lights a marker at each body-sensor,
lick-port, and reward-solenoid location as protocol-v2 lines arrive from the rig
broker. Sensor/lick markers track on/off edges (S/L); solenoid markers flash
momentarily on each SOL pulse (the ack tmaze_test emits for an R<port><sol>
command) and on each task REWARD line (cue-guided-task emits REWARD, not SOL).

Design (functional core + thin Tk shell):
  - event_from()/parse_line() and update() are pure: no Tk, no I/O. They turn a
    (pre-)parsed serial line into an event and fold it into an immutable
    RigState. The view consumes the shared protocol.LineInfo (parsed once at the
    GUI fan-out; docs/decisions/0056) via event_from(); parse_line() is the
    same decode from a raw string, kept for headless/standalone callers.
  - RigView is the only side-effecting part: it builds the canvas once, recolors
    sensor/lick markers when the state changes, and flashes solenoid markers
    (which are momentary, so they live in the view, not in RigState).

When given a Phase 3 snapshot getter (state_getter), RigView also self-polls it
and paints a loud red "CAP REACHED" bar across the top of the canvas while the
ADR-0190 session cap is in effect (docs/decisions/0190) - drawn over the empty
top margin, so it adds no height to the already-full-height Rig view.

Marker positions are best-effort from the rig photos/sketch
(os_code_t_maze_resources/rig-hardware/circuit_pictures_small: IMG_1136,
IMG_1302_annotated, IMG_1303_annotated) and are isolated in the layout block
below, so they are easy to nudge after a first run.

Sensor markers are labeled with the cue-guided-task roles and ordered to match
the firmware SENSOR_PINS order (ENTRY, EXIT, L_CHOICE, R_CHOICE, L_RETURN,
R_RETURN), so "S,i" lights marker i.

Solenoid markers are keyed by (port, sol) and labeled by port and function
(e.g. "L.R1", "C.drain"), so when a SOL ack arrives the matching marker flashes.
There are fifteen, five per port: sol 0-2 = reward (R1/R2/R3), sol 3 = drain,
sol 4 = rinse (the marker outline color also encodes the role). The fire command
for a marker is "R<port><sol>" (port L/R/C = 0/1/2), shown on the experiment_-
control buttons. The on-canvas position of each solenoid is a best-effort GUESS;
the pin -> physical-location mapping is TBD - fire each command and confirm which
valve actually clicks, then nudge the positions below.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, replace
from typing import Optional, Tuple, Union

from tmaze.core import protocol
from tmaze.core.phase3 import session_cap
from tmaze.core.reward import shaping_limit
from tmaze.core.rig_config import load_rig_config
from tmaze.ui.tooltips import canvas_tip

# firmware/common/rig_config.h is the single source of truth for the pin map;
# read it once so lick roles / the reward column can't drift from the firmware.
# Degrades gracefully (ok == False) if the header can't be parsed. NOTE: trusts
# flashed == source (see rig_config.py) - reflash the Due after editing it.
_RIG_CFG = load_rig_config()

# ============================= Pure: events =============================


@dataclass(frozen=True)
class SensorEdge:
    index: int
    active: bool


@dataclass(frozen=True)
class LickEdge:
    index: int
    active: bool


@dataclass(frozen=True)
class SolenoidPulse:
    """A momentary solenoid fire, from a "SOL,<port>,<sol>" ack."""
    port: int
    sol: int


Event = Union[SensorEdge, LickEdge, SolenoidPulse]

# Which solenoid column the task's REWARD line maps to (so the reward marker
# flashes even though the task emits REWARD, not SOL). Read from
# REWARD_SOLENOID_INDEX in firmware/common/rig_config.h (1 == R2), with a
# hard-coded fallback if the header can't be parsed.
REWARD_SOL_INDEX = _RIG_CFG.reward_sol_index if _RIG_CFG.ok and _RIG_CFG.reward_sol_index is not None else 1
_REWARD_PORT = {"LEFT": 0, "RIGHT": 1, "CENTER": 2, "START": 2}


def event_from(info: protocol.LineInfo) -> Optional[Event]:
    """Turn a pre-parsed protocol.LineInfo into an Event, or None. Pure.

    Handles "<ms>,S|L,<i>,<state>" (sensor/lick edge), "<ms>,SOL,<port>,<sol>"
    (solenoid pulse), and "<ms>,REWARD,<LEFT|RIGHT|CENTER>" (task reward, mapped
    to the reward-column marker at that port). Reads the fields the shared parser
    already computed (docs/decisions/0056) instead of re-parsing.
    """
    if info.sensor is not None:
        return SensorEdge(*info.sensor)
    if info.lick is not None:
        return LickEdge(*info.lick)
    if info.sol is not None:
        return SolenoidPulse(*info.sol)
    parsed = info.parsed
    if parsed is not None and parsed.type == "REWARD" and parsed.fields:
        port = _REWARD_PORT.get(parsed.fields[0].strip().upper())
        return SolenoidPulse(port, REWARD_SOL_INDEX) if port is not None else None
    return None


def parse_line(line: str) -> Optional[Event]:
    """Parse a raw firmware line into an Event (via the shared protocol parser).

    Thin wrapper over event_from() for headless/standalone callers that hold a
    raw string rather than a pre-parsed LineInfo. Pure.
    """
    return event_from(protocol.classify(line))


# ============================= Pure: state ==============================


@dataclass(frozen=True)
class RigState:
    sensors: Tuple[bool, ...]  # length 6, indexed by S,i
    licks: Tuple[bool, ...]    # length 3, indexed by L,i


def initial_state() -> RigState:
    return RigState(sensors=(False,) * 6, licks=(False,) * 3)


def _set(values: Tuple[bool, ...], index: int, active: bool) -> Tuple[bool, ...]:
    items = list(values)
    items[index] = active
    return tuple(items)


def update(state: RigState, event: Optional[Event]) -> RigState:
    """Fold an event into the state, returning a new RigState. Pure."""
    if isinstance(event, SensorEdge) and 0 <= event.index < len(state.sensors):
        return replace(state, sensors=_set(state.sensors, event.index, event.active))
    if isinstance(event, LickEdge) and 0 <= event.index < len(state.licks):
        return replace(state, licks=_set(state.licks, event.index, event.active))
    return state


# ====================== Pure: layout (editable) =========================
# Canvas is CANVAS_W x CANVAS_H. Geometry matches the real rig (see rig photos
# IMG_1136 sketch + IMG_1302_annotated): a funnel/trapezoid footprint - a narrow
# start box at bottom-center (Lick1), outer walls fanning up to the two top
# reward corners (Lick3 top-left, Lick2 top-right) - with two central divider
# wedges (islands) that separate the central stem from the side/return arms.
#
# All coordinates are isolated here so they are easy to nudge after a run.

CANVAS_W = 480
# The drawn content spans y ~= 68 (top maze wall) to ~548 (center-port solenoid
# labels). The layout coordinates below were authored with a wide top margin
# (maze wall at y=70), so the whole drawing is shifted UP by LAYOUT_Y_SHIFT at
# draw time (applied in the drawing helpers, not baked into each constant) and
# the canvas is sized to the shifted content + a small margin, so it fits its
# pane without clipping the bottom or wasting space at the top.
LAYOUT_Y_SHIFT = -56     # move everything up to remove the dead top margin
CANVAS_H = 500           # shifted content (~68..548 -> ~12..492) + bottom margin

MARKER_R = 12
SOL_MARKER_R = 7         # solenoids are smaller, three-to-a-cluster
SOL_FLASH_MS = 300       # how long a solenoid marker stays lit per pulse

# Legend anchors: in the empty triangles flanking the funnel's lower half.
LEGEND_LEFT_X, LEGEND_LEFT_Y = 16, 384     # bottom-left: marker states
LEGEND_RIGHT_X, LEGEND_RIGHT_Y = 316, 414  # bottom-right: solenoid role key

COLOR_IDLE = "#cfcfcf"
COLOR_SENSOR = "#2ca02c"   # green
COLOR_LICK = "#1f77b4"     # blue
COLOR_SOLENOID = "#ff7f0e" # orange flash (fill) on any SOL pulse
# Solenoid role shown by the marker OUTLINE (fill flashes orange when pulsed):
COLOR_SOL_REWARD = "#333333"  # sol 0-2 (R1/R2/R3)
COLOR_SOL_DRAIN = "#8c564b"   # sol 3   (brown)
COLOR_SOL_RINSE = "#9467bd"   # sol 4   (purple)
COLOR_FLOOR = "#f2f2f2"
COLOR_WEDGE = "#4a4a4a"
COLOR_WALL = "#333333"

# Session-cap alert banner (docs/decisions/0190). When the ADR-0190 cap fires the
# operator is usually watching the Rig view, not the Task tab, so paint a loud,
# full-width red bar across the TOP of the maze canvas (only while capped). It is
# a canvas item drawn over the schematic's top margin, so it adds NO height - the
# Rig view is already at the monitor's full vertical span (FW-0070). It blinks
# between two reds to catch the eye; the Session Stop button turns red in step.
CAP_BANNER_H = 40           # bar height in px (over the empty top margin)
CAP_POLL_MS = 500           # blink / re-check cadence
COLOR_CAP_A = "#c62828"     # blink phase A (deep red)
COLOR_CAP_B = "#ff5252"     # blink phase B (bright red)
COLOR_CAP_TEXT = "#ffffff"

# Maze footprint polygon (the walkable floor): a funnel - a wide top (the T-arm
# spanning the two reward ports), outer return walls slanting down to a narrow
# start box at the bottom.
#   top-left -> top-right -> right wall -> start box (R,bottom-R,bottom-L,L) -> left wall
MAZE_FOOTPRINT = (
    (60, 70), (420, 70),          # top wall == top T-arm (reward ports at its ends)
    (280, 460),                   # right return wall down to start box
    (280, 510), (200, 510),       # start box bottom
    (200, 460),                   # left side of start box up to left return wall
)

# Two WIDE central divider wedges (dark islands), each a triangle with apex
# pointing down toward the start. They separate the central stem (between them)
# from the left/right return arms (outside them), and their flat tops sit below
# the top T-arm so the choice beams read as being on the arm, not the stem.
LEFT_WEDGE = ((118, 128), (220, 128), (208, 430))
RIGHT_WEDGE = ((260, 128), (362, 128), (272, 430))
MAZE_WEDGES = (LEFT_WEDGE, RIGHT_WEDGE)


@dataclass(frozen=True)
class Marker:
    x: int
    y: int
    label: str


# Sensor markers: index 0..5 == S,i, in firmware SENSOR_PINS / Beam order
# (0 ENTRY, 1 EXIT, 2 L_CHOICE, 3 R_CHOICE, 4 L_RETURN, 5 R_RETURN). Placement
# follows the hand-drawn schematic (IMG_1136): ENTRY/EXIT on the central stem,
# the CHOICE beams up on the top T-arm toward the rewards, and the RETURN beams
# on the outer return arms - a different segment from the choices.
SENSOR_MARKERS = (
    Marker(240, 360, "ENTRY"),     # 0 - central stem, lower (Path2)
    Marker(240, 175, "EXIT"),      # 1 - central stem, upper / T-junction (Path5)
    Marker(158, 100, "L_CHOICE"),  # 2 - top T-arm, left toward left reward (Path6)
    Marker(322, 100, "R_CHOICE"),  # 3 - top T-arm, right toward right reward (Path4)
    Marker(156, 300, "L_RETURN"),  # 4 - left return arm (Path1)
    Marker(324, 300, "R_RETURN"),  # 5 - right return arm (Path3)
)

# Lick markers: index 0..2 == L,i. The (x, y) positions are the rig geometry
# verified on the bench (index 2 = bottom-center start port); the role text in
# each label is read from firmware/common/rig_config.h via rig_config.py, so it
# can't drift from the firmware. If the header's role aliases disagree with the
# geometry here, that mismatch is the bug to fix in the header (then reflash).
def _lick_marker_label(index: int) -> str:
    if _RIG_CFG.ok:
        role = _RIG_CFG.lick_role(index)
        if role:
            return f"L{index} ({role})"
    return f"L{index}"


LICK_MARKERS = (
    Marker(80, 92, _lick_marker_label(0)),    # left end of top T-arm
    Marker(400, 92, _lick_marker_label(1)),   # right end of top T-arm
    Marker(240, 485, _lick_marker_label(2)),  # bottom-center (start port)
)


@dataclass(frozen=True)
class SolenoidMarker:
    port: int
    sol: int
    x: int
    y: int
    label: str   # port-function role, e.g. "L\u00b7R1", "C\u00b7drain"


# Solenoids: fifteen total, five per port (sol 0-2 = reward R1/R2/R3, sol 3 =
# drain, sol 4 = rinse - per SOLENOID_TABLE and the green-circled valves in the
# rig photos). Keyed by (port, sol) so a "SOL,<port>,<sol>" ack flashes the
# matching marker. ports: 0=left, 1=right, 2=center/start. Role is shown by both
# the label (port-function, e.g. "L.R1") and the marker outline color; the fire
# command is "R<port><sol>".
#
# POSITIONS ARE SCHEMATIC GUESSES laid out per-port (left edge, right edge, and a
# bottom row), loosely following the photo (drain above / rinse below the reward
# cluster; center: rinse, drain, then the three reward). The command -> physical-
# valve mapping is unknown: fire one command at a time, confirm which valve
# clicks, then nudge x/y here.
SOLENOID_MARKERS = (
    # Left port: vertical column on the left edge (drain, R1-3, rinse).
    SolenoidMarker(0, 3, 40, 110, "L\u00b7drain"),
    SolenoidMarker(0, 0, 40, 136, "L\u00b7R1"),
    SolenoidMarker(0, 1, 40, 162, "L\u00b7R2"),
    SolenoidMarker(0, 2, 40, 188, "L\u00b7R3"),
    SolenoidMarker(0, 4, 40, 214, "L\u00b7rinse"),
    # Right port: vertical column on the right edge (drain, R1-3, rinse).
    SolenoidMarker(1, 3, 440, 110, "R\u00b7drain"),
    SolenoidMarker(1, 0, 440, 136, "R\u00b7R1"),
    SolenoidMarker(1, 1, 440, 162, "R\u00b7R2"),
    SolenoidMarker(1, 2, 440, 188, "R\u00b7R3"),
    SolenoidMarker(1, 4, 440, 214, "R\u00b7rinse"),
    # Center/start port: bottom row below the start box (rinse, drain, R1-3).
    SolenoidMarker(2, 4, 150, 532, "C\u00b7rinse"),
    SolenoidMarker(2, 3, 188, 532, "C\u00b7drain"),
    SolenoidMarker(2, 0, 236, 532, "C\u00b7R1"),
    SolenoidMarker(2, 1, 264, 532, "C\u00b7R2"),
    SolenoidMarker(2, 2, 292, 532, "C\u00b7R3"),
)


def _sol_outline(sol: int) -> str:
    if sol <= 2:
        return COLOR_SOL_REWARD
    if sol == 3:
        return COLOR_SOL_DRAIN
    return COLOR_SOL_RINSE


# ========================= Side-effecting view ==========================


class RigView:
    """Tk module: draws the maze and recolors markers on state changes.

    Module contract used by experiment_control.py: widget() and apply(line).
    """

    def __init__(self, parent: tk.Misc, state_getter=None, limit_getter=None):
        # ``state_getter`` (optional) returns the latest published
        # Phase3StateSnapshot (or None); when given, the view self-polls it to
        # raise the session-cap banner (docs/decisions/0190), mirroring how the
        # trial ribbon pulls the same snapshot on the Rig view (ADR-0057/0135).
        # ``limit_getter`` (optional) returns a shaping recording's reached
        # session limit (or None), shown in the same banner
        # (docs/decisions/0273).
        self._state_getter = state_getter
        self._limit_getter = limit_getter
        self.state = initial_state()
        self.canvas = tk.Canvas(
            parent, width=CANVAS_W, height=CANVAS_H,
            bg="white", highlightthickness=0,
        )
        self._draw_maze()
        self._sensor_items = [self._make_marker(m) for m in SENSOR_MARKERS]
        self._lick_items = [self._make_marker(m) for m in LICK_MARKERS]
        # Solenoids: (port, sol) -> canvas item, plus a pending after-job per
        # marker so rapid repeats just restart the flash instead of stacking.
        self._sol_items = {
            (sm.port, sm.sol): self._make_sol_marker(sm) for sm in SOLENOID_MARKERS
        }
        self._sol_jobs: dict = {}
        self._draw_legend()
        # Cap banner (hidden until the cap fires) + its blink/poll state. Created
        # last so it draws ON TOP of the schematic (docs/decisions/0190).
        self._cap_rect, self._cap_text = self._make_cap_banner()
        self._cap_blink = False
        self._cap_after: Optional[str] = None
        self._add_marker_tooltips()
        if self._state_getter is not None or self._limit_getter is not None:
            self._poll_cap()

    def _add_marker_tooltips(self) -> None:
        """Attach hover tooltips (text from tooltip_text.py) to every marker."""
        for i, item in enumerate(self._sensor_items):
            canvas_tip(self.canvas, item, "marker.sensor", index=i)
        for i, item in enumerate(self._lick_items):
            canvas_tip(self.canvas, item, "marker.lick", index=i)
        for sm in SOLENOID_MARKERS:
            canvas_tip(self.canvas, self._sol_items[(sm.port, sm.sol)],
                       "marker.solenoid", port=sm.port, sol=sm.sol)

    # ---- module contract ----
    def widget(self) -> tk.Widget:
        return self.canvas

    def apply(self, info: protocol.LineInfo) -> None:
        event = event_from(info)
        new_state = update(self.state, event)
        if new_state != self.state:
            self.state = new_state
            self._render()
        if isinstance(event, SolenoidPulse):
            self._flash_solenoid(event.port, event.sol)

    def close(self) -> None:
        """Cancel the cap-banner poll on app exit (docs/decisions/0190). Called by
        experiment_control's module close() sweep."""
        if self._cap_after is not None:
            try:
                self.canvas.after_cancel(self._cap_after)
            except tk.TclError:
                pass
            self._cap_after = None

    # ---- session-cap banner (docs/decisions/0190) ----
    def _make_cap_banner(self) -> Tuple[int, int]:
        """Build the (hidden) full-width red bar + centred text at the very top."""
        rect = self.canvas.create_rectangle(
            0, 0, CANVAS_W, CAP_BANNER_H, fill=COLOR_CAP_A, outline="",
            state="hidden")
        text = self.canvas.create_text(
            CANVAS_W / 2, CAP_BANNER_H / 2, text="", fill=COLOR_CAP_TEXT,
            font=("TkDefaultFont", 11, "bold"), state="hidden")
        return rect, text

    @staticmethod
    def _cap_banner_text(hit: dict) -> str:
        """One loud line from the controller's cap record: which limit bound, and
        the action to take. Pure (no Tk), so it is unit-testable headless.
        A shaping limit names its rewards (docs/decisions/0273)."""
        if hit.get("reason") == session_cap.REASON_TRIALS:
            limit = f"{hit.get('max_trials')} trials"
        elif hit.get("reason") == shaping_limit.REASON_REWARDS:
            limit = f"{hit.get('max_rewards')} rewards"
        else:
            limit = f"{session_cap.mmss((hit.get('max_minutes') or 0.0) * 60.0)} min"
        return f"CAP REACHED ({limit}) - remove rat, Stop session"

    def _cap_hit(self):
        """The published snapshot's cap record, else a shaping recording's
        reached limit, or None. Never raises."""
        hit = None
        if self._state_getter is not None:
            try:
                snap = self._state_getter()
            except Exception:
                snap = None
            hit = getattr(snap, "cap_reached", None) if snap is not None else None
        if not hit and self._limit_getter is not None:
            try:
                hit = self._limit_getter()
            except Exception:
                hit = None
        return hit

    def _poll_cap(self) -> None:
        try:
            self._refresh_cap()
        finally:
            try:
                self._cap_after = self.canvas.after(CAP_POLL_MS, self._poll_cap)
            except tk.TclError:
                self._cap_after = None

    def _refresh_cap(self) -> None:
        hit = self._cap_hit()
        if not hit:
            if self.canvas.itemcget(self._cap_rect, "state") != "hidden":
                self.canvas.itemconfig(self._cap_rect, state="hidden")
                self.canvas.itemconfig(self._cap_text, state="hidden")
            return
        # Shown + blinking: alternate the two reds so the bar pulses.
        self._cap_blink = not self._cap_blink
        self.canvas.itemconfig(
            self._cap_rect, state="normal",
            fill=COLOR_CAP_A if self._cap_blink else COLOR_CAP_B)
        self.canvas.itemconfig(self._cap_text, state="normal",
                               text=self._cap_banner_text(hit))
        self.canvas.tag_raise(self._cap_rect)
        self.canvas.tag_raise(self._cap_text)

    # ---- drawing ----
    def _draw_maze(self) -> None:
        self.canvas.create_polygon(
            self._flatten(MAZE_FOOTPRINT),
            fill=COLOR_FLOOR, outline=COLOR_WALL, width=3,
        )
        for wedge in MAZE_WEDGES:
            self.canvas.create_polygon(
                self._flatten(wedge), fill=COLOR_WEDGE, outline=COLOR_WEDGE,
            )

    @staticmethod
    def _flatten(points) -> list:
        # Every point is (x, y); shift y up by LAYOUT_Y_SHIFT so polygons move
        # with the markers (see the CANVAS_H note above).
        return [c for pt in points for c in (pt[0], pt[1] + LAYOUT_Y_SHIFT)]

    def _make_marker(self, m: Marker) -> int:
        r = MARKER_R
        my = m.y + LAYOUT_Y_SHIFT           # shifted draw position (see CANVAS_H)
        circle = self.canvas.create_oval(
            m.x - r, my - r, m.x + r, my + r,
            fill=COLOR_IDLE, outline="#333333", width=2,
        )
        # Label clear of the corridors: top T-arm markers label above; others
        # label outboard of center (left/right) or below for the central stem.
        # Classify on the authored geometry (m.x/m.y); place at the shifted my.
        cx = CANVAS_W / 2
        if m.y < 130:
            tx, ty, anchor = m.x, my - r - 4, "s"
        elif m.x < cx - 40:
            tx, ty, anchor = m.x - r - 4, my, "e"
        elif m.x > cx + 40:
            tx, ty, anchor = m.x + r + 4, my, "w"
        else:
            tx, ty, anchor = m.x, my + r + 9, "n"
        self.canvas.create_text(tx, ty, text=m.label, anchor=anchor,
                                font=("TkDefaultFont", 8))
        return circle

    def _make_sol_marker(self, sm: SolenoidMarker) -> int:
        r = SOL_MARKER_R
        sy = sm.y + LAYOUT_Y_SHIFT          # shifted draw position (see CANVAS_H)
        circle = self.canvas.create_oval(
            sm.x - r, sy - r, sm.x + r, sy + r,
            fill=COLOR_IDLE, outline=_sol_outline(sm.sol), width=2,
        )
        cx = CANVAS_W / 2
        # Side columns sit in narrow margins, so role labels read inward (over
        # the open floor) to avoid clipping off-canvas; bottom row labels below.
        if sm.x < cx - 120:        # left margin -> label inward (right)
            tx, ty, anchor = sm.x + r + 3, sy, "w"
        elif sm.x > cx + 120:      # right margin -> label inward (left)
            tx, ty, anchor = sm.x - r - 3, sy, "e"
        else:                      # bottom cluster -> label below
            tx, ty, anchor = sm.x, sy + r + 3, "n"
        self.canvas.create_text(tx, ty, text=sm.label, anchor=anchor,
                                font=("TkDefaultFont", 7))
        return circle

    def _flash_solenoid(self, port: int, sol: int) -> None:
        item = self._sol_items.get((port, sol))
        if item is None:
            return
        self.canvas.itemconfig(item, fill=COLOR_SOLENOID)
        job = self._sol_jobs.get((port, sol))
        if job is not None:
            try:
                self.canvas.after_cancel(job)
            except Exception:
                pass
        self._sol_jobs[(port, sol)] = self.canvas.after(
            SOL_FLASH_MS, lambda: self.canvas.itemconfig(item, fill=COLOR_IDLE))

    def _legend_row(self, x: int, y: int, fill: str, outline: str, text: str) -> int:
        y = y + LAYOUT_Y_SHIFT              # shifted draw position (see CANVAS_H)
        swatch = self.canvas.create_oval(x, y, x + 14, y + 14, fill=fill,
                                         outline=outline, width=2)
        self.canvas.create_text(x + 22, y + 7, anchor="w", text=text,
                                font=("TkDefaultFont", 8))
        return swatch

    def _draw_legend(self) -> None:
        # The legend lives in the empty triangles flanking the funnel's lower
        # half, so it never collides with the top reward ports / lick markers.
        # Bottom-left: marker states (fill color). Bottom-right: solenoid role
        # (outline color, matching the idle markers).
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_LEFT_X, LEGEND_LEFT_Y, COLOR_SENSOR, "#333333",
            "sensor active"), "legend.sensor")
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_LEFT_X, LEGEND_LEFT_Y + 20, COLOR_LICK, "#333333",
            "lick active"), "legend.lick")
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_LEFT_X, LEGEND_LEFT_Y + 40, COLOR_SOLENOID, "#333333",
            "solenoid pulsed"), "legend.solenoid")

        self.canvas.create_text(LEGEND_RIGHT_X, LEGEND_RIGHT_Y - 16 + LAYOUT_Y_SHIFT,
                                anchor="w", text="solenoid role:",
                                font=("TkDefaultFont", 8))
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_RIGHT_X, LEGEND_RIGHT_Y, COLOR_IDLE, COLOR_SOL_REWARD,
            "reward"), "legend.role.reward")
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_RIGHT_X, LEGEND_RIGHT_Y + 20, COLOR_IDLE, COLOR_SOL_DRAIN,
            "drain"), "legend.role.drain")
        canvas_tip(self.canvas, self._legend_row(
            LEGEND_RIGHT_X, LEGEND_RIGHT_Y + 40, COLOR_IDLE, COLOR_SOL_RINSE,
            "rinse"), "legend.role.rinse")

    def _render(self) -> None:
        for i, item in enumerate(self._sensor_items):
            self.canvas.itemconfig(
                item, fill=COLOR_SENSOR if self.state.sensors[i] else COLOR_IDLE)
        for i, item in enumerate(self._lick_items):
            self.canvas.itemconfig(
                item, fill=COLOR_LICK if self.state.licks[i] else COLOR_IDLE)
