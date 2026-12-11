"""
phase3_config.py - config-driven parameters for host-owned Phase 3 (pure core).

Phase 3's reward, cue, and sequence knobs used to be hardcoded frozen dataclasses
(`Phase3Config` / `CueParams` / `TrialConfig`) plus ephemeral Tk vars that reset
every launch, unlike the Rules engine which is fully driven by a versioned
`rules.json` with load/validate/write-back (docs/decisions/0031). This core closes
that gap for Phase 3 (FW-0024): a versioned `host/phase3.json` with three
sections, loaded with defaults that reproduce today's behavior, validated before
use, and written back from the Phase 3 tab's "Save settings" button.

Layering (like `rules_engine`'s editor support): this is a PURE core - it reads /
merges / validates / resolves the config dict and builds the three frozen
dataclasses, but does no Tk / file-watching / arming. The thin Phase 3 controller
shell owns the file path, the load-at-startup, the Save/Reload buttons, and
applying the resolved values on arm.

Division of the sections (see docs/decisions/0070):
  - ``reward`` (port, pulse_ms, max_topups, reward_incorrect) and ``cue``
    (choice/return enabled, require_up_stem, min_confidence, and the session's
    cue ``stimulus`` - tone or AM noise - with its two AM rates; ADR-0222) are
    operator knobs, editable from the tab and persisted by Save. The AM rates
    themselves are hand-edited here (shown in the tab's labels).
  - ``sequence`` (max_trials, block_size, max_same_run, tone Hz, high_tone_is_left,
    seed) holds the SCIENTIFIC schedule parameters. These are hand-edited in
    `phase3.json` only (shown read-only in the tab) so the balancing / tone
    identities are deliberate, not fat-fingered mid-session. ``seed`` is optional:
    null/absent -> a fresh random seed each launch (reproducible only within a
    session); an integer pins the schedule across launches.
  - ``session_cap`` (enabled, max_trials, max_minutes, water_at_chance_fraction)
    ends cueing/reward after N scored trials or M minutes since Session Start
    (docs/decisions/0190) and sizes the per-animal reward (docs/decisions/0191).
    Scientific like ``sequence``: hand-edited, shown read-only.

Defaults are DERIVED from the dataclass defaults below, so the config can never
silently drift from the code's built-in behavior. Missing keys fall back to those
defaults; unknown keys are preserved on round-trip by the loader, which stays
tolerant because archived bundle copies carry archive-only keys. The live
``host/phase3.json`` is checked strictly (``validate_phase3_config(...,
strict_keys=True)``): a key the code does not know is rejected so a typo cannot
silently run on a default (docs/decisions/0243).

Pure and stdlib-only (json). Headless tests: python -m unittest test_phase3_config.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from tmaze.core.cue_command import CueStimulus, make_stimulus
from tmaze.core.cue_gate import CueParams
from tmaze.core.phase3.alternation import AlternationBlockConfig
from tmaze.core.phase3.debias import DebiasBlockConfig
from tmaze.core.phase3.probe_blocks import ProbeBlockConfig
from tmaze.core.phase3.phase3_task import Phase3Config
from tmaze.core.phase3.session_cap import SessionCapConfig
from tmaze.core.phase3.trial_sequence import (
    GEN_BALANCED, GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS, TrialConfig,
)
from tmaze.core.reward.reward_dispatcher import DEFAULT_GLOBAL_MIN_INTERVAL_MS

# Default number of lick top-ups at the well after the correct-choice prime
# (ADR-0069). Not a field on Phase3Config (it belongs to the WellDispenser the
# controller builds), so it is named here as the single default the config +
# the tab both start from.
DEFAULT_MAX_TOPUPS = 3

# A pinned seed is normalised to 32 bits so it round-trips in a stable range in
# phase3.json. The sequence PRNG (trial_sequence, random.Random since ADR-0140)
# accepts any int, so this mask is just a config-surface convention now.
_SEED_MASK = 0xFFFFFFFF

# The config sections; any other top-level key (``_schema``, ...) is left
# untouched on load/merge/save so the file can carry its own documentation.
# ``session_cap`` (docs/decisions/0190) joined the original three; like
# ``sequence`` it is a scientific setting: hand-edited, shown read-only.
_SECTIONS = ("reward", "cue", "sequence", "session_cap")

# Sub-sections of ``sequence`` whose keys are checked too (docs/decisions/0243).
_NESTED_BLOCKS = ("debias_blocks", "alternation_blocks", "probe_blocks")

# The settings a per-rat cued preset may replace, as dotted paths
# (docs/decisions/0274). Adding one is a package of its own.
PRESET_KEYS = frozenset({
    "cue.stimulus", "cue.am_fast_hz", "cue.am_slow_hz",
    "sequence.high_tone_hz", "sequence.low_tone_hz",
    "sequence.probe_blocks.windows", "sequence.probe_blocks.block_len",
    "session_cap.enabled", "session_cap.max_trials", "session_cap.max_minutes",
})
_FIELD_SUFFIX, _SOURCE_SUFFIX = "_field", "_source"

# Keys the strict check accepts although default_config() has no such key:
# documentation blocks anywhere, and the keys only the bundle's archived copy
# carries (the resolved reward pulse, ADR-0223; the resolved cue mapping,
# ADR-0243; each value a cued preset replaced, docs/decisions/0275), so an
# archived config can be dropped back in as host/phase3.json.
_DOC_KEYS = frozenset({"_schema", "_note"})
_ARCHIVE_ONLY_KEYS = frozenset({
    "reward.pulse_ms_field", "reward.pulse_ms_source",
    "sequence.high_tone_is_left_field", "sequence.high_tone_is_left_source",
    "sequence.probe_blocks.enabled_field",
    "sequence.probe_blocks.enabled_source",
}) | frozenset(key + suffix for key in PRESET_KEYS
               for suffix in (_FIELD_SUFFIX, _SOURCE_SUFFIX))

# The settings the running task reads every frame or every reward, so a
# mid-session change applies at once: the cue-gate fields (tab), the reward gap
# and the session cap limits (file-only, so changed by a mid-session Reload).
# Everything else applies only at the next arm (docs/decisions/0210, 0243).
LIVE_APPLIED_KEYS = frozenset({
    "cue.choice_enabled", "cue.return_enabled", "cue.require_up_stem",
    "cue.min_confidence", "reward.min_interval_ms",
    "session_cap.enabled", "session_cap.max_trials", "session_cap.max_minutes",
})

# A short, self-describing block written into a fresh phase3.json so the file
# explains itself (mirrors rules.json's ``_schema``). Preserved on round-trip.
_SCHEMA = {
    "note": ("Host-owned Phase 3 config (FW-0024, ADR-0070). Do not delete this "
             "file: Phase 3 will not arm without it (docs/decisions/0271). "
             "'reward' + 'cue' + the sequence "
             "'generator'/'debias_blocks'/'alternation_blocks' are editable from "
             "the Phase 3 tab (Save settings); the rest of 'sequence' holds "
             "scientific schedule params - hand-edit here only. seed: null = fresh "
             "random each launch, an integer pins the schedule. generator: "
             "'balanced' (counterbalanced, default), 'debias_blocks' "
             "(counterbalanced + closed-loop side-bias corrective blocks; params in "
             "'debias_blocks'), or 'intervention_blocks' (counterbalanced + the "
             "'enabled' interventions in 'debias_blocks' and/or 'alternation_blocks' "
             "run concurrently, one active at a time). 'probe_blocks' adds "
             "unrewarded, internally-counterbalanced probe blocks (block_len trials) "
             "AUTO-triggered by the first correct choice at or after a random start "
             "drawn inside each 'windows' initiation range; they work under ANY "
             "generator and read out latent cue->side knowledge (docs/decisions/"
             "0115-probe, 0134, 0233). 'session_cap' ends "
             "cueing/reward after max_trials SCORED trials or max_minutes since "
             "Session Start, whichever comes first (soft stop: the operator still "
             "clicks Stop; docs/decisions/0190); water_at_chance_fraction sizes the "
             "per-animal reward from animals.json daily_water_ml "
             "(docs/decisions/0191). Hand-edit here only. cue.stimulus: 'tone' "
             "(HIGH/LOW tones from sequence.high_tone_hz/low_tone_hz) or "
             "'am_noise' (amplitude-modulated white noise; HIGH = cue.am_fast_hz, "
             "LOW = cue.am_slow_hz, 1-128 Hz, up to 3 decimals; needs firmware "
             "protocol 11+). Chosen per session on the Phase 3 tab, locked while "
             "armed (docs/decisions/0222). reward.min_interval_ms: the shortest "
             "gap between two Phase 3 reward pulses (hand-edit here only; "
             "docs/decisions/0243). Unknown keys are rejected, so a typo stops "
             "the tab from arming instead of running on a default."),
}


def default_config() -> dict:
    """A fresh config dict with every section at its built-in default.

    Values are read off the frozen dataclass defaults (`Phase3Config` /
    `CueParams` / `TrialConfig`) so this can never drift from the code's default
    behavior, plus ``max_topups`` (a WellDispenser knob) and an optional ``seed``.
    Includes the ``_schema`` doc block so a first Save writes a self-explaining
    file.
    """
    pc, cp, tc, db = Phase3Config(), CueParams(), TrialConfig(), DebiasBlockConfig()
    al = AlternationBlockConfig()
    pb = ProbeBlockConfig()
    sc = SessionCapConfig()
    st = CueStimulus()
    return {
        "_schema": dict(_SCHEMA),
        "reward": {
            "port": pc.reward_port,
            "pulse_ms": pc.reward_pulse_ms,
            "max_topups": DEFAULT_MAX_TOPUPS,
            "reward_incorrect": pc.reward_incorrect,
            # Phase 3's own reward backstop (docs/decisions/0243); it used to
            # be inherited from rules.json. Same 500 ms as before.
            "min_interval_ms": DEFAULT_GLOBAL_MIN_INTERVAL_MS,
        },
        "cue": {
            "choice_enabled": cp.choice_enabled,
            "return_enabled": cp.return_enabled,
            "require_up_stem": cp.require_up_stem,
            "min_confidence": cp.min_confidence,
            # Cue stimulus for the session (docs/decisions/0222): "tone" or
            # "am_noise". The two AM rates stand in for HIGH (fast) / LOW (slow).
            "stimulus": st.kind,
            "am_fast_hz": st.am_fast_hz,
            "am_slow_hz": st.am_slow_hz,
        },
        "sequence": {
            "max_trials": tc.max_trials,
            "block_size": tc.block_size,
            "max_same_run": tc.max_same_run,
            "max_alt_run": tc.max_alt_run,
            "high_tone_is_left": tc.high_tone_is_left,
            "high_tone_hz": tc.high_tone_hz,
            "low_tone_hz": tc.low_tone_hz,
            "seed": None,
            # Trial-sequence generator + the closed-loop block params it uses. The
            # side-bias params ("debias_blocks") apply under "debias_blocks" or, when
            # "enabled", under "intervention_blocks"; the de-alternation params
            # ("alternation_blocks") apply only under "intervention_blocks" when
            # "enabled" (see debias.py, alternation.py, intervention_stack.py, ADR).
            "generator": tc.generator,
            "debias_blocks": {
                "enabled": True,
                "window": db.window,
                "min_errors": db.min_errors,
                "trigger_bias": db.trigger_bias,
                "exit_consecutive": db.exit_consecutive,
                "max_block_len": db.max_block_len,
                "signal": db.signal,
                "alt_veto_rate": db.alt_veto_rate,
            },
            "alternation_blocks": {
                "enabled": True,
                "window": al.window,
                "min_samples": al.min_samples,
                "trigger_rate": al.trigger_rate,
                "exit_repeats_per_side": al.exit_repeats_per_side,
                "max_block_len": al.max_block_len,
                "signal": al.signal,
            },
            # Unrewarded probe blocks (docs/decisions/0115-probe, trigger per
            # docs/decisions/0134): a short block where the cue plays and the choice
            # is scored but no reward is given, to read out latent cue->side
            # knowledge vs reinforced performance. AUTO-triggered by a correct choice
            # inside a "context window": in each trial-number range in ``windows``,
            # the first correct choice on a NORMAL trial withholds reward and starts a
            # ``block_len`` unrewarded block on the following trials. Works under ANY
            # generator (orthogonal to the intervention stack). Derived from the
            # dataclass default (enabled False, no windows) so default_config mirrors
            # a bare TrialConfig (no drift; test_phase3_config). The live
            # host/phase3.json turns it on and sets the windows.
            "probe_blocks": {
                "enabled": pb.enabled,
                "block_len": pb.block_len,
                "windows": [list(w) for w in pb.windows],
            },
        },
        # Session cap (docs/decisions/0190): N scored trials or M minutes since
        # Session Start, whichever first, then a soft stop (no cue / no reward,
        # operator clicks Stop). ``water_at_chance_fraction`` feeds the per-animal
        # reward-volume rule (docs/decisions/0191). Derived from the dataclass
        # default so this can't drift from session_cap.py.
        "session_cap": {
            "enabled": sc.enabled,
            "max_trials": sc.max_trials,
            "max_minutes": sc.max_minutes,
            "water_at_chance_fraction": sc.water_at_chance_fraction,
        },
    }


def load_phase3_config(path: str) -> dict:
    """Load ``path`` merged over the built-in defaults; defaults if it is absent.

    A present file's known section keys OVERRIDE the defaults (missing keys fall
    back), and any extra top-level keys (e.g. ``_schema``) are carried through.
    Raises ``ValueError`` if the file is not a JSON object; a JSON syntax error
    propagates as ``json.JSONDecodeError`` for the caller to surface. This does
    NOT validate values - call :func:`validate_phase3_config` for that.
    """
    cfg = default_config()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return cfg
    if not isinstance(raw, dict):
        raise ValueError("phase3.json must be a JSON object")
    for sec in _SECTIONS:
        val = raw.get(sec)
        if isinstance(val, dict):
            cfg[sec].update(val)
    for key, val in raw.items():          # preserve _schema + any unknown keys
        if key not in _SECTIONS:
            cfg[key] = val
    return cfg


def save_phase3_config(path: str, config: dict) -> None:
    """Write ``config`` back to ``path`` (pretty-printed), round-tripping
    :func:`load_phase3_config`. Callers mutate only the edited keys in place, so
    the ``_schema`` block and any untouched keys are preserved. Validate BEFORE
    calling this (mirrors docs/decisions/0031)."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")


def with_reward_pulse_used(config: dict, pulse_ms: int, source: str) -> dict:
    """A copy of ``config`` whose ``reward.pulse_ms`` is the pulse the session
    actually armed with, for the bundle's ``config/phase3.json``.

    A per-animal reward in animals.json (docs/decisions/0191) overrides the tab's
    Pulse field, so the field value alone would contradict the trial-CSV header
    and the manifest. The ignored field value is kept as ``pulse_ms_field`` and
    the deciding rule as ``pulse_ms_source`` ("config" when the field was used).
    The input is not modified. See docs/decisions/0223."""
    out = json.loads(json.dumps(config))
    reward = out.get("reward")
    if not isinstance(reward, dict):
        reward = {}
        out["reward"] = reward
    reward["pulse_ms_field"] = reward.get("pulse_ms")
    reward["pulse_ms"] = int(pulse_ms)
    reward["pulse_ms_source"] = str(source)
    return out


def preset_source(preset_name: str) -> str:
    """The ``<key>_source`` text of a value a cued preset set."""
    return f"preset:{preset_name}"


def with_preset_used(config: dict, preset_name: str,
                     values: Dict[str, Any]) -> dict:
    """A copy of ``config`` with the values a cued preset set, for the bundle's
    ``config/phase3.json`` (docs/decisions/0275).

    ``values`` maps each dotted key the preset set to the value the session
    used. As for the reward pulse (:func:`with_reward_pulse_used`), the value
    it replaced - phase3.json's, or the tab's for the cue type - is kept as
    ``<key>_field`` and the deciding rule as ``<key>_source``
    (``preset:<name>``). An empty ``values`` returns an unchanged copy. The
    input is not modified."""
    out = json.loads(json.dumps(config))
    for path, value in sorted(values.items()):
        *parents, leaf = path.split(".")
        node = out
        for part in parents:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[leaf + _FIELD_SUFFIX] = node.get(leaf)
        node[leaf] = json.loads(json.dumps(value))
        node[leaf + _SOURCE_SUFFIX] = preset_source(preset_name)
    return out


# The ``probe_blocks.enabled_source`` of every session since the Phase 3 tab's
# "Probe this session" tick decides the probe (docs/decisions/0276).
PROBE_TICK_SOURCE = "tab:probe_this_session"


def with_probe_tick_used(config: dict, probe_on: bool) -> dict:
    """A copy of ``config`` whose ``sequence.probe_blocks.enabled`` is the
    Phase 3 tab's "Probe this session" tick as armed, for the bundle's
    ``config/phase3.json`` (docs/decisions/0276). phase3.json's own value is
    kept as ``enabled_field`` and :data:`PROBE_TICK_SOURCE` as
    ``enabled_source``, as for the reward pulse. The input is not modified."""
    out = json.loads(json.dumps(config))
    seq = out.get("sequence")
    if not isinstance(seq, dict):
        seq = {}
        out["sequence"] = seq
    pb = seq.get("probe_blocks")
    if not isinstance(pb, dict):
        pb = {}
        seq["probe_blocks"] = pb
    pb["enabled_field"] = pb.get("enabled")
    pb["enabled"] = bool(probe_on)
    pb["enabled_source"] = PROBE_TICK_SOURCE
    return out


def with_cue_mapping_used(config: dict, high_tone_is_left: bool,
                          source: str) -> dict:
    """A copy of ``config`` whose ``sequence.high_tone_is_left`` is the cue->side
    mapping the session actually ran with, for the bundle's
    ``config/phase3.json``.

    A per-animal value in animals.json (docs/decisions/0186) overrides the
    file's default, so - like the reward pulse (:func:`with_reward_pulse_used`)
    - the overridden value is kept as ``high_tone_is_left_field`` and the
    deciding rule as ``high_tone_is_left_source``. The input is not modified.
    See docs/decisions/0243."""
    out = json.loads(json.dumps(config))
    seq = out.get("sequence")
    if not isinstance(seq, dict):
        seq = {}
        out["sequence"] = seq
    seq["high_tone_is_left_field"] = seq.get("high_tone_is_left")
    seq["high_tone_is_left"] = bool(high_tone_is_left)
    seq["high_tone_is_left_source"] = str(source)
    return out


def check_unknown_keys(config: dict) -> None:
    """Raise ``ValueError`` naming every key the code does not know.

    Checks the top level, the four sections and the ``sequence`` sub-blocks
    (``debias_blocks`` / ``alternation_blocks`` / ``probe_blocks``) against
    :func:`default_config`. Documentation keys (``_schema`` / ``_note``) and
    the archive-only keys are accepted. Only the live ``host/phase3.json`` is
    checked this way (docs/decisions/0243); archived bundle copies are read
    tolerantly by :func:`load_phase3_config`."""
    ref = default_config()
    unknown: list = []

    def walk(raw, known, prefix):
        for key, val in raw.items():
            path = f"{prefix}{key}"
            if key in _DOC_KEYS or path in _ARCHIVE_ONLY_KEYS:
                continue
            if key not in known:
                unknown.append(path)
                continue
            descend = (prefix == "" and key in _SECTIONS) or (
                prefix == "sequence." and key in _NESTED_BLOCKS)
            if descend and isinstance(val, dict) and isinstance(known[key], dict):
                walk(val, known[key], f"{path}.")

    walk(config, ref, "")
    if unknown:
        raise ValueError("phase3.json has unknown key(s): " + ", ".join(unknown)
                         + " (a typo? see docs/decisions/0243)")


def config_changes(before: dict, after: dict) -> list:
    """The leaf values that differ between two configs, as sorted
    ``(dotted_key, old, new)`` tuples (``None`` for a key one side lacks).

    Used to auto-note a mid-session Phase 3 edit (docs/decisions/0243).
    Documentation blocks are ignored."""
    out: list = []

    def walk(a, b, prefix):
        for key in sorted(set(a) | set(b), key=str):
            if key in _DOC_KEYS:
                continue
            va, vb = a.get(key), b.get(key)
            path = f"{prefix}{key}"
            if isinstance(va, dict) and isinstance(vb, dict):
                walk(va, vb, f"{path}.")
            elif va != vb:
                out.append((path, va, vb))

    walk(before or {}, after or {}, "")
    return out


# ------------------------------------------------------------------ resolvers
# Each builds a frozen dataclass (or scalar) from the config dict, coercing types
# and range-checking. They raise ValueError/TypeError on malformed input so a
# caller can reject an edit before it reaches disk or the actuation thread.

def to_phase3_config(config: dict) -> Phase3Config:
    """Build the task-policy `Phase3Config` (reward port / pulse / incorrect)."""
    r = config.get("reward", {})
    pulse = int(r.get("pulse_ms", 500))
    if pulse <= 0:
        raise ValueError("reward.pulse_ms must be > 0")
    port = int(r.get("port", 2))
    return Phase3Config(reward_incorrect=bool(r.get("reward_incorrect", False)),
                        reward_port=port, reward_pulse_ms=pulse)


def reward_max_topups(config: dict) -> int:
    """Max lick top-ups at the well after the prime (>= 0; 0 = none)."""
    n = int(config.get("reward", {}).get("max_topups", DEFAULT_MAX_TOPUPS))
    if n < 0:
        raise ValueError("reward.max_topups must be >= 0")
    return n


def reward_min_interval_ms(config: dict) -> int:
    """Phase 3's reward backstop: the shortest gap (ms) between two accepted
    reward pulses (>= 0; 0 = no backstop). Missing -> the 500 ms default.
    Before docs/decisions/0243 this came from rules.json."""
    raw = config.get("reward", {}).get("min_interval_ms",
                                       DEFAULT_GLOBAL_MIN_INTERVAL_MS)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) \
            or raw != int(raw):
        raise ValueError("reward.min_interval_ms must be a whole number of ms")
    n = int(raw)
    if n < 0:
        raise ValueError("reward.min_interval_ms must be >= 0")
    return n


def to_cue_params(config: dict) -> CueParams:
    """Build the positional-cue `CueParams` (enables + confidence + up-stem)."""
    c = config.get("cue", {})
    mc = float(c.get("min_confidence", 0.0))
    if not 0.0 <= mc <= 1.0:
        raise ValueError("cue.min_confidence must be in [0, 1]")
    return CueParams(choice_enabled=bool(c.get("choice_enabled", True)),
                     return_enabled=bool(c.get("return_enabled", True)),
                     min_confidence=mc,
                     require_up_stem=bool(c.get("require_up_stem", True)))


def to_cue_stimulus(config: dict) -> CueStimulus:
    """Build + validate the session's `CueStimulus` from the ``cue`` section
    (missing keys fall back to tones at 32 / 2 Hz; docs/decisions/0222)."""
    c = config.get("cue", {})
    d = CueStimulus()
    return make_stimulus(str(c.get("stimulus", d.kind)),
                         c.get("am_fast_hz", d.am_fast_hz),
                         c.get("am_slow_hz", d.am_slow_hz))


def _to_debias_config(d: dict) -> DebiasBlockConfig:
    """Build + range-check the closed-loop `DebiasBlockConfig` from the
    ``sequence.debias_blocks`` sub-section (missing keys fall back to defaults)."""
    db = DebiasBlockConfig()
    window = int(d.get("window", db.window))
    min_errors = int(d.get("min_errors", db.min_errors))
    trigger_bias = float(d.get("trigger_bias", db.trigger_bias))
    exit_consecutive = int(d.get("exit_consecutive", db.exit_consecutive))
    max_block_len = int(d.get("max_block_len", db.max_block_len))
    signal = str(d.get("signal", db.signal))
    alt_veto_rate = float(d.get("alt_veto_rate", db.alt_veto_rate))
    if window <= 0:
        raise ValueError("sequence.debias_blocks.window must be > 0")
    if not 0 < min_errors <= window:
        raise ValueError("sequence.debias_blocks.min_errors must be in (0, window]")
    if not 0.0 <= trigger_bias <= 1.0:
        raise ValueError("sequence.debias_blocks.trigger_bias must be in [0, 1]")
    if exit_consecutive <= 0:
        raise ValueError("sequence.debias_blocks.exit_consecutive must be > 0")
    if max_block_len <= 0:
        raise ValueError("sequence.debias_blocks.max_block_len must be > 0")
    if not 0.0 <= alt_veto_rate <= 1.0:      # 0 = veto off (ADR-0149)
        raise ValueError("sequence.debias_blocks.alt_veto_rate must be in [0, 1]")
    return DebiasBlockConfig(window=window, min_errors=min_errors,
                             trigger_bias=trigger_bias,
                             exit_consecutive=exit_consecutive,
                             max_block_len=max_block_len, signal=signal,
                             alt_veto_rate=alt_veto_rate)


def _to_alternation_config(d: dict) -> AlternationBlockConfig:
    """Build + range-check the closed-loop `AlternationBlockConfig` from the
    ``sequence.alternation_blocks`` sub-section (missing keys fall back to
    defaults). The success exit is the two-sided ``exit_repeats_per_side`` gate
    (ADR-0129), capped by ``max_block_len``."""
    al = AlternationBlockConfig()
    window = int(d.get("window", al.window))
    min_samples = int(d.get("min_samples", al.min_samples))
    trigger_rate = float(d.get("trigger_rate", al.trigger_rate))
    exit_repeats_per_side = int(
        d.get("exit_repeats_per_side", al.exit_repeats_per_side))
    max_block_len = int(d.get("max_block_len", al.max_block_len))
    signal = str(d.get("signal", al.signal))
    if window <= 0:
        raise ValueError("sequence.alternation_blocks.window must be > 0")
    if not 0 < min_samples <= window:
        raise ValueError(
            "sequence.alternation_blocks.min_samples must be in (0, window]")
    if not 0.0 <= trigger_rate <= 1.0:
        raise ValueError(
            "sequence.alternation_blocks.trigger_rate must be in [0, 1]")
    if max_block_len <= 0:
        raise ValueError("sequence.alternation_blocks.max_block_len must be > 0")
    if not 0 < exit_repeats_per_side <= max_block_len:
        raise ValueError(
            "sequence.alternation_blocks.exit_repeats_per_side must be in "
            "(0, max_block_len]")
    return AlternationBlockConfig(
        window=window, min_samples=min_samples, trigger_rate=trigger_rate,
        exit_repeats_per_side=exit_repeats_per_side,
        max_block_len=max_block_len, signal=signal)


def _to_probe_config(d: dict) -> ProbeBlockConfig:
    """Build + range-check the unrewarded-probe `ProbeBlockConfig` from the
    ``sequence.probe_blocks`` sub-section (missing keys fall back to defaults).
    ``block_len`` must be > 0; there is no upper bound beyond the session length
    (a probe that runs off the end simply ends with the session). ``windows`` is a
    list of ``[start, end]`` inclusive 1-based trial-number initiation ranges (each
    ``1 <= start <= end``): a random start trial is drawn in each, and the first
    correct choice at or after it arms a probe (docs/decisions/0134, 0233); an
    empty list means the feature never fires."""
    pb = ProbeBlockConfig()
    enabled = bool(d.get("enabled", pb.enabled))
    block_len = int(d.get("block_len", pb.block_len))
    if block_len <= 0:
        raise ValueError("sequence.probe_blocks.block_len must be > 0")
    windows: list = []
    for w in d.get("windows", list(pb.windows)):
        try:
            start, end = int(w[0]), int(w[1])
        except (TypeError, ValueError, IndexError):
            raise ValueError(
                "sequence.probe_blocks.windows entries must be [start, end] pairs")
        if not (1 <= start <= end):
            raise ValueError(
                "sequence.probe_blocks.windows needs 1 <= start <= end "
                f"(got [{start}, {end}])")
        windows.append((start, end))
    return ProbeBlockConfig(enabled=enabled, block_len=block_len,
                            windows=tuple(windows))


def to_trial_config(config: dict) -> TrialConfig:
    """Build the schedule/tone `TrialConfig` from the ``sequence`` section."""
    s = config.get("sequence", {})
    max_trials = int(s.get("max_trials", 200))
    block_size = int(s.get("block_size", 20))
    max_same_run = int(s.get("max_same_run", 0))  # see docs/decisions/0234
    max_alt_run = int(s.get("max_alt_run", 0))
    high_hz = int(s.get("high_tone_hz", 8000))
    low_hz = int(s.get("low_tone_hz", 4000))
    generator = str(s.get("generator", GEN_BALANCED))
    if max_trials <= 0:
        raise ValueError("sequence.max_trials must be > 0")
    if block_size <= 0:
        raise ValueError("sequence.block_size must be > 0")
    if max_same_run < 0:
        raise ValueError("sequence.max_same_run must be >= 0")
    if max_alt_run < 0:
        raise ValueError("sequence.max_alt_run must be >= 0")
    if high_hz <= 0 or low_hz <= 0:
        raise ValueError("sequence tone Hz must be > 0")
    if generator not in (GEN_BALANCED, GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS):
        raise ValueError(
            f"sequence.generator must be {GEN_BALANCED!r}, {GEN_DEBIAS_BLOCKS!r}, "
            f"or {GEN_INTERVENTION_BLOCKS!r}")
    # Always validate BOTH block params (so a bad value is caught on Save even if
    # not currently selected/enabled), then attach only what the active generator
    # uses - the balanced default stays debias=alternation=None (identical to a
    # bare TrialConfig). Under "intervention_blocks" each child is attached only
    # when its "enabled" flag is set, so the two tab checkboxes map 1:1 onto the
    # constructed stack (see intervention_stack.py).
    db_sub = s.get("debias_blocks", {})
    al_sub = s.get("alternation_blocks", {})
    debias_cfg = _to_debias_config(db_sub)
    alternation_cfg = _to_alternation_config(al_sub)
    debias = alternation = None
    if generator == GEN_DEBIAS_BLOCKS:
        debias = debias_cfg
    elif generator == GEN_INTERVENTION_BLOCKS:
        if bool(db_sub.get("enabled", True)):
            debias = debias_cfg
        if bool(al_sub.get("enabled", True)):
            alternation = alternation_cfg
    # Probe blocks are ORTHOGONAL to the generator (they work under balanced too),
    # so validate + attach them regardless; the controller is only built when
    # ``enabled`` (see TrialSequence). Always validated so a bad block_len is caught
    # on Save even under the balanced generator.
    probe_cfg = _to_probe_config(s.get("probe_blocks", {}))
    probe = probe_cfg if probe_cfg.enabled else None
    return TrialConfig(max_trials=max_trials, block_size=block_size,
                       max_same_run=max_same_run, max_alt_run=max_alt_run,
                       high_tone_is_left=bool(s.get("high_tone_is_left", True)),
                       high_tone_hz=high_hz, low_tone_hz=low_hz,
                       generator=generator, debias=debias, alternation=alternation,
                       probe=probe)


def resolve_seed(config: dict) -> Optional[int]:
    """The pinned sequence seed, or None to draw a fresh random one each launch.

    ``sequence.seed`` null/absent -> None; an integer is masked to 32 bits."""
    s = config.get("sequence", {}).get("seed", None)
    if s is None:
        return None
    return int(s) & _SEED_MASK


def to_session_cap_config(config: dict) -> SessionCapConfig:
    """Build + range-check the `SessionCapConfig` from the ``session_cap``
    section (missing keys fall back to defaults; docs/decisions/0190).
    ``max_trials`` > 0, ``max_minutes`` > 0, ``water_at_chance_fraction`` in
    (0, 1]. Validated even when ``enabled`` is False so a bad value is caught on
    Save rather than the day the cap is switched on."""
    sc = SessionCapConfig()
    d = config.get("session_cap", {})
    enabled = bool(d.get("enabled", sc.enabled))
    max_trials = int(d.get("max_trials", sc.max_trials))
    max_minutes = float(d.get("max_minutes", sc.max_minutes))
    fraction = float(d.get("water_at_chance_fraction", sc.water_at_chance_fraction))
    if max_trials <= 0:
        raise ValueError("session_cap.max_trials must be > 0")
    if max_minutes <= 0.0:
        raise ValueError("session_cap.max_minutes must be > 0")
    if not 0.0 < fraction <= 1.0:
        raise ValueError("session_cap.water_at_chance_fraction must be in (0, 1]")
    return SessionCapConfig(enabled=enabled, max_trials=max_trials,
                            max_minutes=max_minutes,
                            water_at_chance_fraction=fraction)


def validate_phase3_config(config: dict, *, strict_keys: bool = False) -> None:
    """Raise if any value is malformed, by resolving every section (a clean
    return means the config will build). The Save button calls this to guard a
    write, and the controller calls it after load (an invalid file blocks
    arming; docs/decisions/0243). ``strict_keys`` also rejects keys the code
    does not know (:func:`check_unknown_keys`) - for the live host file only."""
    if strict_keys:
        check_unknown_keys(config)
    to_phase3_config(config)
    reward_max_topups(config)
    reward_min_interval_ms(config)
    to_cue_params(config)
    to_cue_stimulus(config)
    to_trial_config(config)
    resolve_seed(config)
    to_session_cap_config(config)
