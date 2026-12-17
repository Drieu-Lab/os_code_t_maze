"""
task_summary.py - each task's inputs to the end-of-session summary (pure core).

At Stop the Session panel builds the session summary with
``session_summary.build_summary``. The parts that come from the task differ
by session mode: a Phase 3 Cued session gives its trial stats, cue mapping,
session limit, water target and task params; a Rules Shaping session gives
the reward pulses its rules fired between Start and Stop
(docs/decisions/0071, 0245); a Free Recording gives nothing but its mode
(docs/decisions/0284). The task tab hands over its raw values and these
functions turn them into ``build_summary``'s keyword arguments, so the tab
holds no summary logic and the panel no longer branches on the mode
(docs/decisions/0265). Moved unchanged from the panel.

Pure: reads only the bundle's own record of the settings used (or, for an
older bundle, its config/phase3.json copy); headless tests:
python -m unittest tests.test_task_interface
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from tmaze.core.phase3 import phase3_stats
from tmaze.core.session import session_summary, settings_evidence
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES

# The reward well's firmware port index, whose curve the water figures use
# when the task names no port (docs/decisions/0007, 0238).
CENTER_PORT = 2
# The bundle's config folder and its Phase 3 settings copy (ADR-0072); the
# Session panel writes the folder and the Phase 3 tab names the copy. The
# copy is the file as the tab loaded it (docs/decisions/0277).
CONFIG_SUBDIR = settings_evidence.CONFIG_SUBDIR
PHASE3_COPY = settings_evidence.PHASE3_COPY


def tones_from_snapshot(snap) -> Dict[str, Any]:
    """The cue->side mapping recorded in a Phase 3 table snapshot; in an AM
    noise run HIGH = the fast rate (docs/decisions/0222)."""
    tones = {
        "high_tone_is_left": snap.high_tone_is_left,
        "high_tone_is_left_source": getattr(
            snap, "high_tone_is_left_source", "config"),
        "high_tone_hz": snap.high_tone_hz,
        "low_tone_hz": snap.low_tone_hz,
    }
    st = getattr(snap, "stimulus", None)
    if st is not None:
        tones["cue_stimulus"] = st.kind
        if st.is_am:
            tones["am_fast_hz"] = st.am_fast_hz
            tones["am_slow_hz"] = st.am_slow_hz
    return tones


def pre_start_trial_count(snap, t0_iso: Optional[str]) -> Optional[int]:
    """How many Phase 3 trials started before the session's t0 (review
    finding L7): Phase 3 can run trials before Start (docs/decisions/0066).
    None with no snapshot."""
    if snap is None:
        return None
    starts = [getattr(r, "trial_start_iso", None) for r in snap.rows]
    return session_summary.count_trials_started_before(starts, t0_iso)


def phase3_settings(session_dir: str, *, current: bool) -> Optional[dict]:
    """Unknown on missing or damaged evidence; Stop must still report the
    trials and measured pulses. The bundle audit explains failures (ADR-0288)."""
    try:
        folder = Path(session_dir)
        return settings_evidence.read_effective(
            folder, MODE_PHASE3, settings_evidence.read_snapshot(folder), current=current)
    except Exception:
        return None


def task_params_from_bundle(session_dir: Optional[str], *, current=False) -> dict:
    """The Phase 3 shaping params for the summary, read from the session's
    own record of the settings it used (docs/decisions/0072, 0073, 0277).
    ``{}`` with no session folder or an unreadable record, so the summary
    omits the section."""
    if session_dir is None:
        return {}
    cfg = phase3_settings(session_dir, current=current)
    if cfg is None:
        return {}
    seq = cfg.get("sequence", {})
    reward = cfg.get("reward", {})
    cue = cfg.get("cue", {})
    return {
        "max_same_run": seq.get("max_same_run"),
        "max_alt_run": seq.get("max_alt_run"),
        "block_size": seq.get("block_size"),
        # Closed-loop debias generator + its knobs (ADR-0086), so the summary's
        # params block matches the data-file header + config snapshot.
        "generator": seq.get("generator"),
        "debias_blocks": seq.get("debias_blocks"),
        "alternation_blocks": seq.get("alternation_blocks"),
        "reward_incorrect": reward.get("reward_incorrect"),
        "reward_pulse_ms": reward.get("pulse_ms"),
        "max_topups": reward.get("max_topups"),
        "require_up_stem": cue.get("require_up_stem"),
        "min_confidence": cue.get("min_confidence"),
        # The session cap (docs/decisions/0190) as archived; the top-level
        # ``session_cap`` block adds whether it fired.
        "session_cap": cfg.get("session_cap"),
    }


def phase3_summary_kwargs(*, snapshot, t0_iso: Optional[str], locomotor,
                          params: dict, reward_port=CENTER_PORT,
                          session_cap: Optional[dict] = None,
                          water_target: Optional[dict] = None,
                          restart_water: Optional[dict] = None,
                          training_clock: Optional[dict] = None
                          ) -> Dict[str, Any]:
    """A Phase 3 Cued session's summary arguments. ``snapshot`` is the
    published Phase 3 table (None: no stats, seed or mapping); the rest are
    passed through (docs/decisions/0190, 0191, 0238, 0262)."""
    if snapshot is None:
        cued, seed, tones = None, None, {}
    else:
        cued = phase3_stats.compute(snapshot)
        seed = snapshot.seed
        tones = tones_from_snapshot(snapshot)
    out = {
        "cued": cued, "locomotor": locomotor, "seed": seed, "tones": tones,
        "params": params, "reward_port": reward_port,
        "pre_start_trials": pre_start_trial_count(snapshot, t0_iso),
        "session_cap": session_cap, "water_target": water_target,
        "restart_water": restart_water,
    }
    if training_clock is not None:
        out["training_clock"] = training_clock
    return out


def rules_summary_kwargs(pulses: List[tuple],
                         first_reward_pulses: int = 0,
                         session_limit: Optional[dict] = None,
                         training_clock: Optional[dict] = None,
                         benchmark: Optional[dict] = None) -> Dict[str, Any]:
    """A Rules Shaping session's summary arguments: the rule-fired pulses
    counted between Start and Stop, named on the port the rules fired on (the
    first pulse's; each pulse is still converted on its own port's curve), or
    the reward well when none fired (docs/decisions/0245). ``first_reward_
    pulses`` is how many of them were the profile's one-off first reward and
    its top-ups (docs/decisions/0272); ``session_limit`` is the recording's
    shaping limit block, or None (docs/decisions/0273); ``benchmark`` the
    plan's saved benchmark, or None (docs/decisions/0310)."""
    pulses = list(pulses)
    out = {
        "reward_port": pulses[0][0] if pulses else CENTER_PORT,
        "session_mode": MODE_RULES,
        "rules_pulses": pulses,
        "rules_first_reward_pulses": int(first_reward_pulses),
        "session_limit": session_limit,
    }
    if training_clock is not None:
        out["training_clock"] = training_clock
    if benchmark is not None:
        out["benchmark"] = benchmark
    return out


def free_summary_kwargs() -> Dict[str, Any]:
    """A Free Recording's summary arguments: no task data, so only the mode
    and the reward well, whose curve the hand-given water is figured on. No
    excursion counts: the behaviour panel resets them at a Phase 3 arm only,
    so in a free session they would be another session's
    (docs/decisions/0284)."""
    return {"session_mode": MODE_FREE, "reward_port": CENTER_PORT}
