"""
bundle_audit.py - read-only integrity checks INSIDE each session bundle (pure core).

Bug ``#260720_DataLogging`` asked whether data logging has integrity issues:
completeness, correct per-session routing, no dropped or duplicated records.
``records_audit`` checks the records AROUND the sessions (husbandry rows,
annotations, the registry); this core checks what each bundle holds against
itself. The streams of one session record the same events more than once - a
reward is a trial-CSV row, a ``REWARD`` echo in the serial capture and a count
in the summary - so they can be reconciled (docs/decisions/0204):

- ``files``     every stream the manifest lists exists, inside its own bundle,
                and the folder is not an unconfirmed Start (ADR-0297);
- ``config``    each snapshotted config file still matches its SHA-256;
- ``identity``  the session id / animal agree across manifest, trial CSV,
                serial capture, video sidecar and animal state;
- ``trials``    trial numbers 1..N without gaps or repeats, times in order and
                inside the session;
- ``rewards``   serial reward pulses == rewarded trials + top-ups + hand-given
                pulses, and each rewarded trial has its pulse;
- ``manual``    the manual-pulse file's counted presses == the summary's
                hand-given pulses (format 9+, docs/decisions/0257);
- ``valves``    the valve liquids frozen at Start agree with the prepared plan
                (format 10+, docs/decisions/0306);
- ``cues`` / ``licks``  each trial's firmware-clock stamps exist in the capture
                (they are copied from those lines, so the match is exact);
- ``serial``    no lines dropped by the firmware (``TXDROP``), no silences
                longer than the liveness probe allows, no firmware clock jumps;
- ``summary``   the summary's counts equal the trial CSV's;
- ``video``     frames lost by the camera, the sidecar covers the session; from
                format 12 per declared segment, with each gap between segments
                and its reason (off by choice, lost, unknown; ADR-0314);
- ``tracking``  from format 12, the tracking file covers the session.

``bundle_audit_inputs`` reads the files into ``BundleInputs``; nothing here
touches the disk, so a check that fails is testable from a dict. A check whose
inputs a bundle predates (e.g. ``TXDROP`` before firmware v9) is listed in
``BundleAudit.not_checked`` rather than reported as a problem.

What a bundle must hold depends on its ``session_mode`` label (docs/decisions/
0244): a Phase 3 session lists ``phase3_task``, a Rules Shaping session
``rules_task`` (its rule-fired pulses counted in the summary), a Passive
session and a Free Recording no task file (a Free Recording's every reward
pulse is hand-given, docs/decisions/0284). A bundle without the label is a
Phase 3 session.

Pure stdlib; headless tests: python -m unittest tests.test_bundle_audit
"""

from __future__ import annotations

import datetime as _dt
import os
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from tmaze.core.cue_command import format_rate
from tmaze.core.phase3 import phase3_log as p3
from tmaze.core.phase3.phase3_config import to_trial_config
from tmaze.core.reward import (
    delivery_check, reward_accounting, shaping_limit, valve_liquids)
from tmaze.core.reward.reward_calibration import TASK_VALVE, normalize_port
from tmaze.core.session import recording_layout
from tmaze.core.session.settings_used import rows_to_nested
from tmaze.core.session.session_meta import (MODE_FREE, MODE_PASSIVE,
                                             MODE_PHASE3, MODE_RULES,
                                             SESSION_MODES,
                                             SessionTags, resolve_tags)

ERROR, WARNING, NOTE = "error", "warning", "note"

# Firmware-clock stamps in the trial CSV are copied from the serial echo lines
# (phase3_log: choice_cue_on_fw_ms / reward_cmd_fw_ms / lick_fw_ms), so a real
# stamp matches its line exactly; 2 ms only absorbs rounding.
FW_MATCH_TOL_MS = 2
# The broker probes a port after 10 s of silence and gives up at 25 s
# (serial_liveness, ADR-0062), so a healthy full capture never goes longer than
# this without a line; a longer gap is a link that stopped answering.
LINK_SILENCE_S = 30.0
# A firmware clock that runs backwards by more than this is a board reset.
FW_BACKWARDS_MS = 1000
# A trial ending this long after Stop was still being written after the session.
END_SLACK_S = 30.0
# A trial starting this long before Start belongs to an earlier recording of the
# same run (the recording was restarted mid-task, ADR-0198).
PRE_START_SLACK_S = 5.0
# The video sidecar's animal when the camera was never told the animal id.
SIDECAR_ANIMAL_PLACEHOLDER = "animal"
# From summary schema v5 ``manual_water`` counts operator pulses only; before,
# it counted every REWARD echo, task pulses included (ADR-0084).
MANUAL_OPERATOR_ONLY_FROM = 5
# Video starting later / ending earlier than the session by more than this.
VIDEO_COVER_SLACK_S = 5.0
# Frames the camera lost above this fraction are a warning; below, a note.
LOST_FRAMES_WARN = 0.01
# A stretch longer than this with no tracking row is a tracking gap. The same
# slack as the video edges above: the tracker runs at the camera's ~30 fps, so
# a 5 s hole is a stopped camera or tracker, not ordinary jitter (ADR-0314).
TRACKING_GAP_S = VIDEO_COVER_SLACK_S
# The Rules Shaping event CSV's manifest stream (docs/decisions/0244).
RULES_TASK_STREAM = "rules_task"
# Streams whose file must be non-empty (notes / excursions may legitimately be).
MUST_HAVE_DATA = ("phase3_task", RULES_TASK_STREAM, "serial_full", "camera_video",
                  "camera_sidecar", recording_layout.TRACKING_STREAM)
# The task file each session mode must list (docs/decisions/0244): a Passive
# session and a Free Recording (docs/decisions/0284) run no task. An unknown
# mode is checked like a Phase 3 one.
TASK_STREAM_BY_MODE = {MODE_PHASE3: "phase3_task", MODE_RULES: RULES_TASK_STREAM,
                       MODE_PASSIVE: None, MODE_FREE: None}
# TXDROP and the TTL/VERSION lines arrived with the v9 firmware (ADR-0193).
TXDROP_FROM_PROTO = 9


class Issue(NamedTuple):
    """One problem found in one bundle. ``key`` is stable across runs (so it can
    be acknowledged): ``<check>:<session id>:<detail>``."""
    check: str
    severity: str
    key: str
    text: str


@dataclass(frozen=True)
class StreamFile:
    """A manifest stream as the shell found it on disk."""
    name: str
    path: str               # as written in the manifest
    resolved: Optional[str]  # where it was found (None = not found)
    size: Optional[int]      # bytes (None = not found)
    inside: bool             # the path names this bundle's folder
    relocated: bool = False  # found only by re-rooting an absolute path


@dataclass
class SegmentData:
    """One declared video segment as the shell found it (format 12+,
    docs/decisions/0314). ``missing`` names the declared files not on disk;
    ``sidecar_unreadable``: the sidecar is on disk but could not be read."""
    n: int
    sidecar_rows: Optional[int] = None
    sidecar_span_s: Optional[Tuple[float, float]] = None
    sidecar_unreadable: bool = False
    camera_stats: Optional[dict] = None
    missing: List[str] = field(default_factory=list)


@dataclass
class BundleInputs:
    """Everything the checks read, already loaded by the shell. Any of it may be
    missing (None / empty) for an old or damaged bundle."""
    folder_id: str
    manifest: Optional[dict] = None
    streams: List[StreamFile] = field(default_factory=list)
    trial_header: dict = field(default_factory=dict)
    trial_rows: List[dict] = field(default_factory=list)
    serial_header: Dict[str, str] = field(default_factory=dict)
    serial_rows: List[Tuple[int, str, str]] = field(default_factory=list)   # (line_no, wall_iso, fw_line)
    # The pre-ADR-0178 ``sensors_<id>.csv`` keeps only beams + central-port
    # lines, so cue / liveness checks can't run on it.
    serial_filtered: bool = False
    summary: Optional[dict] = None
    snapshot: Optional[dict] = None
    config_hashes: Dict[str, Optional[str]] = field(default_factory=dict)   # filename -> actual sha256
    sidecar_header: Dict[str, str] = field(default_factory=dict)
    sidecar_rows: Optional[int] = None
    sidecar_span_s: Optional[Tuple[float, float]] = None                   # first/last host_unix_s
    camera_stats: Optional[dict] = None
    animal_state: Optional[dict] = None
    firmware_proto: Optional[int] = None
    session_meta: Optional[dict] = None
    manual_pulse_rows: Optional[List[dict]] = None   # None = no manual-pulse file
    delivery_rows: Optional[List[dict]] = None       # None = no deliveries file
    # The ledger's own path when one exists, and why its strict read failed
    # ("" when it did not; docs/decisions/0313).
    delivery_path: Optional[str] = None
    delivery_problem: str = ""
    valve_liquids: Optional[str] = None  # config/valve_liquids.json text; None = no file
    settings_error: Optional[str] = None
    settings_unknown: bool = False  # no identifiable format (ADR-0288)
    plan: Optional[dict] = None  # verified prepared settings only (ADR-0292)
    # Why this folder is an unconfirmed Start ("" = it is not; ADR-0297).
    start_problem: str = ""
    # Format 12+ only (docs/decisions/0314): every declared video segment, and
    # the tracking file's row times (None = no tracking file was read).
    segments: List[SegmentData] = field(default_factory=list)
    tracking_times: Optional[List[float]] = None
    tracking_header: Dict[str, str] = field(default_factory=dict)

    @property
    def tags(self) -> SessionTags:
        """The session labels (docs/decisions/0244); a bundle without them is
        a Phase 3 task session."""
        return resolve_tags(self.manifest, self.session_meta)


@dataclass
class BundleAudit:
    session_id: str
    issues: List[Issue] = field(default_factory=list)
    not_checked: Dict[str, str] = field(default_factory=dict)              # check -> why
    t0_s: Optional[float] = None
    t_end_s: Optional[float] = None

    @property
    def status(self) -> str:
        """``errors`` / ``warnings`` / ``ok`` (notes don't count)."""
        sev = {i.severity for i in self.issues}
        return "errors" if ERROR in sev else "warnings" if WARNING in sev else "ok"

    def count(self, severity: str) -> int:
        return sum(1 for i in self.issues if i.severity == severity)


# ----------------------------------------------------------------- helpers

def _iso_s(v) -> Optional[float]:
    if not v:
        return None
    try:
        return _dt.datetime.fromisoformat(str(v)).timestamp()
    except ValueError:
        return None


def _int(v) -> Optional[int]:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _wall(stamp) -> Optional[float]:
    if isinstance(stamp, dict):
        w = stamp.get("wall")
        return float(w) if isinstance(w, (int, float)) else _iso_s(stamp.get("iso"))
    return None


def _fw(line: str) -> Tuple[Optional[int], str, List[str]]:
    """``"123,SOL,2,1,300"`` -> (123, "SOL", ["2", "1", "300"])."""
    parts = line.split(",")
    ms = _int(parts[0]) if parts else None
    return ms, (parts[1] if len(parts) > 1 else ""), parts[2:]


def _near(sorted_ms: Sequence[int], x: int, tol: int) -> bool:
    import bisect
    i = bisect.bisect_left(sorted_ms, x - tol)
    return i < len(sorted_ms) and sorted_ms[i] <= x + tol


def live_rows(rows: Sequence[dict]) -> List[dict]:
    """The latest attempt of each trial (re-run attempts are ``superseded=1``)."""
    return [r for r in rows if str(r.get("superseded", "")).strip() != "1"]


def played(rows: Sequence[dict]) -> List[dict]:
    """Live rows that were actually run (unplayed planned rows have no outcome)."""
    return [r for r in live_rows(rows) if str(r.get("outcome", "")).strip()]


def _issue(check: str, sev: str, sid: str, detail: str, text: str) -> Issue:
    return Issue(check, sev, f"{check}:{sid}:{detail}", text)


# ----------------------------------------------------------------- checks

def check_files(b: BundleInputs, sid: str) -> List[Issue]:
    out = []
    for s in b.streams:
        if s.resolved is None:
            out.append(_issue("files", ERROR, sid, f"missing:{s.name}",
                              f"stream {s.name} is missing ({s.path})"))
            continue
        if not s.inside:
            out.append(_issue("files", ERROR, sid, f"outside:{s.name}",
                              f"stream {s.name} points outside its bundle ({s.path})"))
        if s.name in MUST_HAVE_DATA and not s.size:
            out.append(_issue("files", ERROR, sid, f"empty:{s.name}", f"stream {s.name} is empty"))
    listed = {s.name for s in b.streams}
    if b.manifest is not None:
        mode = b.tags.session_mode
        task = TASK_STREAM_BY_MODE.get(mode, "phase3_task")
        if task and task not in listed:
            out.append(_issue("files", WARNING, sid, f"unlisted:{task}",
                              f"the manifest lists no task CSV ({task})"))
        if not listed & {"serial_full", "serial_sensors"}:
            out.append(_issue("files", WARNING, sid, "unlisted:serial",
                              "the manifest lists no serial capture"))
    return out


def _check_summary_settings(summary, sid, plan, vals):
    """Check duplicated settings only, not outcomes such as a cap firing."""
    if not isinstance(summary, dict):
        return []
    out = []

    def compare(section, data, expected):
        if data is None:
            return
        if not isinstance(data, dict):
            out.append(_issue("config", ERROR, sid, section, f"invalid summary {section}"))
            return
        for key, value in expected.items():
            if key in data and (data[key] != value or isinstance(data[key], bool) != isinstance(value, bool)):
                out.append(_issue("config", ERROR, sid, f"{section}:{key}",
                                  f"summary {section}.{key} differs from plan"))

    compare("session", summary, dict(session_id=sid, animal=plan["animal_inputs"]["id"],
                                     session_mode=plan["session_mode"], reward_liquid=vals["protocol.reward_liquid"]))
    daily = plan["animal_inputs"]["daily_water_ml"]
    compare("water_target", summary.get("water_target"),
            dict(daily_water_ml=None if daily is None else round(daily, 2)))
    if plan["session_mode"] == MODE_RULES:
        compare("session_limit", summary.get("session_limit"),
                {k: vals.get("session_limit." + k) for k in ("max_rewards", "max_minutes")})
    else:
        compare("session", summary, dict(reward_port=normalize_port(vals["reward.port"])))
        cap = {k: vals["session_cap." + k] for k in ("enabled", "max_minutes", "max_trials")}
        compare("session_cap", summary.get("session_cap"), cap)
        params = summary.get("task_params")
        seq = rows_to_nested(plan["settings"])["sequence"]
        compare("task_params", params, dict(generator=seq["generator"],
                                            block_size=seq["block_size"],
                                            max_same_run=seq["max_same_run"],
                                            max_alt_run=seq["max_alt_run"],
                                            debias_blocks=seq.get("debias_blocks"),
                                            alternation_blocks=seq.get("alternation_blocks"),
                                            require_up_stem=vals["cue.require_up_stem"],
                                            min_confidence=vals["cue.min_confidence"],
                                            reward_incorrect=vals["reward.reward_incorrect"],
                                            reward_pulse_ms=vals["reward.pulse_ms"],
                                            max_topups=vals["reward.max_topups"]))
        if isinstance(params, dict):
            compare("task_params.session_cap", params.get("session_cap"), cap)
    return out


def _check_initial_plan(b: BundleInputs, sid: str) -> List[Issue]:
    """Compare independent evidence, not the evolving trial rows. A probe
    can change even the *future* rows of the final table (ADR-0292)."""
    plan = b.plan
    if not plan:
        return []
    initial = plan["initial_schedule"]
    vals = {row["setting"]: row["value"] for row in plan["settings"]}
    out = _check_summary_settings(b.summary, sid, plan, vals)
    if initial is None:
        return out
    daily = plan["animal_inputs"]["daily_water_ml"]
    sources = {row["setting"]: row["source"] for row in plan["settings"]}
    mapping = dict(high_tone_is_left=vals["sequence.high_tone_is_left"],
                   high_tone_is_left_source=sources["sequence.high_tone_is_left"],
                   cue_stimulus=vals["cue.stimulus"])
    expected = dict(session_id=sid, animal=plan["animal_inputs"]["id"],
                    seed=initial["seed"], max_trials=len(initial["trials"]),
                    **mapping, reward_pulse_ms=vals["reward.pulse_ms"],
                    reward_incorrect=vals["reward.reward_incorrect"],
                    max_topups=vals["reward.max_topups"],
                    daily_water_ml="" if daily is None else f"{daily:g}",
                    reward_pulse_source=sources["reward.pulse_ms"],
                    session_cap_enabled=vals["session_cap.enabled"],
                    session_cap_trials=vals["session_cap.max_trials"],
                    session_cap_minutes=f"{vals['session_cap.max_minutes']:g}")
    levels = plan["levels"]
    if vals["cue.stimulus"] == "am_noise":
        mapping.update(am_fast_hz=vals["cue.am_fast_hz"], am_slow_hz=vals["cue.am_slow_hz"])
        expected.update(cue_am_fast_hz=format_rate(vals["cue.am_fast_hz"]),
                        cue_am_slow_hz=format_rate(vals["cue.am_slow_hz"]),
                        cue_am_gain_pct=levels["noise_gain_pct"])
    else:
        for pitch in ("high", "low"):
            hz = vals[f"sequence.{pitch}_tone_hz"]
            mapping[pitch + "_tone_hz"] = hz
            expected[pitch + "_tone_hz"] = hz
            expected[pitch + "_cmd_hz"] = levels[str(hz)]["commanded_hz"]
            expected[pitch + "_gain_pct"] = levels[str(hz)]["gain_pct"]
    if initial["probe_enabled"]:
        expected.update(probe_enabled=True, probe_block_len=vals["sequence.probe_blocks.block_len"],
                        probe_windows=",".join(f"{a}-{z}" for a, z in initial["probe_windows"]) or "none",
                        probe_start_trials=",".join(map(str, initial["probe_draws"])) or "none",
                        probe_start_rule="random_start")
    if b.trial_header:
        # Only compare the original prefix for a non-adaptive schedule.
        # Extensions add rows; repeats retain superseded attempts (ADR-0294).
        cfg = to_trial_config(rows_to_nested(plan["settings"]))
        for key in ("generator", "block_size", "max_same_run", "max_alt_run"):
            expected[key] = getattr(cfg, key)
        for key, block in (("debias_blocks", cfg.debias), ("alternation_blocks", cfg.alternation)):
            wanted = None if block is None else {k: str(v) for k, v in asdict(block).items()}
            if b.trial_header.get(key) != wanted:
                out.append(_issue("config", ERROR, sid, key, f"trial header {key} differs from plan"))
        if not initial["provisional"]:
            planned = initial["trials"]
            actual = live_rows(b.trial_rows)
            if len(actual) < len(planned) or any(
                    row.get(k) != str(v) for row, original in zip(actual, planned)
                    for k, v in original.items()):
                out.append(_issue("config", ERROR, sid, "schedule", "initial trials differ from plan"))
        out.extend(_issue("config", ERROR, sid, key, f"trial header {key} missing or differs from plan")
                   for key, value in expected.items() if b.trial_header.get(key) != str(value))
    else:
        out.append(_issue("config", ERROR, sid, "plan", "no trial header to verify the initial plan"))
    if not initial["probe_enabled"] and any(k.startswith("probe_") for k in b.trial_header):
        out.append(_issue("config", ERROR, sid, "probe", "trial header has a probe but plan is off"))
    if b.summary is not None:
        summary = b.summary if isinstance(b.summary, dict) else {}
        seed = summary.get("seed")
        if type(seed) is not int or seed != initial["seed"]:
            out.append(_issue("config", ERROR, sid, "summary:seed", "summary seed missing or differs from plan"))
        tones = summary.get("tones")
        if (not isinstance(tones, dict) or type(tones.get("high_tone_is_left")) is not bool
                or any(tones.get(key) != value for key, value in mapping.items())):
            out.append(_issue("config", ERROR, sid, "summary:tones", "summary cues missing or differ from plan"))
    return out


def check_config(b: BundleInputs, sid: str) -> List[Issue]:
    out = []
    if b.settings_error:
        out.append(_issue("config", ERROR, sid, "settings",
                          f"settings used are unknown: {b.settings_error}"))
    out += _check_initial_plan(b, sid)
    for f in (b.snapshot or {}).get("files", []):
        if not f.get("present") or not f.get("sha256"):
            continue
        name = f.get("filename") or f.get("name")
        actual = b.config_hashes.get(name)
        if actual is None:
            out.append(_issue("config", ERROR, sid, f"missing:{name}",
                              f"snapshotted config {name} is missing from config/"))
        elif actual != f["sha256"]:
            out.append(_issue("config", ERROR, sid, f"changed:{name}",
                              f"config/{name} no longer matches the SHA-256 recorded at Start "
                              "(edited or damaged after the session)"))
    return out


def check_identity(b: BundleInputs, sid: str) -> List[Issue]:
    out = []
    ids = {"manifest": (b.manifest or {}).get("session_id"),
           "trial CSV": b.trial_header.get("session_id"),
           "serial capture": b.serial_header.get("session_id"),
           "video sidecar": b.sidecar_header.get("session_id"),
           "animal state": (b.animal_state or {}).get("session_id")}
    for where, v in ids.items():
        if v and v != sid:
            out.append(_issue("identity", ERROR, sid, f"session_id:{where}",
                              f"{where} says session {v}, but the folder is {sid}"))
    animal = (b.manifest or {}).get("animal")
    others = {"trial CSV": b.trial_header.get("animal"),
              "animal state": (b.animal_state or {}).get("animal"),
              "video sidecar": b.sidecar_header.get("animal")}
    if others["video sidecar"] == SIDECAR_ANIMAL_PLACEHOLDER:
        del others["video sidecar"]
    for where, v in others.items():
        if animal and v and str(v) != str(animal):
            sev = WARNING if where == "video sidecar" else ERROR
            out.append(_issue("identity", sev, sid, f"animal:{where}",
                              f"{where} says animal {v!r}, the manifest says {animal!r}"))
    return out


# Pairs that must be in time order within a trial. Trial start vs cue onset is
# deliberately absent: July-August sessions stamped the start after the cue.
_TIME_ORDER = (("trial_start_iso", "trial_end_iso"),
               ("choice_cue_on_iso", "choice_time_iso"),
               ("choice_time_iso", "trial_end_iso"))


def carried_over(rows: Sequence[dict], t0_s: Optional[float]) -> List[dict]:
    """Trial rows (any attempt, played) that started before this recording did.

    When the operator stops and restarts the RECORDING mid-task, the task run and
    its trial CSV continue into the new bundle (ADR-0198), so the new bundle's CSV
    also holds the earlier trials; their serial lines and video frames are in the
    earlier bundle, and can't be checked against this one's."""
    if t0_s is None:
        return []
    return [r for r in rows if str(r.get("outcome", "")).strip()
            and (_iso_s(r.get("trial_start_iso")) or t0_s) < t0_s - PRE_START_SLACK_S]


def _check_lick_order(rows: Sequence[dict], sid: str) -> List[Issue]:
    """A collection lick cannot be received before the reward it collects
    (DC02-LICK-ORDER, ADR-0302). Every attempt is checked: a lick stamped earlier
    than its reward command is a wrong collection time, not a different choice."""
    out: List[Issue] = []
    for r in rows:
        lick, reward = _iso_s(r.get("lick_time_iso")), _iso_s(r.get("reward_cmd_iso"))
        if lick is not None and reward is not None and lick < reward:
            n, a = r.get("trial"), str(r.get("attempt", "")).strip() or "1"
            out.append(_issue("trials", ERROR, sid, f"lick_order:{n}:{a}",
                              f"trial {n} (attempt {a}): lick_time_iso is before "
                              "reward_cmd_iso, so it cannot be the collection of that reward"))
    return out


_SCORED = ("CORRECT", "INCORRECT")


def _check_interruptions(rows: Sequence[dict], sid: str) -> List[Issue]:
    """The proto-14 attempt-ending columns agree with each other and with the
    row's choice (ADR-0302). An older file has no such columns: nothing to check.
    An interruption never implies a wrong choice, and Stop is never a return."""
    out: List[Issue] = []
    for r in rows:
        ended = str(r.get("ended_by", "") or "").strip()
        iso = str(r.get("interrupt_iso", "") or "").strip()
        stage = str(r.get("interrupt_stage", "") or "").strip()
        cause = str(r.get("interrupt_cause", "") or "").strip()
        n, a = r.get("trial"), str(r.get("attempt", "")).strip() or "1"

        def bad(detail, text):
            out.append(_issue("trials", ERROR, sid, f"{detail}:{n}:{a}",
                              f"trial {n} (attempt {a}): {text}"))

        if ended not in ("", p3.ENDED_COMPLETED, p3.ENDED_INTERRUPTED):
            bad("ended_by", f"unknown ended_by {ended!r}")
            continue
        if ended != p3.ENDED_INTERRUPTED:
            if iso or stage or cause:
                bad("interrupt_without_end",
                    "interrupt_* cells are filled but ended_by is not 'interrupted'")
            continue
        if stage not in p3.INTERRUPT_STAGES:
            bad("interrupt_stage", f"unknown interrupt_stage {stage!r}")
        if cause not in p3.INTERRUPT_CAUSES:
            bad("interrupt_cause", f"unknown interrupt_cause {cause!r}")
        t_int = _iso_s(iso)
        if t_int is None:
            bad("interrupt_time", "interrupt_iso is missing or unreadable")
        start = _iso_s(r.get("trial_start_iso"))
        if t_int is not None and start is not None and t_int < start - 0.001:
            bad("interrupt_before_start", "interrupt_iso is before trial_start_iso")
        scored = str(r.get("outcome", "")).strip() in _SCORED
        if stage == p3.STAGE_BEFORE_CHOICE and scored:
            bad("stage_after_score", "interrupted before the choice, but a choice was scored")
        if stage in (p3.STAGE_RETURN, p3.STAGE_COLLECTION) and not scored:
            bad("stage_before_score", f"interrupted at {stage}, but no choice was scored")
        if (stage in (p3.STAGE_BEFORE_CHOICE, p3.STAGE_RETURN) and iso
                and str(r.get("trial_end_iso", "")).strip() == iso):
            bad("stop_as_return", "the interruption time is used as the trial end, "
                "i.e. as an observed return to the hub")
    return out


def check_trials(b: BundleInputs, sid: str, t_end_s: Optional[float],
                 carried: Sequence[dict] = ()) -> List[Issue]:
    out: List[Issue] = []
    live = live_rows(b.trial_rows)
    nums = [_int(r.get("trial")) for r in live]
    if any(n is None for n in nums):
        out.append(_issue("trials", ERROR, sid, "bad_number", "a trial row has no trial number"))
    nums_ok = [n for n in nums if n is not None]
    dup = sorted({n for n in nums_ok if nums_ok.count(n) > 1})
    if dup:
        out.append(_issue("trials", ERROR, sid, "duplicate",
                          f"trial numbers appear twice among live rows: {dup[:10]}"))
    if nums_ok and sorted(set(nums_ok)) != list(range(1, max(nums_ok) + 1)):
        missing = sorted(set(range(1, max(nums_ok) + 1)) - set(nums_ok))
        out.append(_issue("trials", ERROR, sid, "gap", f"trial numbers missing: {missing[:10]}"))
    live_nums = set(nums_ok)
    orphans = sorted({_int(r.get("trial")) for r in b.trial_rows
                      if str(r.get("superseded", "")).strip() == "1"} - live_nums - {None})
    if orphans:
        out.append(_issue("trials", ERROR, sid, "orphan_attempt",
                          f"re-run attempts with no live trial: {orphans[:10]}"))

    played_nums = [_int(r.get("trial")) for r in played(b.trial_rows)]
    unplayed = [_int(r.get("trial")) for r in live if not str(r.get("outcome", "")).strip()]
    if played_nums and unplayed:
        skipped = sorted(n for n in unplayed if n is not None and n < max(played_nums))
        if skipped:
            out.append(_issue("trials", WARNING, sid, "skipped",
                              f"trials never played although later ones were: {skipped[:10]}"))

    prev_end, prev_n = None, None
    for r in sorted(played(b.trial_rows), key=lambda r: _int(r.get("trial")) or 0):
        n = r.get("trial")
        for c1, c2 in _TIME_ORDER:
            t1, t2 = _iso_s(r.get(c1)), _iso_s(r.get(c2))
            if t1 is not None and t2 is not None and t2 < t1:
                out.append(_issue("trials", ERROR, sid, f"order:{n}",
                                  f"trial {n}: {c2} is before {c1}"))
                break
        start = _iso_s(r.get("trial_start_iso"))
        if prev_end is not None and start is not None and start < prev_end - 0.001:
            out.append(_issue("trials", ERROR, sid, f"overlap:{n}",
                              f"trial {n} starts before trial {prev_n} ended"))
        end = _iso_s(r.get("trial_end_iso"))
        if t_end_s is not None and end is not None and end > t_end_s + END_SLACK_S:
            out.append(_issue("trials", WARNING, sid, f"after_stop:{n}",
                              f"trial {n} ends {end - t_end_s:.0f} s after the session stopped"))
        prev_end, prev_n = (end if end is not None else prev_end), n
    out += _check_lick_order(b.trial_rows, sid)
    out += _check_interruptions(b.trial_rows, sid)
    if carried:
        nums = sorted({_int(r.get("trial")) for r in carried} - {None})
        out.append(_issue("trials", WARNING, sid, "carried_over",
                          f"{len(nums)} trial(s) (trials {nums[0]}-{nums[-1]}) ran before this "
                          "recording started: the recording was restarted mid-task, so their "
                          "serial log and video are in the previous bundle (ADR-0198)"))
    return out


def _serial_index(rows: Sequence[Tuple[int, str, str]]):
    by_type: Dict[str, List[Tuple[int, List[str]]]] = {}
    for _n, _wall_iso, line in rows:
        ms, typ, payload = _fw(line)
        if ms is not None:
            by_type.setdefault(typ, []).append((ms, payload))
    return by_type


def _task_pulses(rows: Iterable[dict]) -> Tuple[int, int]:
    """(rewarded trials, top-up pulses) over played rows, re-run attempts
    included: a superseded attempt's water was still delivered."""
    rows = [r for r in rows if str(r.get("outcome", "")).strip()]
    return (sum(1 for r in rows if str(r.get("rewarded", "")).strip() == "1"),
            sum(_int(r.get("topups")) or 0 for r in rows))


def check_rewards(b: BundleInputs, sid: str, idx,
                  carried: Sequence[dict] = ()) -> Tuple[List[Issue], Optional[str]]:
    """Every valve pulse goes through the host (task rewards, top-ups and the
    operator's Solenoid-test button alike), so the serial ``REWARD`` count must
    equal the task pulses + the summary's hand-given pulses, exactly."""
    out: List[Issue] = []
    reward_ms = sorted(ms for ms, _p in idx.get("REWARD", []))
    if b.tags.session_mode == MODE_RULES:
        return check_rules_rewards(b, sid, reward_ms)
    if b.tags.session_mode == MODE_FREE:
        return check_free_rewards(b, sid, reward_ms)
    carried_ids = {id(r) for r in carried}
    here = [r for r in b.trial_rows if id(r) not in carried_ids]
    for r in played(here) + [r for r in here if str(r.get("superseded", "")).strip() == "1"]:
        if str(r.get("rewarded", "")).strip() != "1":
            continue
        x = _int(r.get("reward_cmd_fw_ms"))
        if x is not None and not _near(reward_ms, x, FW_MATCH_TOL_MS):
            out.append(_issue("rewards", ERROR, sid, f"no_pulse:{r.get('trial')}",
                              f"trial {r.get('trial')} is rewarded but the capture has no reward "
                              f"pulse at firmware ms {x}"))
    rewarded, topups = _task_pulses(b.trial_rows)
    summ = b.summary or {}
    est = (summ.get("estimated_water") or {}).get("pulses")
    manual = (summ.get("manual_water") or {}).get("pulses")
    if isinstance(est, int) and est != rewarded + topups:
        out.append(_issue("rewards", ERROR, sid, "summary_vs_trials",
                          f"summary counts {est} task pulses, the trial CSV {rewarded} rewarded "
                          f"+ {topups} top-ups = {rewarded + topups}"))
    if not isinstance(manual, int):
        return out, ("no summary: hand-given pulses unknown, per-trial pulses checked only"
                     if b.summary is None else "summary predates manual_water (ADR-0078)")
    schema = _int(summ.get("schema_version")) or 0
    if schema < MANUAL_OPERATOR_ONLY_FROM:
        expect, how = manual, f"the summary's {manual} (all pulses, pre-ADR-0084 meaning)"
    else:
        r_here, t_here = _task_pulses(here)
        expect = r_here + t_here + manual
        how = f"{r_here} rewarded + {t_here} top-ups + {manual} hand-given = {expect}"
    if not _pulses_fit(b, len(reward_ms), expect):
        out.append(_issue("rewards", ERROR, sid, "serial_vs_expected",
                          f"the capture has {len(reward_ms)} reward pulses; expected "
                          f"{how}{_uncertain_text(b)}"))
    return out, None


def _uncertain_r2(b: BundleInputs) -> int:
    """R2 commands whose write failed part-way: each may or may not have
    produced a ``REWARD`` pulse (docs/decisions/0307)."""
    return sum(1 for r in b.delivery_rows or ()
               if str(r.get("sol", "")).strip() == "1"
               and str(r.get("outcome", "")).strip() == "uncertain")


def _pulses_fit(b: BundleInputs, got: int, expect: int) -> bool:
    return expect <= got <= expect + _uncertain_r2(b)


def _uncertain_text(b: BundleInputs) -> str:
    n = _uncertain_r2(b)
    return f" (+ up to {n} uncertain write{'s' if n != 1 else ''})" if n else ""


def check_rules_rewards(b: BundleInputs, sid: str, reward_ms: Sequence[int]
                        ) -> Tuple[List[Issue], Optional[str]]:
    """A Rules Shaping session has no trial rows: its rule-fired pulses are
    counted in the summary's ``estimated_water`` (docs/decisions/0244), so the
    serial ``REWARD`` count must equal those + the hand-given pulses."""
    summ = b.summary or {}
    est = (summ.get("estimated_water") or {}).get("pulses")
    manual = (summ.get("manual_water") or {}).get("pulses")
    if not isinstance(est, int) or not isinstance(manual, int):
        return [], "no Rules task / hand-given pulse counts in the summary"
    expect = est + manual
    if not _pulses_fit(b, len(reward_ms), expect):
        return [_issue("rewards", ERROR, sid, "serial_vs_expected",
                       f"the capture has {len(reward_ms)} reward pulses; expected "
                       f"{est} rule-fired + {manual} hand-given = {expect}"
                       f"{_uncertain_text(b)}")], None
    return [], None


def check_free_rewards(b: BundleInputs, sid: str, reward_ms: Sequence[int]
                       ) -> Tuple[List[Issue], Optional[str]]:
    """A Free Recording runs no task (docs/decisions/0284), so every serial
    ``REWARD`` pulse is a hand-given one counted in the summary."""
    manual = ((b.summary or {}).get("manual_water") or {}).get("pulses")
    if not isinstance(manual, int):
        return [], "no hand-given pulse count in the summary"
    if not _pulses_fit(b, len(reward_ms), manual):
        return [_issue("rewards", ERROR, sid, "serial_vs_expected",
                       f"the capture has {len(reward_ms)} reward pulses; expected "
                       f"{manual} hand-given{_uncertain_text(b)} "
                       "(a Free Recording runs no task)")], None
    return [], None


def check_manual_pulses(b: BundleInputs, sid: str) -> Tuple[List[Issue], Optional[str]]:
    """The manual-pulse file's ``counted`` rows and the summary's
    ``manual_water`` come from the same button press (docs/decisions/0257), so
    they must agree exactly."""
    if b.manual_pulse_rows is None:
        return [], "no manual-pulse file (format < 9, ADR-0257)"
    manual = ((b.summary or {}).get("manual_water") or {}).get("pulses")
    if not isinstance(manual, int):
        return [], "no summary manual_water count"
    if (_int((b.summary or {}).get("schema_version")) or 0) < MANUAL_OPERATOR_ONLY_FROM:
        return [], "summary manual_water counts every pulse (pre-ADR-0084)"
    counted = sum(1 for r in b.manual_pulse_rows
                  if str(r.get("counted", "")).strip() == "1")
    if counted != manual:
        return [_issue("manual", ERROR, sid, "file_vs_summary",
                       f"the manual-pulse file has {counted} counted presses, the "
                       f"summary's manual_water {manual}")], None
    return [], None


def check_deliveries(b: BundleInputs, sid: str, idx, carried: Sequence[dict] = ()
                     ) -> Tuple[List[Issue], Optional[str]]:
    """The delivery ledger agrees with the files built from the same sends
    (docs/decisions/0307): its sent R2 presses are the summary's
    ``manual_water``, every manual-pulse row is one of its manual rows, each
    echo it credited is in the serial capture, and each prime's
    ``reward_cmd_fw_ms`` is the echo it credited to a task command."""
    out: List[Issue] = []
    found = delivery_check.problems(
        b.summary or {}, b.delivery_path,
        None if b.delivery_problem else b.delivery_rows, b.delivery_problem)
    if found:
        out.append(_issue("deliveries", ERROR, sid, "delivery_record",
                          "the deliveries file may be missing deliveries ("
                          + ", ".join(found) + "); the day's supplement "
                          "estimate is withheld (ADR-0313)"))
    rows = b.delivery_rows
    if rows is None:
        if out:
            return out, None
        return [], "no deliveries file (format < 11, ADR-0307)"

    def cell(r, k):
        return str(r.get(k, "")).strip()

    manual = ((b.summary or {}).get("manual_water") or {}).get("pulses")
    sent_r2 = sum(1 for r in rows if cell(r, "source") == "manual"
                  and cell(r, "sol") == "1" and cell(r, "outcome") == "sent")
    if isinstance(manual, int) and sent_r2 != manual:
        out.append(_issue("deliveries", ERROR, sid, "manual_vs_summary",
                          f"the deliveries file has {sent_r2} sent R2 presses, the "
                          f"summary's manual_water {manual}"))
    by_id = {cell(r, "delivery"): r for r in rows}
    for p in b.manual_pulse_rows or ():
        ref = cell(p, "delivery")
        r = by_id.get(ref)
        if not ref or r is None or cell(r, "source") != "manual" or any(
                cell(r, k) != cell(p, k) for k in ("port", "sol", "pulse_ms", "outcome")):
            out.append(_issue("deliveries", ERROR, sid, f"press:{cell(p, 'press')}",
                              f"manual press {cell(p, 'press')} has no matching manual "
                              f"row in the deliveries file (delivery '{ref}')"))
    if b.serial_rows and not b.serial_filtered:
        echoes = {(p[0].strip(), p[1].strip(), ms) for ms, p in idx.get("SOL", [])
                  if len(p) >= 2}
        echoes |= {(p[0].strip(), "1", ms) for ms, p in idx.get("REWARD", [])
                   if len(p) >= 2 and p[1].strip() == "MANUAL"}
        for r in rows:
            fw = _int(r.get("fw_ms"))
            if cell(r, "ack") == "acknowledged" and \
                    (cell(r, "port"), cell(r, "sol"), fw) not in echoes:
                out.append(_issue("deliveries", ERROR, sid,
                                  f"ack:{cell(r, 'delivery')}",
                                  f"delivery {cell(r, 'delivery')} is acknowledged at "
                                  f"firmware ms {cell(r, 'fw_ms')}, which is not a valve "
                                  "echo in the capture"))
    task_acks = {_int(r.get("fw_ms")) for r in rows
                 if cell(r, "source") == "task" and cell(r, "ack") == "acknowledged"}
    carried_ids = {id(r) for r in carried}
    for t in b.trial_rows:
        x = _int(t.get("reward_cmd_fw_ms"))
        if x is not None and x not in task_acks and id(t) not in carried_ids:
            out.append(_issue("deliveries", ERROR, sid, f"prime:{t.get('trial')}",
                              f"trial {t.get('trial')} has reward_cmd_fw_ms {x}, which the "
                              "deliveries file credits to no task command"))
    out.extend(_check_ledger_totals(b, sid, rows))
    return out, None


def _check_ledger_totals(b: BundleInputs, sid: str, rows: List[dict]) -> List[Issue]:
    """The summary's water and Rules limit count are the ledger's
    (docs/decisions/0309): task and manual ``ul`` equal its supported volume
    (within the CSV's 0.1 uL rounding per row) and ``session_limit.rewards``
    its center-R2 reward events."""
    summ = b.summary or {}
    acc = reward_accounting.account(rows)
    out: List[Issue] = []
    for key, totals, label in (("estimated_water", acc.task, "task"),
                               ("manual_water", acc.manual, "manual")):
        ul = (summ.get(key) or {}).get("ul")
        if not isinstance(ul, (int, float)) or isinstance(ul, bool):
            continue
        slack = 0.05 * totals.supported + 0.1
        if abs(float(ul) - totals.supported_ul) > slack:
            out.append(_issue("deliveries", ERROR, sid, f"{label}_ul",
                              f"the summary's {key} is {float(ul):.1f} uL, the deliveries "
                              f"file's supported {label} volume {totals.supported_ul:.1f} uL"))
    limit = summ.get("session_limit")
    if b.tags.session_mode == MODE_RULES and isinstance(limit, dict):
        counted = _int(limit.get("rewards"))
        events = shaping_limit.events_in_rows(rows)
        if counted is not None and counted != events:
            out.append(_issue("deliveries", ERROR, sid, "limit_events",
                              f"the summary's session limit counted {counted} rewards, the "
                              f"deliveries file has {events} sent center-R2 reward events"))
    return out


def check_valve_liquids(b: BundleInputs, sid: str) -> Tuple[List[Issue], Optional[str]]:
    """The valve grid frozen at Start agrees with the prepared plan: each
    port's R2 is the plan's ``loaded`` liquid, every task valve holds the
    procedure's liquid, and a Free Recording has no task valve
    (docs/decisions/0306)."""
    if b.valve_liquids is None:
        return [], "no valve declarations (format < 10, ADR-0306)"
    try:
        grid, task_ports = valve_liquids.parse(b.valve_liquids)
    except (ValueError, TypeError, AttributeError) as exc:
        return [_issue("valves", ERROR, sid, "unreadable",
                       f"config/valve_liquids.json is unreadable: {exc}")], None
    out = []
    if b.tags.session_mode == MODE_FREE and task_ports:
        out.append(_issue("valves", ERROR, sid, "free_task_valve",
                          "a Free Recording lists a task reward valve"))
    plan = b.plan
    if not plan:
        return out, None
    try:
        planned = valve_liquids.ValveLiquids.from_loaded(plan.get("loaded") or {})
    except (ValueError, TypeError, IndexError) as exc:
        return out + [_issue("valves", ERROR, sid, "plan_loaded",
                             f"the plan's loaded liquids are unreadable: {exc}")], None
    for port in valve_liquids.PORTS:
        if grid.get(port, TASK_VALVE) != planned.get(port, TASK_VALVE):
            out.append(_issue("valves", ERROR, sid, f"loaded:{port}",
                              f"{port} {TASK_VALVE} differs between valve_liquids.json "
                              "and the prepared plan"))
    vals = {row["setting"]: row["value"] for row in plan.get("settings") or ()}
    liquid = vals.get("protocol.reward_liquid")
    for port in task_ports:
        if grid.get(port, TASK_VALVE) != liquid:
            out.append(_issue("valves", ERROR, sid, f"task:{port}",
                              f"the task rewards from {port} {TASK_VALVE}, which does not "
                              f"hold the procedure's {liquid}"))
    return out, None


def check_session_mode(b: BundleInputs, sid: str) -> List[Issue]:
    """An unknown ``session_mode`` label is reported; the bundle is then checked
    like a Phase 3 session (docs/decisions/0244)."""
    mode = b.tags.session_mode
    if mode in SESSION_MODES:
        return []
    return [_issue("identity", WARNING, sid, "session_mode",
                   f"unknown session_mode {mode!r}: checked as a Phase 3 session")]


def check_stamps(b: BundleInputs, sid: str, idx, check: str, column: str,
                 typ: str, want: Optional[Tuple[str, ...]] = None,
                 carried: Sequence[dict] = ()) -> List[Issue]:
    """Each played trial's ``column`` stamp must be a ``typ`` line in the capture
    (optionally with a payload prefix ``want``, e.g. ("ON", "CHOICE"))."""
    lines = [ms for ms, p in idx.get(typ, []) if want is None or tuple(p[:len(want)]) == want]
    lines.sort()
    bad = []
    carried_ids = {id(r) for r in carried}
    for r in played([r for r in b.trial_rows if id(r) not in carried_ids]):
        x = _int(r.get(column))
        if x is not None and not _near(lines, x, FW_MATCH_TOL_MS):
            bad.append(r.get("trial"))
    if not bad:
        return []
    return [_issue(check, ERROR, sid, column,
                   f"{len(bad)} trial(s) have a {column} with no matching {typ} line "
                   f"in the capture (trials {bad[:10]})")]


def check_serial(b: BundleInputs, sid: str, idx) -> Tuple[List[Issue], Dict[str, str]]:
    out: List[Issue] = []
    skipped: Dict[str, str] = {}
    drops = [_int(p[0]) for _ms, p in idx.get("TXDROP", []) if p]
    drops = [d for d in drops if d is not None]
    if drops:
        # The count is cumulative since the board booted, so only a rise during
        # the session means lines are missing from THIS capture.
        rose = max(drops) - drops[0]
        if rose > 0:
            out.append(_issue("serial", ERROR, sid, "txdrop",
                              f"the firmware dropped {rose} serial line(s) during this session "
                              f"(TXDROP {drops[0]} -> {max(drops)}): some beam/lick/event lines "
                              "are missing from the capture"))
        elif drops[0] > 0:
            out.append(_issue("serial", NOTE, sid, "txdrop_before",
                              f"TXDROP was already {drops[0]} at the first STATUS (lines dropped "
                              "before this session or before its first probe)"))
    elif (b.firmware_proto or 0) >= TXDROP_FROM_PROTO:
        out.append(_issue("serial", WARNING, sid, "no_txdrop",
                          "firmware v9+ but no TXDROP line: the dropped-line count is unknown"))
    else:
        skipped["serial.txdrop"] = f"firmware v{b.firmware_proto or '?'} predates TXDROP (v9)"

    if b.serial_filtered:
        skipped["serial.silence"] = "filtered sensor capture (pre-ADR-0178) has no probe replies"
    else:
        walls = [t for t in (_iso_s(w) for _n, w, _line in b.serial_rows) if t is not None]
        gaps = [c - a for a, c in zip(walls, walls[1:]) if c - a > LINK_SILENCE_S]
        if gaps:
            out.append(_issue("serial", WARNING, sid, "silence",
                              f"{len(gaps)} gap(s) of more than {LINK_SILENCE_S:.0f} s with no "
                              f"serial line at all (longest {max(gaps):.0f} s); the liveness "
                              "probe should answer within 25 s, so the link stopped answering"))

    last, jumps = None, 0
    for _n, _w, line in b.serial_rows:
        ms = _fw(line)[0]
        if ms is None:
            continue
        if last is not None and ms < last - FW_BACKWARDS_MS:
            jumps += 1
        last = ms
    resets = len((b.manifest or {}).get("firmware_resets") or [])
    if jumps and jumps != resets:
        out.append(_issue("serial", WARNING, sid, "clock_jump",
                          f"the firmware clock ran backwards {jumps} time(s) (a board reset?); "
                          f"the manifest records {resets} reset(s)"))
    return out, skipped


def check_summary(b: BundleInputs, sid: str) -> List[Issue]:
    cued = (b.summary or {}).get("cued_task") or {}
    rows = played(b.trial_rows)
    got = {"completed": sum(1 for r in rows if r.get("outcome") in ("CORRECT", "INCORRECT")),
           "correct": sum(1 for r in rows if r.get("outcome") == "CORRECT")}
    out = []
    for k, v in got.items():
        s = cued.get(k)
        if isinstance(s, int) and s != v:
            out.append(_issue("summary", ERROR, sid, k,
                              f"summary says {k} = {s}, the trial CSV has {v}"))
    return out


def _frame_issues(stats: Optional[dict], rows: Optional[int], sid: str,
                  tag: str = "", what: str = "the camera") -> List[Issue]:
    """Saved frames vs sidecar rows, and frames the camera lost."""
    out = []
    c = (stats or {}).get("counters_this_recording") or (stats or {}).get("counters") or {}
    saved = c.get("saved")
    if isinstance(saved, int) and rows is not None and saved != rows:
        out.append(_issue("video", ERROR, sid, "sidecar_rows" + tag,
                          f"{what} saved {saved} frames but the sidecar lists {rows}"))
    lost = sum(c.get(k) or 0 for k in ("src_drops", "incomplete", "queue_drops"))
    grabbed = c.get("grabbed")
    if lost and isinstance(grabbed, int) and grabbed:
        frac = lost / (grabbed + (c.get("src_drops") or 0))
        out.append(_issue("video", WARNING if frac >= LOST_FRAMES_WARN else NOTE, sid, "lost_frames" + tag,
                          f"{lost} frames lost by {what} ({frac:.2%}: "
                          + ", ".join(f"{k} {c.get(k) or 0}" for k in ("src_drops", "incomplete", "queue_drops"))
                          + ")"))
    return out


# What a gap between video segments means, by the reason recorded at its edge:
# the next segment's started_by for the gap before the first segment, else the
# previous segment's ended_by (blank = nothing recorded why).
_GAP_TEXT = {
    "operator": "video was off by choice",
    "lost": "video was lost",
    "start": "no video although it was requested at Start",
    "stop": "no video: the last segment ended before Stop",
    "recovery": "no video before the recovered segment",
    "unknown": "no video, and nothing recorded why",
}


def _segment_cover(d: SegmentData, seg, sid: str) -> List[Issue]:
    """The frames a segment's sidecar holds against the bounds the manifest
    declares for it: none is an error, a start or end short by more than
    VIDEO_COVER_SLACK_S a warning, so the gap check (which uses the declared
    bounds) cannot hide missing video (ADR-0321)."""
    if d.sidecar_unreadable:
        return [_issue("video", ERROR, sid, f"unreadable:{seg.n}",
                       f"video segment {seg.n}'s sidecar could not be read")]
    if d.sidecar_rows is None:
        return []          # missing: reported with the files
    if d.sidecar_rows == 0 or d.sidecar_span_s is None:
        return [_issue("video", ERROR, sid, f"empty:{seg.n}",
                       f"video segment {seg.n}'s sidecar lists no saved frames")]
    first, last = d.sidecar_span_s
    late = first - seg.start_s if seg.start_s is not None else 0.0
    early = seg.end_s - last if seg.end_s is not None else 0.0
    parts = []
    if late > VIDEO_COVER_SLACK_S:
        parts.append(f"its first frame is {late:.0f} s after the segment start")
    if early > VIDEO_COVER_SLACK_S:
        parts.append(f"its last frame is {early:.0f} s before the segment end")
    if not parts:
        return []
    return [_issue("video", WARNING, sid, f"short:{seg.n}",
                   f"video segment {seg.n} is shorter than recorded: "
                   + "; ".join(parts))]


def _check_segments(b: BundleInputs, sid: str, layout, t0_s, t_end_s) -> List[Issue]:
    """Format 12+: each declared segment's files and frames, then each gap in
    coverage with its reason (docs/decisions/0314)."""
    out = []
    if layout.problem:
        return [_issue("video", ERROR, sid, "layout",
                       f"the manifest's video block is unreadable: {layout.problem}")]
    if not layout.segments:
        if layout.requested:
            return [_issue("video", ERROR, sid, "none",
                           "video was requested but no segment was saved")]
        return [_issue("video", NOTE, sid, "off", "video was off for the whole session")]
    data = {d.n: d for d in b.segments}
    listed = {s.path.replace("\\", "/") for s in b.streams}
    spans = []
    for seg in layout.segments:
        d = data.get(seg.n) or SegmentData(seg.n)
        for key in d.missing:
            if (getattr(seg, key, None) or "").replace("\\", "/") not in listed:
                out.append(_issue("files", ERROR, sid, f"missing:segment{seg.n}:{key}",
                                  f"video segment {seg.n}'s {key} file is missing"))
        out += _frame_issues(d.camera_stats, d.sidecar_rows, sid, f":{seg.n}",
                             f"video segment {seg.n}")
        if not seg.ended_by:
            out.append(_issue("video", WARNING, sid, f"unclosed:{seg.n}",
                              f"video segment {seg.n} has no recorded end: it may "
                              "not have closed cleanly"))
        if seg.close_incomplete:
            out.append(_issue("video", ERROR, sid, f"close_incomplete:{seg.n}",
                              f"video segment {seg.n}'s files did not close "
                              "cleanly (still closing, or a final write or "
                              "close failed): they may be incomplete"))
        out += _segment_cover(d, seg, sid)
        span = d.sidecar_span_s or (None, None)
        spans.append((seg.start_s if seg.start_s is not None else span[0],
                      seg.end_s if seg.end_s is not None else span[1]))
    edges = [(t0_s, layout.segments[0].started_by or "unknown")]
    for k, seg in enumerate(layout.segments):
        edges.append((spans[k][0], None))
        edges.append((spans[k][1], seg.ended_by or "unknown"))
    edges.append((t_end_s, None))
    # Pairs (gap start, its reason) .. (gap end): before, between and after.
    for k in range(0, len(edges), 2):
        (a, reason), (z, _) = edges[k], edges[k + 1]
        if a is None or z is None or z - a <= VIDEO_COVER_SLACK_S:
            continue
        sev = NOTE if reason == "operator" else WARNING
        out.append(_issue("video", sev, sid, f"gap:{k // 2}:{reason}",
                          f"{_GAP_TEXT.get(reason, _GAP_TEXT['unknown'])} from "
                          f"{a - t0_s:.0f} s to {z - t0_s:.0f} s after Start"
                          if t0_s is not None else _GAP_TEXT.get(reason, "")))
    return out


def check_tracking(b: BundleInputs, sid: str, layout, t0_s, t_end_s) -> List[Issue]:
    """Format 12+: the tracking file exists and covers Start..Stop. Older
    bundles have no tracking file by design, so nothing is checked."""
    if not layout.declared:
        return []
    if layout.tracking is None:
        return [_issue("tracking", ERROR, sid, "missing",
                       "the manifest lists no tracking file")]
    if b.tracking_times is None:
        return []          # listed but not found: check_files reports it
    # Tracking is the operator's switch; off at Start explains the stretch
    # before it was turned on (docs/decisions/0315).
    off_at_start = b.tracking_header.get("tracking_on_at_start") == "no"
    if not b.tracking_times:
        if off_at_start:
            return [_issue("tracking", NOTE, sid, "off",
                           "tracking was off at Start and never ran")]
        return [_issue("tracking", ERROR, sid, "empty", "the tracking file has no readable rows")]
    if t0_s is None:
        return []
    return [_issue("tracking", NOTE if off_at_start and a == t0_s else WARNING, sid,
                   f"gap:{a - t0_s:.0f}",
                   f"no tracking from {a - t0_s:.0f} s to {z - t0_s:.0f} s after Start"
                   + (" (tracking was off at Start)" if off_at_start and a == t0_s else ""))
            for a, z in recording_layout.gaps(b.tracking_times, t0_s, t_end_s, TRACKING_GAP_S)]


def check_video(b: BundleInputs, sid: str, t0_s, t_end_s) -> Tuple[List[Issue], Optional[str]]:
    layout = recording_layout.from_manifest(b.manifest)
    if layout.declared:
        return _check_segments(b, sid, layout, t0_s, t_end_s), None
    if b.sidecar_rows is None and b.camera_stats is None:
        return [], "no video sidecar / camera stats"
    out = _frame_issues(b.camera_stats, b.sidecar_rows, sid)
    if b.sidecar_span_s and t0_s is not None:
        first, last = b.sidecar_span_s
        if first > t0_s + VIDEO_COVER_SLACK_S:
            out.append(_issue("video", WARNING, sid, "starts_late",
                              f"the video starts {first - t0_s:.0f} s after the session"))
        if t_end_s is not None and last < t_end_s - VIDEO_COVER_SLACK_S:
            out.append(_issue("video", WARNING, sid, "ends_early",
                              f"the video ends {t_end_s - last:.0f} s before the session"))
    return out, None


# ----------------------------------------------------------------- entry points

def audit_bundle(b: BundleInputs) -> BundleAudit:
    """Run every check on one bundle."""
    sid = b.folder_id
    t0_s = _wall((b.manifest or {}).get("t0"))
    t_end_s = _wall((b.manifest or {}).get("t_end"))
    res = BundleAudit(sid, t0_s=t0_s, t_end_s=t_end_s)
    if b.start_problem:
        res.issues.append(_issue("files", ERROR, sid, "start_not_confirmed",
                                 f"not a session: {b.start_problem} (preserved evidence "
                                 "of a failed Start; docs/decisions/0297)"))
    if b.manifest is None:
        res.issues.append(_issue("files", ERROR, sid, "manifest", "no readable session manifest"))
    res.issues += check_files(b, sid)
    res.issues += check_config(b, sid)
    if b.snapshot is None:
        res.not_checked["config"] = "no config snapshot index"
    if b.settings_unknown:
        res.not_checked["settings"] = "no identifiable record of settings used"
    res.issues += check_identity(b, sid)
    res.issues += check_session_mode(b, sid)
    if b.sidecar_header.get("animal") == SIDECAR_ANIMAL_PLACEHOLDER:
        res.not_checked["identity.sidecar_animal"] = "the video sidecar has the placeholder 'animal'"
    carried = carried_over(b.trial_rows, t0_s)
    if b.trial_rows:
        res.issues += check_trials(b, sid, t_end_s, carried)
    else:
        res.not_checked["trials"] = "no trial CSV rows"
    idx = _serial_index(b.serial_rows)
    if b.serial_rows:
        issues, why = check_rewards(b, sid, idx, carried)
        res.issues += issues
        if why:
            res.not_checked["rewards"] = why
        if b.serial_filtered:
            res.not_checked["cues"] = "filtered sensor capture (pre-ADR-0178) has no CUE lines"
        else:
            res.issues += check_stamps(b, sid, idx, "cues", "choice_cue_on_fw_ms", "CUE",
                                       ("ON", "CHOICE"), carried)
        res.issues += check_stamps(b, sid, idx, "licks", "lick_fw_ms", "L", carried=carried)
        issues, skipped = check_serial(b, sid, idx)
        res.issues += issues
        res.not_checked.update(skipped)
    else:
        for c in ("rewards", "cues", "licks", "serial"):
            res.not_checked[c] = "no serial capture"
    issues, why = check_manual_pulses(b, sid)
    res.issues += issues
    if why:
        res.not_checked["manual"] = why
    issues, why = check_deliveries(b, sid, idx, carried)
    res.issues += issues
    if why:
        res.not_checked["deliveries"] = why
    issues, why = check_valve_liquids(b, sid)
    res.issues += issues
    if why:
        res.not_checked["valves"] = why
    if b.summary is not None and b.trial_rows:
        res.issues += check_summary(b, sid)
    else:
        res.not_checked["summary"] = "no summary or no trial rows"
    issues, why = check_video(b, sid, t0_s, t_end_s)
    res.issues += issues
    if why:
        res.not_checked["video"] = why
    res.issues += check_tracking(b, sid, recording_layout.from_manifest(b.manifest),
                                 t0_s, t_end_s)
    return res


def audit_across(audits: Iterable[BundleAudit]) -> List[Issue]:
    """Checks between bundles: two sessions whose Start..Stop overlap (one rig
    runs one session at a time, so an overlap means misrouted or duplicated data)."""
    spans = sorted((a.t0_s, a.t_end_s, a.session_id) for a in audits
                   if a.t0_s is not None and a.t_end_s is not None)
    out = []
    for (s1, e1, id1), (s2, e2, id2) in zip(spans, spans[1:]):
        if s2 < e1:
            out.append(Issue("across", ERROR, f"across:{id1}:{id2}",
                             f"{id1} and {id2} overlap in time by {e1 - s2:.0f} s "
                             "(one rig runs one session at a time)"))
    return out


def rebase_stream(path: str, bundle_dir: str, session_id: str) -> Tuple[str, bool]:
    """Where a manifest stream path should be for this bundle, and whether it
    names this bundle at all. From manifest schema 6 the paths are relative to
    the bundle (docs/decisions/0249) and are simply joined on. Older manifests
    store absolute rig-PC paths, so a moved bundle still lists its old location:
    the part after the ``<session id>`` folder is re-rooted onto ``bundle_dir``.
    A Windows drive path (``C:\\...``) counts as absolute on any OS."""
    if not (os.path.isabs(path) or path[1:3] in (":\\", ":/")):
        return os.path.join(bundle_dir, path), True
    parts = path.replace("\\", "/").split("/")
    if session_id not in parts:
        return path, False
    last = len(parts) - 1 - parts[::-1].index(session_id)
    return os.path.join(bundle_dir, *parts[last + 1:]), True
