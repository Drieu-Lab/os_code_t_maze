"""
settings_switch.py - the "Settings from: Files / Tab" rules both task tabs
share (pure core).

A task tab with the switch (the Phase 3 tab since docs/decisions/0279; the
Rules tab since docs/decisions/0281) follows the same rules, kept here so the
two cannot drift apart:

- **Lock** - :func:`switch_locked`: the switch, the boxes, Save and Reload
  are greyed out while the tab is armed or a recording runs, so what is shown
  is what runs. :func:`boxes_editable`: the boxes take typing only under Tab,
  and only while nothing locks them.
- **Reset** - :class:`SwitchReset`: the switch goes back to Files when the
  Animal ID changes and after Stop, once nothing locks it, so neither
  position carries over to the next rat.
- **Freeze** - :func:`fresh_arm`, :func:`release_on_untick`,
  :func:`release_after_stop`: a tick of Arm that finds no values held takes
  every value for the run; the values stay until the run ends, so a re-tick or
  a Restart inside the recording runs on the same values. The run ends at an
  untick outside a recording, or at Stop once Arm is unticked.
- **Save list** - :func:`config_changes` and :func:`change_lines`: what Save
  lists, and asks about, before it writes a settings file.

Pure stdlib; headless tests: python -m unittest tests.test_settings_switch
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, List, Optional, Tuple

from tmaze.core.session.settings_used import (
    SETTINGS_FROM_FILES as FILES, SETTINGS_FROM_TAB as TAB)

# Documentation blocks a settings file carries for the human reader; never a
# change worth listing.
DOC_KEYS = frozenset({"_schema", "_note"})

# The field that names an item in a list of settings blocks (each rule in
# rules.json). Such a list is compared item by item (owner, WP-4M8d2).
ITEM_ID = "id"


def position_of(raw: Any) -> str:
    """The switch position for a radio-button value: Tab only for "tab",
    anything else (including nothing yet) reads as Files."""
    return TAB if raw == TAB else FILES


def switch_locked(*, armed: bool, recording: bool) -> bool:
    """Whether the switch, the boxes, Save and Reload are greyed out."""
    return bool(armed) or bool(recording)


def boxes_editable(position: str, *, armed: bool, recording: bool) -> bool:
    """Whether the tab's boxes take typing: under Tab, and only unlocked."""
    return position == TAB and not switch_locked(armed=armed,
                                                 recording=recording)


@dataclass
class SwitchReset:
    """When the switch (and what resets with it) goes back to its default.

    A reset is due when the Animal ID changes (:meth:`see_animal`) or a
    session stops (:meth:`see_stop`); :meth:`take` hands it out once, at the
    first call that finds nothing locking the switch. ``animal`` is the
    Animal ID last seen; None means "not seen yet", so the next ID seen makes
    a reset due."""
    animal: Optional[str] = None
    pending: bool = False

    def see_animal(self, animal: str) -> None:
        if animal != self.animal:
            self.animal = animal
            self.pending = True

    def see_stop(self) -> None:
        self.pending = True

    def take(self, locked: bool) -> bool:
        if locked or not self.pending:
            return False
        self.pending = False
        return True


def fresh_arm(values_held: bool) -> bool:
    """Whether a tick of Arm takes every value afresh: only when no run holds
    its values (a re-tick inside a recording resumes the run)."""
    return not values_held


def release_on_untick(recording: bool) -> bool:
    """Whether an untick of Arm ends the run and drops its values: outside a
    recording yes; inside one the untick pauses the run, which keeps them."""
    return not recording


def release_after_stop(armed: bool) -> bool:
    """Whether a Stop ends the run and drops its values: when Arm is
    unticked. A tab still armed after Stop keeps them until the untick."""
    return not armed


def _id_keyed(items: Any) -> Optional[dict]:
    """``items`` as ``{id: item}`` when it is a list of dicts that each carry
    a distinct hashable ``id``; else None (the list is compared whole)."""
    if not isinstance(items, list) or not items:
        return None
    out: dict = {}
    for item in items:
        if not isinstance(item, dict) or ITEM_ID not in item:
            return None
        key = item[ITEM_ID]
        try:
            if key in out:
                return None
        except TypeError:
            return None
        out[key] = item
    return out


def config_changes(before: Optional[dict], after: Optional[dict], *,
                   doc_keys: Iterable[str] = DOC_KEYS) -> List[Tuple]:
    """The leaf values that differ between two settings files, as sorted
    ``(dotted_key, old, new)`` tuples (``None`` for a key one side lacks).
    Keys in ``doc_keys`` are ignored at every level.

    A list whose items are all dicts with distinct ``id`` values on both
    sides is compared item by item, matched by ``id`` (order does not
    matter): ``profiles.phase1.rules.p1_well_choice.reward_ul``. An item one
    side lacks is one line holding the whole item. Any other list is one
    value, compared whole."""
    skip = frozenset(doc_keys)
    out: list = []

    def compare(va, vb, path):
        if isinstance(va, dict) and isinstance(vb, dict):
            walk(va, vb, f"{path}.")
            return
        ka, kb = _id_keyed(va), _id_keyed(vb)
        if ka is not None and kb is not None:
            walk(ka, kb, f"{path}.")
        elif va != vb:
            out.append((path, va, vb))

    def walk(a, b, prefix):
        for key in sorted(set(a) | set(b), key=str):
            if key in skip:
                continue
            compare(a.get(key), b.get(key), f"{prefix}{key}")

    walk(before or {}, after or {}, "")
    return out


def change_lines(changes: Iterable[Tuple]) -> str:
    """The change list as Save shows it, one ``  key: old -> new`` per line."""
    return "\n".join(f"  {key}: {old!r} -> {new!r}"
                     for key, old, new in changes)
