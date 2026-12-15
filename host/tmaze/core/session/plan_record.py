"""Settings v3: the prepared experiment, not the changing trial log (ADR-0292).

Build from one preview. Verify against the bundle's own inputs, never the
operator's current files. Only the recorded rows are returned as evidence.
"""

from __future__ import annotations

import json
from hashlib import sha256

from tmaze.core.session import session_plan, session_preview, settings_used
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES


def _initial(schedule):
    if schedule is None:
        return None
    state = schedule.state
    return {
        "seed": state.seed,
        "provisional": schedule.provisional,
        "probe_enabled": state.probe_enabled,
        "probe_windows": [list(pair) for pair in schedule.probe_windows],
        "probe_draws": list(state.probe_start_trials),
        "trials": [dict(trial=r.trial, correct_arm=r.correct_arm, choice_cue=r.choice_cue,
                        return_cue_left=r.return_cue_left, return_cue_right=r.return_cue_right)
                   for r in state.rows],
    }


def _record(plan, schedule, session_id, stage):
    selected = plan.selection
    # Start uses recognized roster IDs verbatim, including spaces (ADR-0075).
    parts = session_id.rsplit("_", 2)
    if (not isinstance(stage, str) or not isinstance(selected.phase, str)
            or len(parts) != 3 or parts[0] != selected.animal):
        raise ValueError("Invalid stage or session ID for this animal")
    if selected.task not in (MODE_PHASE3, MODE_RULES) or (selected.task == MODE_PHASE3) != (schedule is not None):
        raise ValueError("Expected a schedule for the cued task only")
    values = plan.values()
    return {
        "schema_version": settings_used.PLAN_VERSION,
        "session_id": session_id, "session_mode": selected.task,
        "stage": stage, "task_label": settings_used.task_label(selected.task),
        "settings_from": "plan", "settings": values["settings"],
        "procedure": plan.procedure, "phase": selected.phase,
        "animal_inputs": values["animal_inputs"], "roster_sha256": plan.roster_sha256,
        "input_sha256": {name: sha256(data).hexdigest() for name, data in plan.inputs},
        "loaded": values["loaded"], "levels": values["levels"],
        "edits": values["edits"], "guidance": values.get("guidance"),
        "initial_schedule": _initial(schedule),
    }


def frozen_files(preview: session_preview.Preview, *, session_id: str, stage: str) -> dict[str, bytes]:
    """For write_config_snapshot(frozen_files=...). No second read at Start."""
    plan = preview.proposed
    record = _record(plan, preview.schedule, session_id, stage)
    files = dict(plan.inputs)
    files[settings_used.FILE_NAME] = json.dumps(record, indent=2, allow_nan=False).encode()
    return files


def verify(record, sid, mode, copies):
    """Replay to catch a validly indexed but inconsistent record. The replay
    is a comparison, NOT a way to restore a lost row, criterion or schedule."""
    try:
        animal = record["animal_inputs"]
        selected = session_plan.Selection(animal["id"], mode, record["phase"])
        stamp = record["roster_sha256"]
        if not isinstance(stamp, str) or len(stamp) != 64 or len(bytes.fromhex(stamp)) != 32:
            raise ValueError("Invalid roster fingerprint")
        if not isinstance(record["edits"], dict):
            raise ValueError("Expected a map of one-session differences")
        ports = {int(k): v for k, v in record["loaded"].items()}
        plan = session_plan.replay(selected, animal=animal, roster_sha256=stamp,
                                   loaded=ports, changes=record["edits"], inputs=copies)
        schedule = None
        if mode == MODE_PHASE3:
            initial = record["initial_schedule"]
            seed = initial["seed"]
            if type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF:
                raise ValueError("Invalid schedule seed")
            if len(initial["trials"]) != plan.values()["config"]["sequence"]["max_trials"]:
                raise ValueError("Incomplete initial schedule")
            schedule = session_preview.initial_schedule(plan, seed)
        expected = _record(plan, schedule, sid, record["stage"])
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError(f"Incomplete prepared settings: {exc}") from exc

    # Compare JSON types as well as values (True == 1 in Python). Never let
    # a missing null, an inactive flag or an extra invented row go unnoticed.
    if record.keys() != expected.keys():
        raise ValueError("Unexpected or missing prepared settings fields")
    for key, value in expected.items():
        if json.dumps(value, sort_keys=True, allow_nan=False) != json.dumps(
                record[key], sort_keys=True, allow_nan=False):
            raise ValueError(f"Recorded {key} disagrees with the prepared plan")
    return settings_used.rows_to_nested(record["settings"])
