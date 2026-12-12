"""
rules_settings.py - the settings a Rules Shaping session runs with, with where
each value comes from (pure core; docs/decisions/0280).

The rows feed the bundle's ``config/session_settings_used.json``
(docs/decisions/0277), the same file a Phase 3 session writes, with
``session_mode`` ``rules``. Until the Rules tab gets its "Settings from"
switch (WP-4M8d3) every shaping session runs on "Files": ``rules.json`` as the
tab loaded it, the profile picked in the Phase dropdown, and the rat's roster
reward. The rows, in order:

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
    ``rules.json``; ``reward_ul`` is null for a typed width. (The non-stem
    probability is the written value: the Rules tab's "Apply" does not change
    the running rule today; WP-4M8d3 replaces that control.)
    A rule whose id is missing, contains a dot or is shared with another rule
    is listed under its position in the profile instead (``rules.0``, ...).
  - ``animals.reward_ul`` / ``animals.daily_water_ml``: the armed rat's roster
    cells, source ``animals.json`` (null when blank), as in a Phase 3 record.

Pure and stdlib-only. Headless tests: python -m unittest tests.test_rules_settings
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence

from tmaze.core.phase3.phase3_config import (
    ROSTER_DAILY_WATER_ML, ROSTER_REWARD_UL, SOURCE_ROSTER, SOURCE_TAB)
from tmaze.core.rules_engine import REWARD_SOURCE_ROSTER, ResolvedReward
from tmaze.core.session.settings_used import SETTINGS_FROM_FILES

# Where a shaping value came from: rules.json as the Rules tab loaded it.
SOURCE_RULES = "rules.json"

ACTIVE_PROFILE_SETTING = "rules.active_profile"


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
    active, defaults, rules = _profile_parts(built_config)
    rows: List[Dict[str, Any]] = []

    def add(setting: str, value, source: str) -> None:
        rows.append({"setting": setting, "value": _plain(value),
                     "source": source})

    if active is not None:
        add(ACTIVE_PROFILE_SETTING, active, SOURCE_TAB)
    for path, val in _flatten(defaults, "defaults.").items():
        add(path, val, SOURCE_RULES)
    if limit is not None:
        for key in ("max_rewards", "max_minutes"):
            add(f"session_limit.{key}", limit.get(key), SOURCE_RULES)

    armed = _armed_rewards_by_position(rules, rewards)
    for n, (rule, key) in enumerate(zip(rules, _rule_keys(rules))):
        fields = {f: (v, SOURCE_RULES) for f, v in _flatten(
            {k: v for k, v in rule.items() if k != "id"}, "").items()}
        reward = armed.get(n)
        if reward is not None:
            src = (SOURCE_ROSTER if reward.source == REWARD_SOURCE_ROSTER
                   else SOURCE_RULES)
            fields["reward_ul"] = (reward.reward_ul, src)
            fields["pulse_ms"] = (reward.pulse_ms, src)
        for field, (val, src) in fields.items():
            add(f"rules.{key}.{field}", val, src)

    add(ROSTER_REWARD_UL, roster_reward_ul, SOURCE_ROSTER)
    add(ROSTER_DAILY_WATER_ML, roster_daily_water_ml, SOURCE_ROSTER)
    return {"settings_from": SETTINGS_FROM_FILES, "settings": rows}
