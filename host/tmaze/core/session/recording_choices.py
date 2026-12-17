"""recording_choices.py - the Session panel's three recording controls.

docs/system-design.md section 4 (docs/decisions/0316):

1. **Experimental / Bench test**, for any task. A bench run is kept out of
   the animal records even when it uses a rat's settings (ADR-0254).
2. **Save session bundle**: always on for experiments, optional for a
   bench test. An unsaved test keeps live statistics but leaves no bundle.
3. **Record video**: on by default; needs a saved bundle. Turning it off or
   on during a session changes only video coverage (ADR-0314, 0315).

Type and saving are fixed at Start; video can change during a saved
session. Every completed session returns the panel to the experimental
defaults below, with a visible notice when that changed anything.

Stdlib only. Headless tests: python -m unittest tests.test_recording_choices
"""

from __future__ import annotations

from dataclasses import dataclass

NOT_SAVING_LABEL = "BENCH TEST \u2014 NOT SAVING SESSION"


@dataclass(frozen=True)
class Choices:
    bench: bool = False
    save: bool = True
    video: bool = True


DEFAULTS = Choices()


def resolve(bench: bool, save: bool, video: bool) -> Choices:
    """The choices the panel's boxes amount to: an experiment always saves,
    and video needs a saved bundle."""
    save = bool(save) or not bench
    return Choices(bool(bench), save, bool(video) and save)


def after_change(previous: Choices, bench: bool, save: bool, video: bool) -> Choices:
    """The boxes after a click, from what they showed before it. When saving
    comes back on, video returns to its default: it was off only because
    nothing was saved, and a real session must not start unfilmed by accident."""
    new = resolve(bench, save, video)
    if new.save and not previous.save:
        return Choices(new.bench, True, DEFAULTS.video)
    return new


def can_edit_save(selected: Choices, active: bool) -> bool:
    """Saving is optional only for a bench test, and fixed at Start."""
    return selected.bench and not active


def can_edit_video(choices: Choices, active: bool, stopping: bool = False) -> bool:
    """Before Start: whenever the bundle is saved. During a session: only a
    saved one, and not once Stop has begun."""
    return choices.save and not (active and stopping)


def reset_notice(finished: Choices) -> str:
    """What the panel says after a session with these choices returns to
    the defaults; "" when the defaults were already in use."""
    finished = resolve(finished.bench, finished.save, finished.video)
    if finished == DEFAULTS:
        return ""
    if finished.bench:
        return ("EXPERIMENTAL again: the bench test ended. The next Start saves "
                "the session with video. Tick Bench / Test Run for another test.")
    return "Record video is back on for the next session."


def banner(choices: Choices) -> str:
    """The persistent bench label, or "" for an experiment."""
    if not choices.bench:
        return ""
    if not choices.save:
        return (f"{NOT_SAVING_LABEL}: no bundle, no video; live statistics only. "
                "Nothing is kept after Stop.")
    return ("BENCH / TEST RUN: saved to bench_tests, not counted as a "
            "rat session (no records, no water total, no DLC)")


def mode_suffix(choices: Choices) -> str:
    """Appended to the panel's Mode readout."""
    if not choices.bench:
        return ""
    return " - BENCH, NOT SAVING" if not choices.save else " - BENCH"
