"""
session_start.py - what Session Start needs in each session mode (pure core).

The Session panel records two kinds of task session (docs/decisions/0245) and
a recording with no task (docs/decisions/0284):

- **Phase 3 Cued** (``session_mode="phase3"``): validate the preview at
  Start. Free Roam, zones and tracking gate execution (ADR-0299).
- **Rules Shaping** (``session_mode="rules"``): the Phase 1 / 2a / 2b reward
  rules. Phase 3 is not needed. The rules only give reward while the firmware
  is in Free Roam, so Start is refused in any other mode - and when the mode is
  not known yet, because the window only learns it from a ``MODE`` line.
- **Free Recording** (``session_mode="free"``): camera, serial and settings,
  no rules and no Phase 3; water only by hand. Also refused outside Free Roam:
  the firmware's own Full task would give reward no session file counts.

This module decides those questions - "may this session start?" and "what
is a Rules session's stage called?" - with no Tk and no file access, so the
answers are testable from plain values. The Tk shell (``session_controller``)
gathers the inputs, shows the refusal, and does everything else.

Pure stdlib; headless tests: python -m unittest tests.test_session_start
"""

from __future__ import annotations

from typing import Callable, NamedTuple, Optional, Sequence

from tmaze.core.protocol import sanitize_animal_id
from tmaze.core.records.animals import experimenter_key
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


class Refusal(NamedTuple):
    """Why Start was refused: the short status-line text, and the title and
    body of the message shown to the operator."""
    status: str
    title: str
    message: str


def storage_refusal(session_id: str, folder: str, error: OSError) -> Refusal:
    """Only a collision at the session itself can be retried by waiting a second."""
    warning = (
        "Recording did not start. Leave the folder untouched.\n"
        "Keep the rat off the maze until ACTIVE.\n\n"
        "Rat already on the maze or possible task activity? "
        "remove the rat if present and do not retry yet. Note any possible "
        "trials or rewards and review them with the session lead before "
        "preparing a fresh run.\n\n")
    if isinstance(error, FileExistsError) and error.filename == folder:
        return Refusal(
            f"Start refused: {session_id} already exists",
            "Session - recording already exists",
            f"This destination already exists:\n{folder}\n\n{warning}"
            "If no activity was possible, check the Animal ID, wait a second, "
            "review the preview, then "
            "press Start. If this repeats, check the computer clock.")
    return Refusal(
        f"Start refused: cannot create recording folders for {session_id}",
        "Session - cannot create recording folders",
        f"Could not prepare:\n{folder}\n{error}\n\n{warning}"
        "Check Storage, free space and write access "
        "before preparing a new session.")


def experimenter_refusal(profile: str, animal: str, owner: str, *,
                         known: bool, exempt: bool) -> Optional[Refusal]:
    """Under an experimenter profile, refuse a rat that is not that person's
    (docs/decisions/0319). Its session would be written to and counted in
    this profile's folders only, so it would be missing from its owner's
    records and day water.

    ``profile``: the launched profile's initials ("" = no profile: no check).
    ``animal``: the id as the operator sees it. ``owner``: the roster's
    experimenter for that rat ("" = unassigned). ``known``: whether the roster
    knows the id. ``exempt``: a Bench / Test Run or the dummy animal, which
    count in no animal's records."""
    if not experimenter_key(profile) or exempt:
        return None
    if not known:
        return Refusal(
            f"blocked: {animal or 'no animal'} is not on the roster",
            "Session - animal not on the roster",
            f"Animal ID {animal!r} is not on the roster, so it cannot be "
            f"checked against experimenter profile {profile}.\n\n"
            "Nothing was recorded. Check the Animal ID, or add the rat in the "
            "Records Manager's Roster tab with its experimenter, then press "
            "Start again. See docs/decisions/0319.")
    if not experimenter_key(owner):
        return Refusal(
            f"blocked: {animal} has no experimenter on the roster",
            "Session - rat has no experimenter",
            f"Rat {animal} has no experimenter on the roster. This rig was "
            f"started with experimenter profile {profile}.\n\n"
            "Nothing was recorded. Assign the rat's experimenter in the "
            "Records Manager's Roster tab, then press Start again. See "
            "docs/decisions/0319.")
    if experimenter_key(owner) != experimenter_key(profile):
        return Refusal(
            f"blocked: {animal} belongs to {owner}, not {profile}",
            "Session - another experimenter's rat",
            f"Rat {animal} belongs to {owner}. This rig was started with "
            f"experimenter profile {profile}, so the session would be saved in "
            f"{profile}'s folders and be missing from {owner}'s records and "
            "day water.\n\n"
            f"Nothing was recorded. Quit and start the rig from {owner}'s "
            "shortcut, or correct the rat's experimenter in the Roster tab. "
            "See docs/decisions/0319.")
    return None


def no_profile_question(profile: str, animal: str, owner: str, *,
                        exempt: bool) -> Optional[str]:
    """Without an experimenter profile, the question to ask before starting a
    rat that has an experimenter (docs/decisions/0319): its session goes to
    the shared folders, which that person's profile may not scan. None when
    there is nothing to ask."""
    if experimenter_key(profile) or exempt or not experimenter_key(owner):
        return None
    return (f"Rat {animal} belongs to {owner}, but this rig was started without "
            "an experimenter profile. The session will be saved in the shared "
            f"recordings folder, which {owner}'s Records Manager and day water "
            "may not include.\n\n"
            f"Use {owner}'s shortcut instead (No), or start here anyway (Yes)?")


def is_free_roam(firmware_mode: Optional[str]) -> bool:
    """True when the last ``MODE`` the firmware reported is Free Roam. A mode
    never reported (None / blank) is not Free Roam."""
    return str(firmware_mode or "").strip().upper() in FREEROAM_TOKENS


NO_ANIMAL = "Choose an Animal ID on the Task tab."


def no_procedure_refusal(problem: str) -> Refusal:
    """Nothing chosen on the Task tab: no procedure is ever supplied for the
    operator, not even the roster's or the last session's (docs/decisions/0332)."""
    if problem == NO_ANIMAL:
        return Refusal("blocked: choose an Animal ID on the Task tab",
                       "Session - no Animal ID",
                       f"{problem} Then choose the procedure again. Nothing was recorded.")
    return Refusal("blocked: choose a procedure on the Task tab",
                   "Session - no procedure chosen",
                   f"{problem}\n\nNothing was recorded. Choose the procedure "
                   "for this session on the Task tab, then press Start again.")


def start_refusal(mode: str, *, firmware_mode: Optional[str]) -> Optional[Refusal]:
    """Keep the existing mode-specific Free Roam checks at Start."""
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
            "blocked: switch the rig to Free Roam first (Training mode bar)",
            "Session - rig not in Free Roam",
            f"{why}\n\n"
            f"{state} Click Free Roam in the Training mode bar (Rig view; "
            f"under Rig diagnostics in the camera layout), "
            f"then press Start again. See docs/decisions/{adr}.")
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
            "(Edit this session, before Start). Today's water figure at Stop "
            "and in the Records Manager already includes the earlier "
            "sessions; set the supplement from it.")


CHECK_FAILED = Refusal(
    "blocked: the {tab} tab could not check its settings - review the preview",
    "Session - check failed",
    "The {tab} tab raised an error while Start checked that it is ready "
    "for this session:\n\n{error}\n\n"
    "Nothing was recorded. Check the preview ({tab} tab), then press "
    "Start again. If it happens again, report it. See docs/decisions/0265.")


def tab_name(mode: str) -> str:
    """The task tab that records sessions of ``mode``, as the operator's
    messages name it ("Phase 3 unavailable", "the Rules tab ...")."""
    return {MODE_RULES: "Rules", MODE_FREE: "Free Recording"}.get(
        mode, "Phase 3")


def review_refusal(mode: str, *, released: bool, reason: str = "") -> Refusal:
    """A different preview needs a new decision, not another automatic attempt."""
    if not released:
        return Refusal("blocked: shutdown incomplete - retry Quit",
                       "Session - shutdown incomplete",
                       "Keep the rat off the maze. Check cue silence and retry Quit.")
    detail = f"{reason}\n\n" if reason else ""
    action = ("Check Free Recording and the animal ID" if mode == MODE_FREE else
              f"Review the {tab_name(mode)} preview, correct any errors")
    return Refusal("blocked: review the updated selection before Start",
                   "Session - review changes",
                   f"{detail}Nothing was recorded. {action}, then press Start again.")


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
