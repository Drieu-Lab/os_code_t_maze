"""
rules_settings.py - the settings a Rules Shaping session runs with, with where
each value comes from (pure core; docs/decisions/0280).

The rows feed the bundle's ``config/session_settings_used.json``
(docs/decisions/0277), the same file a Phase 3 session writes, with
``session_mode`` ``rules``. Under "Settings from: Files" a shaping session
runs on ``rules.json`` as the tab loaded it, the profile picked in the Phase
dropdown, and the rat's roster reward (:func:`files_settings`); under "Tab"
on the editor's boxes as they were at Arm (:func:`tab_settings`,
docs/decisions/0281). The Files rows, in order:

  - ``rules.active_profile``: the Phase dropdown's profile, source ``tab``
    (the dropdown always decides; owner). No row for a flat file.
  - ``defaults.<key>``: the defaults block the profile ran with (its own, else
    the file's top-level one), source ``rules.json``.
  - ``session_limit.max_rewards`` / ``.max_minutes``: the limit in force for
    the recording (ADR-0273), source ``rules.json``. No rows without a limit.
  - ``rules.<rule_id>.<field>``: each rule of the profile as loaded, nested
    fields flattened (``rules.p2b.debias.min``), source ``rules.json``. The
    Rules tab lays every rule over its table of defaults when it loads the
    file (rules_defaults.py, docs/decisions/0282), so every field the code
    reads has a row, also labelled ``rules.json`` (owner, as Phase 3 labels
    its filled-in values ``phase3.json``); ``debias`` is null for no cap.
    The reward of an enabled rule carries what ran instead:
    ``reward_ul`` / ``pulse_ms`` are the reward sized at Arm (ADR-0263),
    source ``animals.json`` when the rat's roster volume sized it, else
    ``rules.json``; ``reward_ul`` is null for a typed width.
    A rule whose id is missing, contains a dot or is shared with another rule
    is listed under its position in the profile instead (``rules.0``, ...).
  - ``animals.reward_ul`` / ``animals.daily_water_ml``: the armed rat's roster
    cells, source ``animals.json`` (null when blank), as in a Phase 3 record.

A row whose setting had no effect carries ``in_effect: false``
(:func:`not_in_effect_fields`; docs/decisions/0283): the three ``defaults``
keys each rule holds its own copy of, ``animals.daily_water_ml`` (no shaping
reward or readout uses it), and the rule fields another field of the same
rule switches off.

Pure and stdlib-only. Headless tests: python -m unittest tests.test_rules_settings
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from tmaze.core import rules_tab
from tmaze.core.phase3.phase3_config import (
    ROSTER_DAILY_WATER_ML, ROSTER_REWARD_UL, SOURCE_ROSTER, SOURCE_TAB)
from tmaze.core.rules_defaults import DEBIAS_KEY, PRIME_TEMPLATE, WELL_TEMPLATE
from tmaze.core.rules_engine import (
    FIRST_REWARD_SUBFIELDS, REWARD_SOURCE_ROSTER, ResolvedReward)
from tmaze.core.session.settings_used import (
    SETTINGS_FROM_FILES, SETTINGS_FROM_TAB, mark_not_in_effect)

# Where a shaping value came from: rules.json as the Rules tab loaded it.
SOURCE_RULES = "rules.json"

ACTIVE_PROFILE_SETTING = "rules.active_profile"

# The defaults keys every rule holds its own copy of once the file is loaded
# (rules_defaults.complete_rules_config), so the engine reads the rule's
# copy; global_min_interval_ms is read from the block itself (owner,
# docs/decisions/0283).
DEFAULTS_COPIED_INTO_RULES = ("min_confidence", "topup_cooldown_ms",
                              "rearm_refractory_ms")

# The credential whose non-stem trips are rolled against
# nonstem_reward_prob; the debias cap is ignored under it
# (reward_dispenser.RewardTrigger).
_CHOICE = "choice"
_FIXED = "fixed"


def _plain(value):
    return json.loads(json.dumps(value))


def _flatten(block: Mapping[str, Any], prefix: str) -> Dict[str, Any]:
    """``{"debias": {"min": 3}}`` -> ``{"<prefix>debias.min": 3}``, in order;
    ``_``-prefixed documentation keys are left out."""
    out: Dict[str, Any] = {}
    for key, val in block.items():
        if str(key).startswith("_"):
            continue
        path = f"{prefix}{key}"
        if isinstance(val, dict):
            out.update(_flatten(val, f"{path}."))
        else:
            out[path] = val
    return out


def _profile_parts(built_config: Mapping[str, Any]):
    """``(active_profile or None, defaults block, rule list)``, picked the
    way the Rules tab builds its engine."""
    profiles = built_config.get("profiles") or {}
    if profiles:
        active = built_config.get("active_profile")
        prof = profiles.get(active) or {}
        defaults = prof.get("defaults") or built_config.get("defaults") or {}
        return active, defaults, list(prof.get("rules") or [])
    return (None, built_config.get("defaults") or {},
            list(built_config.get("rules") or []))


def _rule_keys(rules: Sequence[Mapping[str, Any]]) -> List[str]:
    """The name each rule is listed under: its id, else its position when the
    id is missing, holds a dot or is not unique."""
    ids = [r.get("id") if isinstance(r.get("id"), str) else None
           for r in rules]
    counts = Counter(i for i in ids if i)
    return [i if i and "." not in i and counts[i] == 1 else str(n)
            for n, i in enumerate(ids)]


def _armed_rewards_by_position(rules, rewards) -> Dict[int, ResolvedReward]:
    """The armed reward of each enabled rule, by its position in ``rules``.
    The rewards list the enabled rules in order (``resolve_rule_rewards``);
    a list that does not line up is not used."""
    enabled = [n for n, r in enumerate(rules) if r.get("enabled", True)]
    if len(enabled) != len(rewards):
        return {}
    out = {}
    for n, reward in zip(enabled, rewards):
        if str(rules[n].get("id", rules[n].get("template", "?"))) \
                != reward.rule_id:
            return {}
        out[n] = reward
    return out


def not_in_effect_fields(rule: Mapping[str, Any]) -> set:
    """The flattened fields of one completed rule (``"seed"``,
    ``"debias.min"``, ...) that have no effect, because another field of the
    rule switches them off (owner, docs/decisions/0283). Each case follows
    the code that reads the field (``reward_dispenser``, ``first_reward``,
    ``rules_engine``):

      - a disabled rule: every field but ``enabled``;
      - a well rule: ``nonstem_reward_prob`` unless the credential is
        ``choice``; the ``debias`` block under ``choice``; in an active
        debias, ``min`` / ``max`` in "fixed" mode and ``n`` in any other
        ("uniform"); ``seed`` and ``debias.seed`` when nothing random is
        drawn (only the non-stem roll under ``choice`` below 1 and a
        "uniform" cap draw are), and ``debias.seed`` when the rule's own
        ``seed`` is set (a drawn roll with no rule seed uses ``debias.seed``,
        even under ``choice``); ``first_reward_on`` / ``first_reward_max_topups``
        with ``first_reward`` off;
      - a prime rule: ``rearm_refractory_ms`` with ``rearm_on_exit`` off.

    A field whose own value means "off" (``max_topups`` 0, ...) is not
    listed."""
    fields = set(_flatten({k: v for k, v in rule.items() if k != "id"}, ""))
    if not rule.get("enabled", True):
        return fields - {"enabled"}
    off: set = set()
    template = rule.get("template")
    if template == WELL_TEMPLATE:
        credential = str(rule.get("credential", _CHOICE))
        try:
            prob = float(rule.get("nonstem_reward_prob", 1.0))
        except (TypeError, ValueError):
            prob = 1.0
        debias = rule.get(DEBIAS_KEY) or {}
        if not isinstance(debias, dict):
            debias = {}
        debias_rows = {f for f in fields
                       if f == DEBIAS_KEY or f.startswith(f"{DEBIAS_KEY}.")}
        debias_on = bool(debias) and credential != _CHOICE
        if credential != _CHOICE:
            off.add("nonstem_reward_prob")
        else:
            off |= debias_rows
        uniform = debias_on and str(debias.get("mode", _FIXED)) != _FIXED
        if debias_on:
            off |= ({f"{DEBIAS_KEY}.n"} if uniform
                    else {f"{DEBIAS_KEY}.min", f"{DEBIAS_KEY}.max"})
        drawn = (credential == _CHOICE and prob < 1.0) or uniform
        if not drawn:
            off |= {"seed", f"{DEBIAS_KEY}.seed"}
        elif rule.get("seed") is not None:
            off.add(f"{DEBIAS_KEY}.seed")
        else:
            # The generator falls back to the debias seed even with the cap off.
            off.discard(f"{DEBIAS_KEY}.seed")
        if not rule.get("first_reward", False):
            off |= set(FIRST_REWARD_SUBFIELDS)
    elif template == PRIME_TEMPLATE:
        if not rule.get("rearm_on_exit", True):
            off.add("rearm_refractory_ms")
    return off & fields


def _settings_rows(built_config: Mapping[str, Any], *,
                   rewards: Sequence[ResolvedReward],
                   limit: Optional[Mapping[str, Any]],
                   tab: bool) -> Tuple[List[Dict[str, Any]], set]:
    """``(rows, settings with no effect)`` both positions share (the roster
    rows are added by :func:`files_settings`). Under Tab (``tab``) a setting
    set from an editor box, the session limit and each armed reward say
    ``tab``; the rest says ``rules.json``."""
    active, defaults, rules = _profile_parts(built_config)
    rows: List[Dict[str, Any]] = []
    off = {f"defaults.{k}" for k in DEFAULTS_COPIED_INTO_RULES}
    if not tab:
        off.add(ROSTER_DAILY_WATER_ML)

    def add(setting: str, value, source: str) -> None:
        rows.append({"setting": setting, "value": _plain(value),
                     "source": source})

    if active is not None:
        add(ACTIVE_PROFILE_SETTING, active, SOURCE_TAB)
    for path, val in _flatten(defaults, "defaults.").items():
        add(path, val, SOURCE_RULES)
    if limit is not None:
        for key in ("max_rewards", "max_minutes"):
            add(f"session_limit.{key}", limit.get(key),
                SOURCE_TAB if tab else SOURCE_RULES)

    armed = _armed_rewards_by_position(rules, rewards)
    for n, (rule, key) in enumerate(zip(rules, _rule_keys(rules))):
        fields = {f: (v, SOURCE_TAB if tab and rules_tab.has_box(rule, f)
                      else SOURCE_RULES)
                  for f, v in _flatten(
                      {k: v for k, v in rule.items() if k != "id"},
                      "").items()}
        reward = armed.get(n)
        if reward is not None:
            if tab:
                src = SOURCE_TAB
            elif reward.source == REWARD_SOURCE_ROSTER:
                src = SOURCE_ROSTER
            else:
                src = SOURCE_RULES
            fields["reward_ul"] = (reward.reward_ul, src)
            fields["pulse_ms"] = (reward.pulse_ms, src)
        for field, (val, src) in fields.items():
            add(f"rules.{key}.{field}", val, src)
        off |= {f"rules.{key}.{f}" for f in not_in_effect_fields(rule)}
    return rows, off


def prepared_rows(config: dict, limit: Optional[dict]) -> list:
    """Preparation has already sized each enabled rule in its own copy.
    There is no second roster override or editor pass (ADR-0289)."""
    rows, off = _settings_rows(config, rewards=(), limit=limit, tab=False)
    for row in rows:
        if row["setting"] == ACTIVE_PROFILE_SETTING:
            row["source"] = "selection"
    return mark_not_in_effect(rows, off)


def files_settings(built_config: Optional[Mapping[str, Any]], *,
                   rewards: Sequence[ResolvedReward],
                   limit: Optional[Mapping[str, Any]] = None,
                   roster_reward_ul: Optional[float] = None,
                   roster_daily_water_ml: Optional[float] = None
                   ) -> Optional[Dict[str, Any]]:
    """``{"settings_from": "files", "settings": rows}`` for a shaping session
    (see the module docstring), or None when ``built_config`` is None
    (rules.json did not load).

    ``built_config`` is what the running engine was built from (completed),
    with
    ``active_profile`` set (``RulesView.archived_config``); ``rewards`` the
    rewards sized at Arm; ``limit`` the limit in force (``{max_rewards, max_minutes}``) or None;
    ``roster_reward_ul`` / ``roster_daily_water_ml`` the rat's two roster
    cells. Nothing given is modified."""
    if built_config is None:
        return None
    rows, off = _settings_rows(built_config, rewards=rewards, limit=limit,
                               tab=False)
    for setting, value in ((ROSTER_REWARD_UL, roster_reward_ul),
                           (ROSTER_DAILY_WATER_ML, roster_daily_water_ml)):
        rows.append({"setting": setting, "value": _plain(value),
                     "source": SOURCE_ROSTER})
    return {"settings_from": SETTINGS_FROM_FILES,
            "settings": mark_not_in_effect(rows, off)}


def tab_settings(built_config: Optional[Mapping[str, Any]], *,
                 rewards: Sequence[ResolvedReward],
                 limit: Optional[Mapping[str, Any]] = None
                 ) -> Optional[Dict[str, Any]]:
    """``{"settings_from": "tab", "settings": rows}`` for a shaping session
    armed under "Settings from: Tab" (docs/decisions/0281), or None when
    ``built_config`` is None.

    ``built_config`` is the completed rules the engine was built from at
    Arm, the active profile's rules taken from the editor's boxes. The rows
    are those of :func:`files_settings` with these sources (owner): a
    setting the editor has a box for (:func:`rules_tab.has_box`), the
    session limit and each armed reward say ``tab``; a setting with no box
    (the defaults block, a rule's template, its seeds, a landmark) says
    ``rules.json``; ``rules.active_profile`` stays ``tab``. There are no
    ``animals.*`` rows: the roster is not used under Tab."""
    if built_config is None:
        return None
    rows, off = _settings_rows(built_config, rewards=rewards, limit=limit,
                               tab=True)
    return {"settings_from": SETTINGS_FROM_TAB,
            "settings": mark_not_in_effect(rows, off)}
