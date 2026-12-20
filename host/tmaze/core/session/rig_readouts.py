"""
rig_readouts.py - the camera-led Rig view's readout text, without Tk.

The camera-led Rig view (docs/decisions/0330) shows a few large figures beside
the camera: for a cued session, choice performance (completed, overall,
recent, the trial limit), accuracy per cue, excursions and choice patterns;
for a shaping recording, reward acquisition. This module only formats values
the rig already computes:

    cued figures   ``phase3_stats.compute`` over the published snapshot
    excursions     the Behavior panel's ``behavior_summary()`` snapshot, the
                   same one the session summary saves
    limit / clock  the task controller's ``training_progress()``
    water          :class:`tmaze.core.session.port_counts.PortCounts`

A measure the rig does not compute in the current configuration is shown as
not measured rather than derived here. Headless tests:
python -m unittest tests.test_rig_readouts
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

from tmaze.core.phase3.spatial_ribbon import cue_unit, cue_value
from tmaze.core.phase3.trial_sequence import HIGH, LOW
from tmaze.core.session.session_limit import mmss
from tmaze.core.session.session_meta import MODE_FREE

DASH = "\u2014"
DOT = " \u00b7 "

# (value, caption) pairs for the large figures.
Figure = Tuple[str, str]


def pct(fraction: Optional[float]) -> str:
    return DASH if fraction is None else f"{round(100 * fraction):d}%"


def clock_text(progress: Optional[dict]) -> str:
    """Training time against the time limit, e.g. ``22:10 / 45:00``; pauses
    are not counted. Empty before Start."""
    if not progress:
        return ""
    text = mmss(progress.get("training_s") or 0.0)
    minutes = progress.get("max_minutes")
    if minutes:
        text += f" / {mmss(float(minutes) * 60.0)}"
    paused = progress.get("paused_s") or 0.0
    if paused >= 1.0:
        text += f"{DOT}paused {mmss(paused)}"
    return text


def limit_figure(progress: Optional[dict]) -> Figure:
    """The count toward the session limit with its unit."""
    unit = (progress or {}).get("unit")
    caption = {"trials": "normal trials only",
               "events": "counted rewards"}.get(unit, "")
    if not progress:
        return DASH, caption or "starts at Start"
    count = int(progress.get("count") or 0)
    most = progress.get("max_count")
    return (f"{count} / {most}" if most else f"{count} (no limit)"), caption


def cue_label(state, label: str) -> str:
    """``8 kHz \u2192 Left`` for the snapshot's cue mapping."""
    is_left = bool(state.high_tone_is_left) == (label == HIGH)
    return (f"{cue_value(state, label)} {cue_unit(state)} \u2192 "
            + ("Left" if is_left else "Right"))


def _cue_line(accuracy: Optional[float], completed: int) -> str:
    if not completed or accuracy is None:
        return f"{DASH}{DOT}0 trials"
    return f"{pct(accuracy)}{DOT}{round(accuracy * completed)}/{completed}"


def cued_title(state, stats) -> str:
    """Readout title. ``current_index`` may already point past the last
    started trial (or equal the plan length), so a stopped plan reports its
    completed count and a running one is clamped to the plan."""
    if state.finished:
        return f"Choice performance \u00b7 stopped after {stats.completed} trials"
    total = max(1, int(getattr(state, "total", 0) or 0))
    return f"Choice performance \u00b7 trial {min(state.current_index + 1, total)}"


def cued_figures(stats, state, progress: Optional[dict]) -> Dict[str, object]:
    """Text for a cued session from ``phase3_stats.compute`` output."""
    out: Dict[str, object] = {
        "completed": (str(stats.completed),
                      f"{stats.correct} correct{DOT}{stats.incorrect} errors"),
        "overall": (pct(stats.accuracy_cum),
                    f"{stats.oob_correct}/{stats.oob_completed} normal"),
        "recent": (pct(stats.accuracy_win), f"last {stats.window_n} normal"),
        "limit": limit_figure(progress),
        "left_right": f"{stats.left_choices} / {stats.right_choices}",
        "win_stay": pct(stats.win_stay),
        "lose_shift": pct(stats.lose_shift),
        "alternation": (pct(stats.alt_rate) if stats.alt_enabled
                        else "not measured"),
        "cues": [],
    }
    if state is not None:
        out["cues"] = [
            (cue_label(state, HIGH), _cue_line(stats.high_accuracy,
                                               stats.high_completed)),
            (cue_label(state, LOW), _cue_line(stats.low_accuracy,
                                              stats.low_completed))]
    return out


def _side(side: Optional[str]) -> str:
    return {"left": "L", "right": "R"}.get((side or "").lower(), "")


def excursion_lines(behavior) -> Dict[str, str]:
    """Excursion counts from a ``BehaviorSnapshot`` (dashes before any)."""
    if behavior is None:
        return {"stem": DASH, "nonstem": DASH, "through": DASH, "run": DASH,
                "rate": DASH, "distance": DASH}
    total = behavior.stem_choices + behavior.nonstem_choices
    run = (f"{behavior.same_side_run_cur} "
           f"{_side(behavior.same_side_run_side)}".strip() + DOT
           + f"max {behavior.same_side_run_max} "
           f"{_side(behavior.same_side_run_max_side)}".strip())
    rate = (DASH if behavior.trials_per_min is None
            else f"{behavior.trials_per_min:.1f}")
    distance = (f"{behavior.distance_cm / 100.0:.0f} m"
                if behavior.distance_contributed else DASH)
    return {"stem": str(behavior.stem_choices),
            "nonstem": str(behavior.nonstem_choices),
            "through": (f"{pct(behavior.compliance_cum)}{DOT}"
                        f"{behavior.stem_choices}/{total}"),
            "run": run, "rate": rate, "distance": distance}


def shaping_figures(progress: Optional[dict]) -> Dict[str, Figure]:
    """Text for a shaping recording from the Rules ``training_progress()``."""
    count = int((progress or {}).get("count") or 0)
    bench = (progress or {}).get("benchmark")
    if bench:
        earned = bench.get("earned")
        bench_fig = (f"{earned if earned is not None else DASH} in "
                     f"{bench.get('minutes'):g} min", "reference only")
    else:
        bench_fig = (DASH, "no benchmark")
    return {"earned": (str(count) if progress else DASH, "counted rewards"),
            "limit": limit_figure(progress),
            "benchmark": bench_fig}


# Header severities: the view colours the status by these.
OK, ATTENTION, ALERT = "ok", "attention", "alert"
# A recording whose writer has not saved a frame for this long is called
# stalled in the header; the session's own fault check decides what happens.
VIDEO_STALL_S = 3.0


def header_status(hs: dict, limit_hit: bool) -> Tuple[str, str]:
    """The header's one-word session state and its severity."""
    if hs.get("stopping"):
        return "Stopping\u2026", ATTENTION
    if hs.get("active"):
        if hs.get("faults"):
            return "Fault \u00b7 see the status line", ALERT
        if limit_hit:
            return "Limit reached \u00b7 remove rat, Stop session", ALERT
        if hs.get("paused"):
            return "Training paused", ATTENTION
        return ("Recording" if hs.get("mode") == MODE_FREE
                else "Training active"), OK
    if hs.get("stop_ts"):
        return "Session closed", OK
    return "Not recording", OK


def behavior_text(hs: dict) -> str:
    if hs.get("active"):
        return "Behavior saving" if hs.get("save") else "Behavior not saved"
    if hs.get("stop_ts"):
        return "Behavior saved" if hs.get("save") else "Behavior not saved"
    return ""


def video_text(hs: dict, health: Optional[dict], now_mono: float) -> Tuple[str, str]:
    """Whether video is saving, from the camera's ``health()``."""
    health = health or {}
    if not hs.get("active"):
        if hs.get("stop_ts"):
            return ("Video closed" if hs.get("video") else "No video"), OK
        return ("Camera live" if health.get("camera_open")
                else "Camera closed"), (OK if health.get("camera_open")
                                        else ATTENTION)
    if not hs.get("video"):
        return "Video off", ATTENTION
    last = health.get("last_write")
    if last is None:
        return "Video not saving", ALERT
    if now_mono - float(last) > VIDEO_STALL_S:
        return "Video stalled", ALERT
    return "Video saving", OK


def water_lines(counts) -> Tuple[str, str]:
    """``("0.84 mL", "Automatic 0.84 mL · Manual 0.00 mL")``."""
    return (f"{counts.total_ul / 1000.0:.2f} mL",
            f"Automatic {counts.auto_ul / 1000.0:.2f} mL{DOT}"
            f"Manual {counts.manual_ul / 1000.0:.2f} mL")
