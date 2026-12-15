"""
session_start.py - what Session Start needs in each session mode (pure core).

The Session panel records two kinds of task session (docs/decisions/0245) and
a recording with no task (docs/decisions/0284):

- **Phase 3 Cued** (``session_mode="phase3"``): the cued task. Start is refused
  until Phase 3 is armed, so a recording never starts without the task running
  (docs/decisions/0060).
- **Rules Shaping** (``session_mode="rules"``): the Phase 1 / 2a / 2b reward
  rules. Phase 3 is not needed. The rules only give reward while the firmware
  is in Free Roam, so Start is refused in any other mode - and when the mode is
  not known yet, because the window only learns it from a ``MODE`` line.
- **Free Recording** (``session_mode="free"``): camera, serial and settings,
  no rules and no Phase 3; water only by hand. Also refused outside Free Roam:
  the firmware's own Full task would give reward no session file counts.

A Phase 3 session is also refused when the Phase 3 run it would take over was
armed for another rat than the one in the Animal ID box (docs/decisions/0261),
or when the roster or the reward calibration changed since it was armed
(docs/decisions/0248), or when an earlier session already recorded that run
and Arm was not unticked and re-ticked since (docs/decisions/0285). A Rules session is refused when the rules were armed -
and their reward sized - for another rat, or when the roster or the reward
calibration changed since (docs/decisions/0263). Each of these pairs is one
check with each tab's own wording (docs/decisions/0264).

This module decides those questions - "may this session start?" and "what
is a Rules session's stage called?" - with no Tk and no file access, so the
answers are testable from plain values. The Tk shell (``session_controller``)
gathers the inputs, shows the refusal, and does everything else.

Pure stdlib; headless tests: python -m unittest tests.test_session_start
"""

from __future__ import annotations

from typing import Callable, List, NamedTuple, Optional, Sequence

from tmaze.core.protocol import sanitize_animal_id
from tmaze.core.reward import reward_volume
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES

# The firmware MODE tokens that mean Free Roam. This is the one list: Session
# Start reads it here, and the Rules and Phase 3 tabs ask it through
# is_free_roam, via core/task_gate.py, for their reward gates
# (docs/decisions/0264). The firmware in this repository reports
# FREEROAM; FREE is accepted as well and is not reported by it.
FREEROAM_TOKENS = ("FREEROAM", "FREE")

# The stage of a Rules session whose rules.json has no profiles to name it.
RULES_STAGE_FALLBACK = "rules"
# The stage a Free Recording records (docs/decisions/0284).
FREE_STAGE = "Free"
# A profile label reads "<stage> - <what it does>"; the stage is the front part.
_LABEL_SEPARATOR = " - "
# The modes the Phase 3 checks leave alone; any other mode is checked as Phase 3.
_NOT_PHASE3 = (MODE_RULES, MODE_FREE)


class Refusal(NamedTuple):
    """Why Start was refused: the short status-line text, and the title and
    body of the message shown to the operator."""
    status: str
    title: str
    message: str


def storage_refusal(session_id: str, folder: str, error: OSError) -> Refusal:
    """Only a collision at the session itself can be retried by waiting a second."""
    # Until Start alone activates training (DC06), a retry can carry in trials
    # from the unrecorded interval. Never suggest a blind retry in that case.
    warning = (
        "Recording did not start. Leave the folder untouched.\n"
        "An armed task can still run. Keep the rat off the maze until ACTIVE.\n\n"
        "Rat already on the maze or possible task activity? Disarm the task, "
        "remove the rat if present and do not retry yet. Note any possible "
        "trials or rewards and review them with the session lead before "
        "preparing a fresh run.\n\n")
    if isinstance(error, FileExistsError) and error.filename == folder:
        return Refusal(
            f"Start refused: {session_id} already exists",
            "Session - recording already exists",
            f"This destination already exists:\n{folder}\n\n{warning}"
            "If no activity was possible, check the Animal ID, wait a second, "
            "then press Start again. If this repeats, check the computer clock.")
    return Refusal(
        f"Start refused: cannot create recording folders for {session_id}",
        "Session - cannot create recording folders",
        f"Could not prepare:\n{folder}\n{error}\n\n{warning}"
        "Disarm any task. Check Storage, free space and write access "
        "before preparing a new session.")


def is_free_roam(firmware_mode: Optional[str]) -> bool:
    """True when the last ``MODE`` the firmware reported is Free Roam. A mode
    never reported (None / blank) is not Free Roam."""
    return str(firmware_mode or "").strip().upper() in FREEROAM_TOKENS


def start_refusal(mode: str, *, phase3_armed: Optional[bool],
                  firmware_mode: Optional[str],
                  rules_armed: Optional[bool] = None) -> Optional[Refusal]:
    """None when a session in ``mode`` may start, else the :class:`Refusal`.

    ``phase3_armed`` is whether Phase 3 is armed, or None when there is no
    Phase 3 controller to ask (headless / standalone use), which never
    refuses. ``rules_armed`` is the same for the Rules tab: a Rules Shaping
    session needs "Arm rules" ticked, as Phase 3 needs its Arm
    (docs/decisions/0281; a recording without rules is a Free Recording).
    ``firmware_mode`` is the last ``MODE`` token seen on the serial stream,
    or None / blank when none was seen yet.

    A Free Recording needs Free Roam too and nothing armed
    (docs/decisions/0284). Any other mode is checked as a Phase 3 session."""
    if mode == MODE_RULES and rules_armed is False:
        return Refusal(
            "blocked: arm the rules first (Rules tab)",
            "Session - rules not armed",
            'Tick "Arm rules" on the Rules tab first.\n\nThe session records '
            "the shaping rules, so it won't start until they are armed. For "
            "a recording without rules, pick Free Recording in the Task "
            "tab. See docs/decisions/0281.")
    if mode in (MODE_RULES, MODE_FREE):
        if is_free_roam(firmware_mode):
            return None
        seen = str(firmware_mode or "").strip()
        state = (f"The rig reports mode {seen}." if seen
                 else "The rig has not reported its mode yet.")
        why = ("Rules Shaping only gives reward while the rig is in Free Roam."
               if mode == MODE_RULES else
               "A Free Recording runs with the rig in Free Roam: in any other "
               "mode the rig may run its own task and give reward that no "
               "session file counts.")
        adr = "0245" if mode == MODE_RULES else "0284"
        return Refusal(
            "blocked: switch the rig to Free Roam first (Rig view)",
            "Session - rig not in Free Roam",
            f"{why}\n\n"
            f"{state} Click Free Roam in the Training mode bar (Rig view), "
            f"then press Start again. See docs/decisions/{adr}.")
    if phase3_armed is False:
        return Refusal(
            "blocked: arm Phase 3 first (Phase 3 tab)",
            "Session - Phase 3 not armed",
            'Arm Phase 3 first (the "Arm Phase 3" checkbox on the Phase 3 '
            "tab).\n\nThe session records the Phase 3 task, so it won't start "
            "until Phase 3 is armed. See docs/decisions/0060.")
    return None


def _animal_key(raw: str, normalize: Optional[Callable[[str], Optional[str]]]
                ) -> str:
    """One rat, one key: the roster's canonical id when it knows ``raw``
    (aliases included), else the same slug the trial file names it by."""
    text = str(raw or "").strip()
    canonical = None
    if normalize is not None and text:
        try:
            canonical = normalize(text)
        except Exception:
            canonical = None
    return canonical or sanitize_animal_id(text)


# The wording of the "armed for another rat" and "files changed since arm"
# refusals, one per task tab. Each is a Refusal of templates: ``{armed}`` and
# ``{start}`` are the two rats, ``{names}`` the changed files. The checks are
# shared; each tab keeps its own words (docs/decisions/0264).
PHASE3_ARMED_FOR_ANOTHER_RAT = Refusal(
    "blocked: Phase 3 armed for {armed} - re-arm for {start}",
    "Session - re-arm Phase 3 for this rat",
    "Phase 3 was armed for {armed}; re-arm for {start}.\n\n"
    "The running task's cue side, reward and trial file belong to the "
    'rat it was armed for. Untick and re-tick "Arm Phase 3" (Phase 3 '
    "tab), then press Start again.\n\n"
    "The re-arm only takes effect while tracking is on and the rig is in "
    "Free Roam: turn those on first if they are off. If you just "
    "re-ticked it, wait a moment and press Start again. "
    "See docs/decisions/0261.")
RULES_ARMED_FOR_ANOTHER_RAT = Refusal(
    "blocked: rules armed for {armed} - re-arm for {start}",
    "Session - re-arm the rules for this rat",
    "The rules were armed for {armed}; re-arm them for {start}.\n\n"
    "The reward size was taken from the rat in the Animal ID box when "
    '"Arm rules" was ticked. Untick and re-tick "Arm rules" (Rules tab), '
    "then press Start again. See docs/decisions/0263.")
PHASE3_REWARD_SIZED_FOR_ANOTHER_RAT = Refusal(
    "blocked: Phase 3 reward sized for {armed} - re-arm for {start}",
    "Session - re-arm Phase 3 for this rat",
    "Phase 3's reward and daily water target were sized for {armed} when "
    '"Arm Phase 3" was ticked, but the Animal ID box now says {start}.\n\n'
    'Untick and re-tick "Arm Phase 3" (Phase 3 tab), then press Start '
    "again. See docs/decisions/0270.")
PHASE3_FILES_CHANGED = Refusal(
    "blocked: {names} changed since arm - re-arm",
    "Session - re-arm Phase 3 first",
    "{names} changed on disk after Phase 3 was armed.\n\n"
    'Untick and re-tick "Arm Phase 3" (Phase 3 tab) so the run uses '
    "the current file, then press Start again. Re-arming restarts "
    "the planned trials. See docs/decisions/0248.")
RULES_FILES_CHANGED = Refusal(
    "blocked: {names} changed since the rules were armed - re-arm",
    "Session - re-arm the rules first",
    "{names} changed on disk after the rules were armed.\n\n"
    'Untick and re-tick "Arm rules" (Rules tab) so the reward is sized '
    "from the current file, then press Start again. "
    "See docs/decisions/0263.")


def _filled(wording: Refusal, **values: str) -> Refusal:
    """``wording`` with its placeholders filled in. Only the templates are
    formatted, so a brace in an animal id or a file name is shown as typed."""
    return Refusal(*(text.format(**values) for text in wording))


def armed_for_another_rat_refusal(
        start_animal: str, armed_animal: Optional[str], wording: Refusal,
        normalize: Optional[Callable[[str], Optional[str]]] = None
) -> Optional[Refusal]:
    """None when the task armed for ``armed_animal`` may record
    ``start_animal``, else ``wording`` filled with the two rats.

    ``armed_animal`` None means nothing was armed for a rat, so there is
    nothing to compare. Both ids are compared after ``normalize`` (the roster
    lookup), so an alias matches its rat; an id the roster does not know, or a
    lookup that fails, compares by the slug the trial file names it by."""
    if armed_animal is None:
        return None
    armed_key = _animal_key(armed_animal, normalize)
    start_key = _animal_key(start_animal, normalize)
    if armed_key == start_key:
        return None
    return _filled(wording, armed=armed_key, start=start_key)


def files_changed_refusal(changed: List[str],
                          wording: Refusal) -> Optional[Refusal]:
    """None when no file read at arm changed on disk since, else ``wording``
    filled with the changed file names."""
    if not changed:
        return None
    return _filled(wording, names=", ".join(changed))


def animal_mismatch_refusal(
        mode: str, *, start_animal: str, armed_animal: Optional[str],
        normalize: Optional[Callable[[str], Optional[str]]] = None
) -> Optional[Refusal]:
    """None when a Phase 3 session for ``start_animal`` may start on the
    running task, else the :class:`Refusal` (docs/decisions/0261).

    ``armed_animal`` is the animal of the Phase 3 run Start would take over (its
    trial file's ``animal=``), whether or not that run's gate is open now, or
    None when no run exists yet - the first one then arms for the rat in the
    box, so there is nothing to compare. ``start_animal`` is the Animal ID box,
    the only source Phase 3 arms from.
    Both ids are compared after ``normalize`` (the roster lookup), so an alias
    matches its rat. A task armed with a blank box ("unknown") counts as a
    different rat from any typed id: its cue side and reward were resolved
    with no rat. Rules Shaping and a Free Recording never refuse here (they
    do not use Phase 3); a Bench / Test Run is checked like any other
    session."""
    if mode in _NOT_PHASE3:
        return None
    return armed_for_another_rat_refusal(
        start_animal, armed_animal, PHASE3_ARMED_FOR_ANOTHER_RAT, normalize)


def phase3_reward_animal_refusal(
        mode: str, *, start_animal: str, sized_for: Optional[str],
        normalize: Optional[Callable[[str], Optional[str]]] = None
) -> Optional[Refusal]:
    """None when Phase 3's reward may be used for ``start_animal``, else the
    :class:`Refusal` (docs/decisions/0270).

    Phase 3 sizes the reward and keeps the daily water target of the rat in
    the Animal ID box when Arm is ticked; ``sized_for`` is that box, or None
    when not armed. The run itself takes its rat later, when it begins, so
    :func:`animal_mismatch_refusal` alone misses a box changed in between.
    Ids are compared as there; Rules Shaping and a Free Recording never
    refuse here."""
    if mode in _NOT_PHASE3:
        return None
    return armed_for_another_rat_refusal(
        start_animal, sized_for, PHASE3_REWARD_SIZED_FOR_ANOTHER_RAT,
        normalize)


def rules_animal_mismatch_refusal(
        mode: str, *, start_animal: str, armed_animal: Optional[str],
        normalize: Optional[Callable[[str], Optional[str]]] = None
) -> Optional[Refusal]:
    """None when a Rules Shaping session for ``start_animal`` may start, else
    the :class:`Refusal` (docs/decisions/0263).

    The rules size their reward from the roster ``reward_ul`` of the rat in
    the Animal ID box when "Arm rules" is ticked. ``armed_animal`` is that rat
    (the box as it was at arm), or None when the rules are not armed - nothing
    was sized, so there is nothing to compare. Ids are compared as in
    :func:`animal_mismatch_refusal`; only Rules Shaping is checked here."""
    if mode != MODE_RULES:
        return None
    return armed_for_another_rat_refusal(
        start_animal, armed_animal, RULES_ARMED_FOR_ANOTHER_RAT, normalize)


def phase3_files_changed_refusal(mode: str,
                                 changed: List[str]) -> Optional[Refusal]:
    """None unless a file Phase 3 read its cue side and reward from at arm
    (animals.json, reward_calibration.csv) changed on disk since; then the
    :class:`Refusal` (docs/decisions/0248). Rules Shaping and a Free
    Recording never refuse here; any other mode is checked as a Phase 3
    session."""
    if mode in _NOT_PHASE3:
        return None
    return files_changed_refusal(changed, PHASE3_FILES_CHANGED)


def rules_files_changed_refusal(mode: str,
                                changed: List[str]) -> Optional[Refusal]:
    """None unless a file the rules sized their reward from at arm
    (animals.json, reward_calibration.csv) changed on disk since; then the
    :class:`Refusal` (docs/decisions/0263, as ADR-0248 for Phase 3)."""
    if mode != MODE_RULES:
        return None
    return files_changed_refusal(changed, RULES_FILES_CHANGED)


def rearm_pending_refusal(mode: str, *, rearm_pending: bool) -> Optional[Refusal]:
    """None unless the operator re-armed Phase 3 and the fresh run has not
    begun yet, which needs Free Roam and tracking on (docs/decisions/0262).

    Starting then would hand the recording the previous run - its trial order,
    its trials and its session-limit state - instead of the fresh run the
    operator asked for. Rules Shaping and a Free Recording never refuse
    here."""
    if mode in _NOT_PHASE3 or not rearm_pending:
        return None
    return Refusal(
        "blocked: Phase 3 re-arm not applied yet - see the Phase 3 status line",
        "Session - Phase 3 re-arm not applied yet",
        'You re-ticked "Arm Phase 3", but the fresh run has not begun: it '
        "begins once the Phase 3 task can run - usually that means tracking on "
        "and the rig in Free Roam. The Phase 3 tab's status line says what is "
        "missing.\n\n"
        "Fix that, wait a moment, then press Start again. "
        "See docs/decisions/0262.")


RUN_ALREADY_RECORDED = Refusal(
    "blocked: Phase 3 not re-armed since {session} stopped - untick and "
    "re-tick Arm",
    "Session - re-arm Phase 3 for a new session",
    'Phase 3 has not been re-armed since session {session} stopped: "Arm '
    'Phase 3" is still ticked from it.\n\n'
    'Untick and re-tick "Arm Phase 3" (Phase 3 tab), then press Start '
    "again. The new session then gets a fresh run: a new trial order, a "
    "fresh session limit, and the probe tick and settings switch back to "
    "the rat's defaults. For the same rat, a shorter limit is set by hand "
    "(Settings from: Tab) before re-arming. See docs/decisions/0285.")


def run_recorded_refusal(mode: str, *,
                         recorded_by: Optional[str]) -> Optional[Refusal]:
    """None unless "Arm Phase 3" has stayed ticked since session
    ``recorded_by`` stopped; then the :class:`Refusal` (docs/decisions/0285).

    Taking the run over would repeat that session's trials in this bundle
    and count its water twice, and keep its probe tick and values. Only an
    untick ends a run outside a recording and resets those, so a fresh run
    begun by the gate reopening (tracking toggled) does not count. Rules
    Shaping and a Free Recording never refuse here."""
    if mode in _NOT_PHASE3 or not recorded_by:
        return None
    return _filled(RUN_ALREADY_RECORDED, session=str(recorded_by))


class EarlierSession(NamedTuple):
    """One Phase 3 session the Session panel recorded in this program run,
    as its Stop left it: the rat, the date (``YYYY-MM-DD``), the scored
    trials, the task water in uL and whether the probe was on (each None
    when unknown). After a Restart inside the recording the trials are the
    last run's only, while the water also counts the runs the Restart ended
    (``before_restart_ul`` of it; docs/decisions/0262), and the note says
    so."""
    session_id: str
    animal: str
    date: str
    trials: Optional[int]
    water_ul: Optional[float]
    probe_on: Optional[bool]
    before_restart_ul: Optional[float] = None


def _earlier_text(s: EarlierSession) -> str:
    trials = "? trials" if s.trials is None else (
        f"{s.trials} trial{'s' if s.trials != 1 else ''}")
    water = ("task water unknown" if s.water_ul is None
             else f"{reward_volume.format_volume(s.water_ul)} task water")
    if s.before_restart_ul and s.water_ul is not None:
        trials += " in its last run"
        water += (f" incl. {reward_volume.format_volume(s.before_restart_ul)}"
                  " from runs before a Restart")
    probe = {True: "probe on", False: "probe off"}.get(s.probe_on,
                                                        "probe unknown")
    return f"{s.session_id} ({trials}, {water}, {probe})"


def earlier_session_note(
        earlier: Sequence[EarlierSession], *, animal: str, date: str,
        normalize: Optional[Callable[[str], Optional[str]]] = None
) -> Optional[str]:
    """The information-only note for a Phase 3 session of ``animal`` started
    on ``date``: every session in ``earlier`` of the same rat (compared as
    the rat checks do, so an alias matches) on the same date, oldest first;
    None when there is none (docs/decisions/0285, owner 2026-12-14).

    The new session's limit starts fresh and its summary counts only its own
    water, so the note says so; nothing is enforced."""
    key = _animal_key(animal, normalize)
    same = [s for s in earlier
            if s.date == date and _animal_key(s.animal, normalize) == key]
    if not same:
        return None
    return ("This rat already ran Phase 3 today: "
            + "; ".join(_earlier_text(s) for s in same)
            + ". This session's limit starts fresh and its summary counts "
            "only its own water: shorten the limit by hand if wanted "
            "(Settings from: Tab, before Arm) and add the earlier water when "
            "setting the supplement.")


# When the task's own Start checks (whether it is armed, files changed since
# arm, re-arm pending, which rat it was armed for) raise instead of answering:
# Start refuses rather than read the error as "nothing to object to"
# (docs/decisions/0265).
CHECK_FAILED = Refusal(
    "blocked: the {tab} tab could not check its settings - untick and "
    "re-tick Arm; if it repeats, report it",
    "Session - check failed",
    "The {tab} tab raised an error while Start checked that it is ready "
    "for this session:\n\n{error}\n\n"
    "Nothing was recorded. Untick and re-tick Arm ({tab} tab), then press "
    "Start again. If it happens again, report it. See docs/decisions/0265.")


def tab_name(mode: str) -> str:
    """The task tab that records sessions of ``mode``, as the operator's
    messages name it ("Phase 3 unavailable", "the Rules tab ...")."""
    return {MODE_RULES: "Rules", MODE_FREE: "Free Recording"}.get(
        mode, "Phase 3")


def task_data_missing_text(mode: str) -> str:
    """The session note for a summary built without the task's data because
    the tab of ``mode`` raised (docs/decisions/0265). The operator sets the
    supplement from the summary, so the note says to count by hand."""
    return (f"summary: the {tab_name(mode)} tab's task data could not be "
            "read - this summary has no trials, task water or water target; "
            "count the rewards by hand before setting the supplement")


def check_failed_refusal(mode: str, error) -> Refusal:
    """The :class:`Refusal` for a task whose Start checks raised ``error``,
    naming the tab of ``mode`` and the error."""
    tab = tab_name(mode)
    try:
        text = (f"{type(error).__name__}: {error}"
                if isinstance(error, BaseException) else str(error))
    except Exception:
        text = type(error).__name__
    return Refusal(*(t.format(tab=tab, error=text) for t in CHECK_FAILED))


def rules_stage(profile_label: Optional[str],
                profile_name: Optional[str] = None) -> str:
    """The training stage of a Rules Shaping session, from the active profile
    in rules.json.

    The label's text before its first " - " ("Phase 2a - stem-gated choice"
    gives "Phase 2a"), so it reads like the "Phase 3" of a cued session. A
    label without " - " is used whole; a profile without a label gives its key
    (e.g. ``phase2a``); a rules.json with no profiles gives ``rules``."""
    label = str(profile_label or "").strip()
    if label:
        return label.split(_LABEL_SEPARATOR, 1)[0].strip() or label
    return str(profile_name or "").strip() or RULES_STAGE_FALLBACK


def session_mode_label(mode: str) -> str:
    """What the operator reads for a session mode (the Task tab's selector and
    the Session panel's readout use the same words)."""
    return {MODE_PHASE3: "Phase 3 Cued", MODE_RULES: "Rules Shaping",
            MODE_FREE: "Free Recording"}.get(mode, str(mode))
