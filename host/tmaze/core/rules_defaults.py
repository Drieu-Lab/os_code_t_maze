"""
rules_defaults.py - the defaults of rules.json, one table per rule type
(pure core; docs/decisions/0282).

``phase3.json`` is read over one list of every setting and its default
(``phase3_config.default_config``). This module gives ``rules.json`` the same:

  - :data:`DEFAULTS_BLOCK`, the ``defaults`` block's four keys;
  - :data:`RULE_TABLES`, one table per rule template listing every field the
    engine reads, in the order a completed rule is written. A field's default
    is a value, :class:`FromDefaults` (taken from the ``defaults`` block the
    rule runs with) or :data:`REQUIRED` (no default: the rule must give it);
  - :data:`DEBIAS_TABLE`, the fields of a rule's ``debias`` block. An absent
    ``debias`` stays ``null``: it means "no cap", so it is never filled in.

:func:`complete_rules_config` lays every rule over its table, so the engine,
the Rules editor, Save and the session's settings record all see the same
complete rules (the values the engine would use anyway).
:func:`check_unknown_keys` refuses a key the code does not read, for the
live ``host/rules.json`` only (archived bundle copies are read tolerantly),
as ``phase3_config.check_unknown_keys`` does for ``phase3.json``.

Pure and stdlib-only. Headless tests: python -m unittest tests.test_rules_defaults
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

WELL_TEMPLATE = "well_reward_with_excursion"
PRIME_TEMPLATE = "prime_and_lick_topup"

DEFAULTS_KEY = "defaults"
PROFILES_KEY = "profiles"
RULES_KEY = "rules"
DEBIAS_KEY = "debias"


@dataclass(frozen=True)
class FromDefaults:
    """A rule field whose default is the ``defaults`` block's ``key``."""
    key: str


class _Required:
    def __repr__(self) -> str:
        return "REQUIRED"


REQUIRED = _Required()

DEFAULTS_BLOCK: Dict[str, Any] = {
    "min_confidence": 0.5,
    "topup_cooldown_ms": 500,
    "rearm_refractory_ms": 5000,
    "global_min_interval_ms": 500,
}

RULE_TABLES: Dict[str, Dict[str, Any]] = {
    WELL_TEMPLATE: {
        "enabled": True,
        "credential": "choice",
        "nonstem_reward_prob": 1.0,
        "prime_on": "well_arrival",
        "port": 2,
        "reward_ul": None,
        "pulse_ms": 300,
        "max_topups": 3,
        "lick_debounce_ms": 150,
        "topup_cooldown_ms": FromDefaults("topup_cooldown_ms"),
        "seed": None,
        DEBIAS_KEY: None,
        "first_reward": False,
        "first_reward_on": "well_arrival",
        "first_reward_max_topups": 0,
    },
    PRIME_TEMPLATE: {
        "enabled": True,
        "landmark": REQUIRED,
        "radius_cm": REQUIRED,
        "port": REQUIRED,
        "reward_ul": None,
        "pulse_ms": 150,
        "max_topups": 2,
        "min_confidence": FromDefaults("min_confidence"),
        "lick_debounce_ms": 150,
        "topup_cooldown_ms": FromDefaults("topup_cooldown_ms"),
        "rearm_refractory_ms": FromDefaults("rearm_refractory_ms"),
        "rearm_on_exit": True,
    },
}

DEBIAS_TABLE: Dict[str, Any] = {
    "mode": "fixed", "n": 3, "min": 3, "max": 5, "seed": None,
}

# Old key names still translated when a file is read, but refused in the
# live host/rules.json (owner, docs/decisions/0282): the new name for each.
_LEGACY_COOLDOWN = "cooldown_ms"
_LEGACY_PRIME_ON = "prime_on_arrival"
LEGACY_KEYS = {
    _LEGACY_COOLDOWN: "topup_cooldown_ms / rearm_refractory_ms",
    _LEGACY_PRIME_ON: "prime_on",
}

_TOP_KEYS = frozenset({"version", "active_profile", DEFAULTS_KEY,
                       PROFILES_KEY, RULES_KEY})
_PROFILE_KEYS = frozenset({"label", DEFAULTS_KEY, "session_limit", RULES_KEY,
                           "reward_liquid"})  # experimental preparation, ADR-0289
_RULE_ID_KEYS = ("id", "template")


def builtin_pulse_ms(template: Optional[str]) -> int:
    """The width a rule of ``template`` fires when it gives neither a volume
    nor a ``pulse_ms`` (the well rule's for an unknown template)."""
    table = RULE_TABLES.get(template or "") or RULE_TABLES[WELL_TEMPLATE]
    return int(table["pulse_ms"])


def _is_doc(key) -> bool:
    return str(key).startswith("_")


# ------------------------------------------------------------ completing
def _block(value, where: str) -> Dict[str, Any]:
    """``value`` as a block: an empty value (absent, null, ``{}``, ``""``,
    ``[]``, 0) is ``{}``, as the rule code always read it; any other
    non-block raises ``ValueError``, as building the rule did before
    docs/decisions/0282 (a typo there must not silently mean "none")."""
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    raise ValueError(f"rules.json: {where} must be a block {{...}}, "
                     f"not {value!r} (see docs/decisions/0282)")


def _translate_defaults(block: Mapping[str, Any]) -> Dict[str, Any]:
    """A ``defaults`` block with the old single ``cooldown_ms`` turned into
    the two keys it seeded (``EngineDefaults.from_dict``)."""
    out = dict(block)
    legacy = out.pop(_LEGACY_COOLDOWN, None)
    if legacy is not None:
        out.setdefault("topup_cooldown_ms", legacy)
        out.setdefault("rearm_refractory_ms", legacy)
    return out


def _translate_rule(rule: Mapping[str, Any]) -> Dict[str, Any]:
    """A rule with its old key names turned into the ones the code reads
    first: ``cooldown_ms`` seeds the cooldown(s) the template reads it for,
    ``prime_on_arrival`` gives the well rule's ``prime_on``."""
    out = dict(rule)
    template = out.get("template")
    if template not in RULE_TABLES:
        return out
    legacy = out.pop(_LEGACY_COOLDOWN, None)
    if legacy is not None:
        out.setdefault("topup_cooldown_ms", legacy)
        if template == PRIME_TEMPLATE:
            out.setdefault("rearm_refractory_ms", legacy)
    if template == WELL_TEMPLATE and _LEGACY_PRIME_ON in out:
        arrival = out.pop(_LEGACY_PRIME_ON)
        out.setdefault("prime_on",
                       "well_arrival" if bool(arrival) else "well_lick")
    return out


def _complete_debias(value, where: str) -> Optional[Dict[str, Any]]:
    """A ``debias`` block laid over :data:`DEBIAS_TABLE`; an empty or
    missing one is ``None`` (no cap), as the engine reads it. Any other
    non-block is refused (:func:`_block`)."""
    block = _block(value, where)
    if not block:
        return None
    out = {k: block.get(k, v) for k, v in DEBIAS_TABLE.items()}
    out.update({k: v for k, v in block.items() if k not in out})
    return out


def complete_rule(rule: Mapping[str, Any],
                  defaults: Mapping[str, Any]) -> Dict[str, Any]:
    """``rule`` laid over its template's table, in table order after ``id``
    and ``template``; :class:`FromDefaults` fields take ``defaults``' value.
    A required field the rule leaves out stays out (building the rule then
    refuses it, as before). A rule of an unknown template, and any key the
    table does not list, are kept as they are."""
    rule = _translate_rule(rule)
    table = RULE_TABLES.get(rule.get("template"))
    if table is None:
        return copy.deepcopy(dict(rule))
    out: Dict[str, Any] = {k: rule[k] for k in _RULE_ID_KEYS if k in rule}
    for key, default in table.items():
        if key in rule:
            out[key] = rule[key]
        elif default is REQUIRED:
            continue
        elif isinstance(default, FromDefaults):
            out[key] = defaults[default.key]
        else:
            out[key] = default
    if DEBIAS_KEY in table:
        rid = rule.get("id")
        out[DEBIAS_KEY] = _complete_debias(
            out.get(DEBIAS_KEY), f"rule {rid or rule.get('template')}'s debias")
    for key, val in rule.items():
        if key not in out:
            out[key] = val
    return copy.deepcopy(out)


def _complete_rules(rules, defaults) -> List:
    return [complete_rule(r, defaults) if isinstance(r, dict) else r
            for r in (rules or [])]


def complete_rules_config(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """A copy of a loaded ``rules.json`` with every rule complete.

    The top-level ``defaults`` block is laid over :data:`DEFAULTS_BLOCK`; a
    profile's own ``defaults`` block is merged key by key over that (before
    docs/decisions/0282 it replaced it whole; no shipped profile has one).
    Each rule is laid over its table with the defaults its profile runs with.
    Every other key (``_schema``, ``label``, ``session_limit``, ...) is kept
    as it is. ``raw`` is not modified."""
    out = copy.deepcopy(dict(raw))
    top = dict(DEFAULTS_BLOCK)
    top.update(_translate_defaults(_block(out.get(DEFAULTS_KEY), "defaults")))
    out[DEFAULTS_KEY] = top
    if isinstance(out.get(RULES_KEY), list):
        out[RULES_KEY] = _complete_rules(out[RULES_KEY], top)
    profiles = out.get(PROFILES_KEY)
    if isinstance(profiles, dict):
        for name, prof in profiles.items():
            if not isinstance(prof, dict):
                continue
            effective = top
            own = _block(prof.get(DEFAULTS_KEY),
                         f"profile {name}'s defaults")
            if DEFAULTS_KEY in prof:
                effective = dict(top)
                effective.update(_translate_defaults(own))
                prof[DEFAULTS_KEY] = effective
            if RULES_KEY in prof:
                prof[RULES_KEY] = _complete_rules(prof[RULES_KEY], effective)
    return out


def profile_defaults(config: Mapping[str, Any],
                     profile: Optional[str]) -> Dict[str, Any]:
    """The ``defaults`` block a profile runs with in a completed config (its
    own, already merged over the top-level one, else the top-level one)."""
    top = config.get(DEFAULTS_KEY) or {}
    prof = (config.get(PROFILES_KEY) or {}).get(profile) if profile else None
    if isinstance(prof, dict) and isinstance(prof.get(DEFAULTS_KEY), dict):
        return dict(prof[DEFAULTS_KEY])
    return dict(top)


# ------------------------------------------------------------ strict check
def _rule_name(rule: Mapping[str, Any], n: int) -> str:
    rid = rule.get("id")
    return str(rid) if isinstance(rid, str) and rid else str(n)


def check_unknown_keys(raw: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` naming every key of a loaded ``rules.json`` the
    code does not read: at the top level, in the ``defaults`` blocks, in a
    profile, in a rule (against its template's table) and in ``debias``.
    Keys starting with ``_`` are documentation and accepted. The old names
    ``cooldown_ms`` and ``prime_on_arrival`` are refused with the new name
    (owner). A rule of an unknown template is left to the rule builder,
    which refuses it. Only the live ``host/rules.json`` is checked this way
    (docs/decisions/0282)."""
    unknown: List[str] = []

    def note(path: str, key: str) -> None:
        hint = LEGACY_KEYS.get(key)
        unknown.append(f"{path} (old name: use {hint})" if hint else path)

    def check_defaults(block, prefix: str) -> None:
        if not isinstance(block, dict):
            return
        for key in block:
            if not _is_doc(key) and key not in DEFAULTS_BLOCK:
                note(f"{prefix}{key}", key)

    def check_rules(rules, prefix: str) -> None:
        if not isinstance(rules, list):
            return
        for n, rule in enumerate(rules):
            if not isinstance(rule, dict):
                continue
            table = RULE_TABLES.get(rule.get("template"))
            if table is None:
                continue
            where = f"{prefix}{_rule_name(rule, n)}."
            for key, val in rule.items():
                if _is_doc(key) or key in _RULE_ID_KEYS:
                    continue
                if key not in table:
                    note(f"{where}{key}", key)
                elif key == DEBIAS_KEY and isinstance(val, dict):
                    for sub in val:
                        if not _is_doc(sub) and sub not in DEBIAS_TABLE:
                            note(f"{where}{DEBIAS_KEY}.{sub}", sub)

    for key in raw:
        if not _is_doc(key) and key not in _TOP_KEYS:
            note(key, key)
    check_defaults(raw.get(DEFAULTS_KEY), f"{DEFAULTS_KEY}.")
    check_rules(raw.get(RULES_KEY), f"{RULES_KEY}.")
    profiles = raw.get(PROFILES_KEY)
    if isinstance(profiles, dict):
        for name, prof in profiles.items():
            if not isinstance(prof, dict):
                continue
            prefix = f"{PROFILES_KEY}.{name}."
            for key in prof:
                if not _is_doc(key) and key not in _PROFILE_KEYS:
                    note(f"{prefix}{key}", key)
            check_defaults(prof.get(DEFAULTS_KEY), f"{prefix}{DEFAULTS_KEY}.")
            check_rules(prof.get(RULES_KEY), f"{prefix}{RULES_KEY}.")
    if unknown:
        raise ValueError("rules.json has unknown key(s): " + ", ".join(unknown)
                         + " (a typo? see docs/decisions/0282)")
