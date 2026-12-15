"""
rules_tab.py - the Rules editor's boxes as rules (pure core;
docs/decisions/0281).

The Rules tab's editor has one box per editable field of each rule of the
active profile (``rules_engine.RULE_EDIT_FIELDS``), a debias sub-form on a
well rule, and the profile's session limit. Session edits and a separate
shared-procedure edit both use the same parser (ADR-0293).

:func:`rule_from_boxes` turns one rule's boxes into a new rule dict,
refusing a box the rig cannot use, so a Save that fails and an Arm that is
refused change nothing. :func:`files_box_values` describes legacy Files
values only. :func:`has_box` identifies the editable fields.

Pure and stdlib-only. Headless tests: python -m unittest tests.test_rules_tab
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, Mapping, Optional

from tmaze.core.rules_defaults import DEBIAS_KEY, DEBIAS_TABLE, RULE_TABLES
from tmaze.core.rules_engine import (
    RULE_EDIT_FIELDS, coerce_rule_field, set_rule_debias)

# The debias sub-form: a mode dropdown and the numbers each mode uses.
DEBIAS_MODE_NONE = "none"
DEBIAS_MODES = (DEBIAS_MODE_NONE, "fixed", "uniform")
DEBIAS_NUMBER_BOXES = ("n", "min", "max")
_DEBIAS_BOXES_BY_MODE = {"fixed": ("n",), "uniform": ("min", "max")}

# The volume box: an empty box means "no volume" (the width then runs).
REWARD_UL_FIELD = "reward_ul"
# The valve time: no upper bound, only > 0 like the Phase 3 tab (owner,
# docs/decisions/0281).
PULSE_MS_FIELD = "pulse_ms"
_NUMBER_KINDS = ("int", "float")


def edit_fields(rule: Mapping[str, Any]):
    """``[(field, kind), ...]`` the editor has a box for in ``rule``."""
    return RULE_EDIT_FIELDS.get(str(rule.get("template", "")), [])


def has_debias_form(rule: Mapping[str, Any]) -> bool:
    """Whether the editor shows the debias sub-form for ``rule`` (its rule
    type has a ``debias`` block)."""
    return DEBIAS_KEY in RULE_TABLES.get(str(rule.get("template", "")), {})


def has_box(rule: Mapping[str, Any], field: str) -> bool:
    """Whether the flattened ``field`` of ``rule`` (``"pulse_ms"``,
    ``"debias.min"``, ...) is set from an editor box. ``debias`` itself (a
    null block) and its mode and numbers are; the debias ``seed``, the
    template, a rule's own ``seed`` and a prime rule's landmark are not."""
    if any(field == key for key, _ in edit_fields(rule)):
        return True
    if not has_debias_form(rule):
        return False
    return field == DEBIAS_KEY or field in {
        f"{DEBIAS_KEY}.{k}" for k in ("mode",) + DEBIAS_NUMBER_BOXES}


def debias_mode(rule: Mapping[str, Any]) -> str:
    """The debias dropdown's value for ``rule``: "none" for no cap."""
    block = rule.get(DEBIAS_KEY)
    if not isinstance(block, dict) or not block:
        return DEBIAS_MODE_NONE
    mode = str(block.get("mode", DEBIAS_TABLE["mode"]))
    return mode if mode in DEBIAS_MODES else DEBIAS_MODE_NONE


def active_counts(mode):
    return _DEBIAS_BOXES_BY_MODE.get(mode, ())


def debias_numbers(rule: Mapping[str, Any]) -> Dict[str, Any]:
    """The three debias number boxes for ``rule`` (the table's values where
    the block has none, so the boxes are never blank)."""
    block = rule.get(DEBIAS_KEY)
    block = block if isinstance(block, dict) else {}
    return {k: block.get(k, DEBIAS_TABLE[k]) for k in DEBIAS_NUMBER_BOXES}


def _rule_name(rule: Mapping[str, Any]) -> str:
    return str(rule.get("id") or rule.get("template") or "?")


def _coerce(rule_name: str, field: str, kind: str, raw):
    """One box's value, or ValueError naming the rule and the field."""
    if kind in _NUMBER_KINDS and str(raw).strip() == "":
        if field == REWARD_UL_FIELD:
            return None
        raise ValueError(f"rule {rule_name}: {field} is empty")
    try:
        value = coerce_rule_field(kind, str(raw).strip()
                                  if kind in _NUMBER_KINDS else raw)
    except (TypeError, ValueError):
        what = "a whole number" if kind == "int" else "a number"
        raise ValueError(f"rule {rule_name}: {field} {raw!r} is not "
                         f"{what}") from None
    if kind == "float" and not math.isfinite(value):
        raise ValueError(f"rule {rule_name}: {field} {raw!r} is not a number")
    return value


def rule_from_boxes(rule: Mapping[str, Any], values: Mapping[str, Any],
                    debias: Optional[Mapping[str, Any]] = None) -> dict:
    """A copy of ``rule`` with the editor's boxes laid over it.

    ``values`` maps a field to its box's raw value (text, or a bool for a
    tick box); a field without a box in ``values`` keeps the rule's value.
    ``debias`` is the sub-form, ``{"mode": ..., "n": ..., "min": ...,
    "max": ...}``, or None (no sub-form). Raises ``ValueError`` naming the
    rule and the box for a value the rig cannot use: an empty number box
    (except the volume, where empty means no volume), one that is not a
    number, a valve time of 0 ms or less, or an empty debias number the chosen mode uses (owner,
    docs/decisions/0281). ``rule`` is not modified."""
    name = _rule_name(rule)
    out = copy.deepcopy(dict(rule))
    for field, kind in edit_fields(rule):
        if field in values:
            out[field] = _coerce(name, field, kind, values[field])
            if field == PULSE_MS_FIELD and out[field] <= 0:
                raise ValueError(f"rule {name}: {field} must be > 0")
    if debias is not None:
        mode = str(debias.get("mode") or DEBIAS_MODE_NONE)
        if mode not in DEBIAS_MODES:
            raise ValueError(f"rule {name}: unknown debias mode {mode!r}")
        numbers = dict(debias_numbers(out))
        for key in active_counts(mode):
            numbers[key] = _coerce(name, f"debias {key}", "int",
                                   debias.get(key, ""))
            if numbers[key] < 1:
                raise ValueError(f"rule {name}: debias {key} must be at least 1; select none for no cap")
        if mode == "uniform" and numbers["min"] > numbers["max"]:
            raise ValueError(f"rule {name}: debias min exceeds max")
        set_rule_debias(out, mode, n=numbers["n"], lo=numbers["min"],
                        hi=numbers["max"])
    return out


def files_box_values(rule: Mapping[str, Any],
                     roster_ul: Optional[float]) -> Dict[str, Any]:
    """What each box of ``rule`` shows under "Files": the rule as loaded,
    except that an enabled rule's volume box shows ``roster_ul`` (the rat's
    roster volume) when there is one, since that volume is what runs
    (owner, docs/decisions/0281)."""
    shown = {field: rule.get(field) for field, _ in edit_fields(rule)}
    if roster_ul is not None and rule.get("enabled", True) \
            and REWARD_UL_FIELD in shown:
        shown[REWARD_UL_FIELD] = float(roster_ul)
    return shown
