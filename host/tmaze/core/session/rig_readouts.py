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
    limit / clock  task training progress, or session elapsed time for Free
    water          :class:`tmaze.core.session.port_counts.PortCounts`

A measure the rig does not compute in the current configuration is shown as
not measured rather than derived here. Headless tests:
python -m unittest tests.test_rig_readouts
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

from tmaze.core.phase3.spatial_ribbon import cue_unit, cue_value
from tmaze.core.phase3.trial_sequence import HIGH, LOW
from tmaze.core.session import fault_policy
from tmaze.core.session.session_limit import mmss
from tmaze.core.session.session_meta import MODE_FREE

DASH = "\u2014"
DOT = " \u00b7 "

# (value, caption) pairs for the large figures.
Figure = Tuple[str, str]


def pct(fraction: Optional[float]) -> str:
    return DASH if fraction is None else f"{round(100 * fraction):d}%"


def header_clock(header: dict, progress: Optional[dict]) -> str:
    """Rig and Metrics share the session timer for Free, not a task clock (ADR-0350)."""
    if header.get("mode") == MODE_FREE:
        elapsed = header.get("elapsed_s")
        return "" if elapsed is None else f"Elapsed {mmss(elapsed)}"
    return clock_text(progress)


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
    return (f"{cue_value(state, label, exact=True)} {cue_unit(state)} \u2192 "
            + ("Left" if is_left else "Right"))


def cue_mapping(state) -> str:
    """The plan's key, not a prediction or evidence of cue playback (ADR-0348)."""
    if state is None or not state.rows:
        return ""
    if state.stimulus.is_am:
        kind, high, low = "AM noise", "FAST", "SLOW"
    else:
        kind, high, low = "Pure tones", HIGH, LOW
    return DOT.join((kind, f"{high} {cue_label(state, HIGH)}",
                     f"{low} {cue_label(state, LOW)}"))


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


def header_status(hs: dict, limit_hit: bool) -> Tuple[str, str]:
    """The header's one-word session state and its severity."""
    if hs.get("unavailable"):
        return "Session state unavailable", ALERT
    if hs.get("stopping"):
        if hs.get("active") and hs.get("stop_ts"):
            return "Stop incomplete · retry Stop", ALERT
        return "Stopping\u2026", ATTENTION
    if fault_policy.RECORD_LOST in hs.get("faults", ()):
        return ("Record lost · Stop" if hs.get("active") else "Session incomplete"), ALERT
    if hs.get("save_error"):
        return "Save error · check files", ALERT
    if hs.get("active"):
        if hs.get("faults"):
            return "Fault \u00b7 see the status line", ALERT
        if limit_hit:
            return "Limit reached \u00b7 remove rat, Stop session", ALERT
        if hs.get("paused"):
            return "Training paused", ATTENTION
        if hs.get("bench") and not hs.get("save"):
            return "Bench · not saving", ATTENTION
        return ("Recording" if hs.get("mode") == MODE_FREE
                else "Training active"), OK
    if hs.get("stop_ts"):
        if hs.get("bench") and not hs.get("save"):
            return "Bench ended · not saved", ATTENTION
        return "Session closed", OK
    return "Not recording", OK


def behavior_text(hs: dict) -> str:
    if hs.get("unavailable"):
        return "Behavior unknown"
    if fault_policy.RECORD_LOST in hs.get("faults", ()):
        return "Behavior incomplete"
    if hs.get("save_error"):
        return "Check saved files"
    if hs.get("stopping") and hs.get("active") and hs.get("save"):
        return "Behavior closing"
    if hs.get("active"):
        return "Behavior saving" if hs.get("save") else "Behavior not saved"
    if hs.get("stop_ts"):
        return "Behavior saved" if hs.get("save") else "Behavior not saved"
    return ""


def video_text(hs: dict, health: Optional[dict], now_mono: float) -> Tuple[str, str]:
    """Show the current writer separately from earlier losses (ADR-0342)."""
    if hs.get("unavailable"):
        return "Video unknown", ATTENTION
    health = health or {}
    gap = hs.get("video_gap")
    if not hs.get("active") or hs.get("files_closed"):
        if hs.get("stop_ts"):
            if gap:
                return "Video incomplete", ALERT
            return ("Video closed" if hs.get("video") else "No video"), OK
        return ("Camera live" if health.get("camera_open")
                else "Camera closed"), (OK if health.get("camera_open")
                                        else ATTENTION)
    if not hs.get("video"):
        return ("Video off · gap" if gap else "Video off"), ATTENTION
    if fault_policy.VIDEO_LOST in hs.get("faults", ()):
        return "Video lost", ALERT
    last = health.get("last_write")
    if last is None:
        return "Video not saving", ALERT
    if now_mono - float(last) > fault_policy.STALL_S:
        return "Video stalled", ALERT
    if health.get("frames_saved") == 0:
        return ("Video starting · gap" if gap else "Video starting"), ATTENTION
    return ("Video saving · gap", ATTENTION) if gap else ("Video saving", OK)


def water_lines(account, last_animal: str = "") -> Tuple[str, str]:
    """Estimated volume from the same RewardAccount as Stop (ADR-0339).

    An incomplete total is only the known part. A firmware echo cannot
    tell us who requested a pulse or fill in an unmeasured volume.
    """
    if account is None:
        return "Unavailable", "No delivery data"

    def volume(source, incomplete):
        if incomplete and not source.supported:
            return "unknown"
        ml = source.supported_ul / 1000.0
        text = f"{ml:.2f} mL"
        if ml > 0 and text == "0.00 mL":
            text = "<0.01 mL"
        return text + (" known" if incomplete else "")

    split, warnings = [], []
    for label, source in (("Automatic", account.task), ("Manual", account.manual)):
        issues = [f"{n} {what}" for n, what in (
            (source.uncertain, "uncertain"), (source.unknown_volume, "unknown volume"),
            (source.in_progress, "pending")) if n]
        split.append(f"{label} {volume(source, bool(issues or account.unreadable))}")
        if issues:
            warnings.append(f"{label}: " + ", ".join(issues))
    if account.unreadable:
        warnings.append(f"{account.unreadable} unreadable")
    lines = [DOT.join(split), *warnings]
    if last_animal:
        lines.insert(0, f"Last session: {last_animal}")
    return volume(account.combined, bool(warnings)), "\n".join(lines)
