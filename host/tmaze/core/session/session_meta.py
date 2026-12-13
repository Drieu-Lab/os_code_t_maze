"""
session_meta.py - sticky per-session metadata (pure core).

A recording bundle is self-describing about the *machine* side (task params,
animal state, streams) but the few **human** facts a paper training log wants -
who ran it (``trainer``), what stage of training it was (``stage``), and what
reward was used (``reward_type``) - live only in someone's memory or the
spreadsheet. Those facts are mostly **sticky**: the trainer and reward type
rarely change day-to-day, and the stage equals the phase the rig is running. So
rather than re-typing them every session, we capture them at the source and let
the rig remember them (variant A3 of the coordinated-records plan, ADR-0079).

Two data shapes live here, both pure/stdlib (``json``), headlessly testable:

- :class:`SessionMeta` - the per-session record written into a bundle as
  ``config/session_meta.json`` (its own manifest stream, like ``animal_state``,
  ADR-0077). Schema v1: ``{schema_version, session_id, trainer, stage,
  stage_source, reward_type}``; v2 adds the five session labels below
  (docs/decisions/0244). ``stage`` is normally auto-derived from the
  active phase (``stage_source="auto"``); the operator may override it for a rare
  sub-stage (Habituation/Shaping/Reversal/Probe), recorded as
  ``stage_source="override"`` so a reader can tell a typed stage from a derived
  one.

- :class:`SessionMetaDefaults` - the sticky ``trainer`` / ``reward_type`` values.
  The tracked ``host/session_meta.json`` holds the committed defaults (read
  only); what the operator last used is remembered in the git-ignored
  ``host/rig_prefs.json`` so Start never dirties git (docs/decisions/0243,
  :func:`resolve_defaults`). The stage is deliberately NOT sticky
  (it is re-derived each session) so a stale override can never silently
  mislabel a later session.

- :class:`SessionTags` - the five session labels (docs/decisions/0244) written
  into BOTH ``config/session_meta.json`` and the manifest ``session_<id>.json``:
  ``session_mode`` (phase3 / rules / passive / free), ``epoch`` (pre_sleep / task /
  post_sleep / combined / null), ``session_group`` (``<animal>_<YYYYMMDD>``,
  derived from the session id, never typed), ``test`` and ``ephys`` (null, or
  ``{system, recording_id, sync_channel, probe_type}``). :func:`resolve_tags`
  reads them back with the Cohort 1 meaning for a missing key (phase3, task, no
  group, not a test, no ephys), so every reader agrees on old bundles.

Layering, like ``note_tags`` / ``phase3_config``: this core builds / renders /
parses / validates the records and does the small JSON load/save; the Tk shell
(``session_controller``) owns the Session-panel fields and the atomic bundle
write.

Headless tests: python -m unittest test_session_meta.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

from tmaze.core import config_problems

# Bump when the session_meta.json layout changes so an offline reader can branch.
# v2 adds the session labels (SessionTags; docs/decisions/0244).
SCHEMA_VERSION = 2

# How ``stage`` was decided (recorded in ``stage_source``).
STAGE_SOURCE_AUTO = "auto"          # derived from the active phase
STAGE_SOURCE_OVERRIDE = "override"  # operator typed a sub-stage

# Session labels (docs/decisions/0244).
MODE_PHASE3 = "phase3"
MODE_RULES = "rules"
MODE_PASSIVE = "passive"
# A maze recording with no rules engine and no Phase 3: camera, serial and
# settings, water only by hand. Not ``passive`` (the sleep box), so pose
# tracking and the sync still run on it (docs/decisions/0284).
MODE_FREE = "free"
SESSION_MODES = (MODE_PHASE3, MODE_RULES, MODE_PASSIVE, MODE_FREE)

EPOCH_PRE_SLEEP = "pre_sleep"
EPOCH_TASK = "task"
EPOCH_POST_SLEEP = "post_sleep"
EPOCH_COMBINED = "combined"
EPOCHS = (EPOCH_PRE_SLEEP, EPOCH_TASK, EPOCH_POST_SLEEP, EPOCH_COMBINED)

EPHYS_KEYS = ("system", "recording_id", "sync_channel", "probe_type")
TAG_KEYS = ("session_mode", "epoch", "session_group", "test", "ephys")

# A short self-describing block written into a fresh host/session_meta.json
# (mirrors note_tags.json / phase3.json); preserved on round-trip.
_DEFAULTS_SCHEMA_NOTE = (
    "Sticky Session-panel defaults (ADR-0079): trainer + reward_type remembered "
    "across sessions. Stage is NOT stored here - it is re-derived from the active "
    "phase each session so a stale override can't mislabel a later run.")


@dataclass
class SessionTags:
    """The five session labels (docs/decisions/0244). The defaults are the
    meaning of a bundle that carries none of them (every Cohort 1 bundle)."""
    session_mode: str = MODE_PHASE3
    epoch: Optional[str] = EPOCH_TASK
    session_group: Optional[str] = None
    test: bool = False
    ephys: Optional[Dict[str, Any]] = None

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def is_test(self) -> bool:
        return self.test is True

    @property
    def is_passive(self) -> bool:
        return self.session_mode == MODE_PASSIVE


def session_group_for(session_id: str) -> Optional[str]:
    """``<animal>_<YYYYMMDD>`` from a ``<animal>_<YYYYMMDD>_<HHMMSS>`` session
    id (the animal may itself contain ``_``), or None if it doesn't parse."""
    parts = (session_id or "").rsplit("_", 2)
    if len(parts) == 3 and parts[0] and len(parts[1]) == 8 and parts[1].isdigit():
        return f"{parts[0]}_{parts[1]}"
    return None


def new_session_tags(session_id: str, *, session_mode: str = MODE_PHASE3,
                     epoch: Optional[str] = EPOCH_TASK, test: bool = False,
                     ephys: Optional[Dict[str, Any]] = None) -> SessionTags:
    """The labels a NEW session writes at Start. ``session_group`` is always
    derived from the id, never typed. Raises ValueError on an unknown mode or
    epoch (a programming error in the caller, not operator input)."""
    if session_mode not in SESSION_MODES:
        raise ValueError(f"unknown session_mode {session_mode!r}")
    if epoch is not None and epoch not in EPOCHS:
        raise ValueError(f"unknown epoch {epoch!r}")
    return SessionTags(session_mode=session_mode, epoch=epoch,
                       session_group=session_group_for(session_id),
                       test=bool(test),
                       ephys=dict(ephys) if ephys is not None else None)


def _as_test(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in ("true", "1", "yes")


def resolve_tags(manifest: Optional[Dict[str, Any]] = None,
                 meta: Optional[Dict[str, Any]] = None) -> SessionTags:
    """The session labels of one bundle, from its parsed manifest and/or
    ``config/session_meta.json`` (either may be None).

    Per key: the manifest's value when the key is present, else session_meta's,
    else the missing-key meaning (phase3, task, no group, not a test, no ephys).
    A key that is PRESENT is taken as written - an explicit ``"epoch": null``
    stays null. An unknown mode string is kept, so a reader can report it."""
    sources = [d for d in (manifest, meta) if isinstance(d, dict)]

    def pick(key: str) -> Any:
        for d in sources:
            if key in d:
                return True, d[key]
        return False, None

    out = SessionTags()
    found, v = pick("session_mode")
    if found and str(v or "").strip():
        out.session_mode = str(v).strip()
    found, v = pick("epoch")
    if found:
        out.epoch = str(v).strip() if v is not None and str(v).strip() else None
    found, v = pick("session_group")
    if found and v is not None and str(v).strip():
        out.session_group = str(v).strip()
    found, v = pick("test")
    if found:
        out.test = _as_test(v)
    found, v = pick("ephys")
    if found and isinstance(v, dict):
        out.ephys = dict(v)
    return out


@dataclass
class SessionMeta:
    """The human-side metadata for one session (written to the bundle).

    Renders to / parses from JSON with no file I/O or Tk, so it is testable
    headlessly like the other pure cores."""
    session_id: str
    trainer: str = ""
    stage: str = ""
    stage_source: str = STAGE_SOURCE_AUTO
    reward_type: str = ""
    session_mode: str = MODE_PHASE3
    epoch: Optional[str] = EPOCH_TASK
    session_group: Optional[str] = None
    test: bool = False
    ephys: Optional[Dict[str, Any]] = None
    schema_version: int = SCHEMA_VERSION

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def render(self) -> str:
        """Pretty JSON text for the shell to write (atomically)."""
        return json.dumps(self.as_dict(), indent=2, ensure_ascii=False) + "\n"

    @property
    def tags(self) -> SessionTags:
        return SessionTags(**{k: getattr(self, k) for k in TAG_KEYS})

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SessionMeta":
        """Rebuild from a parsed dict, tolerating missing/extra keys. A v1 file
        (no labels) reads with the missing-key meaning (:func:`resolve_tags`)."""
        return cls(
            session_id=str(d.get("session_id", "")),
            trainer=str(d.get("trainer", "")),
            stage=str(d.get("stage", "")),
            stage_source=str(d.get("stage_source", STAGE_SOURCE_AUTO)),
            reward_type=str(d.get("reward_type", "")),
            schema_version=int(d.get("schema_version", SCHEMA_VERSION)),
            **resolve_tags(meta=d).as_dict(),
        )


def build(session_id: str, *, trainer: str = "", reward_type: str = "",
          auto_stage: str = "", stage_override: str = "",
          tags: Optional[SessionTags] = None) -> SessionMeta:
    """Build a :class:`SessionMeta` from the Session-panel inputs.

    ``stage`` is the operator's ``stage_override`` when they typed one (recorded
    as ``stage_source="override"``); otherwise the ``auto_stage`` derived from the
    active phase (``stage_source="auto"``). All text is whitespace-trimmed.
    ``tags`` are the session labels; without them a new Phase 3 session's
    (:func:`new_session_tags`)."""
    override = (stage_override or "").strip()
    if override:
        stage, source = override, STAGE_SOURCE_OVERRIDE
    else:
        stage, source = (auto_stage or "").strip(), STAGE_SOURCE_AUTO
    tags = tags if tags is not None else new_session_tags(session_id)
    return SessionMeta(
        session_id=session_id,
        trainer=(trainer or "").strip(),
        stage=stage,
        stage_source=source,
        reward_type=(reward_type or "").strip(),
        **tags.as_dict(),
    )


@dataclass
class SessionMetaDefaults:
    """The sticky Session-panel values remembered across sessions."""
    trainer: str = ""
    reward_type: str = ""

    def to_obj(self) -> Dict[str, Any]:
        """JSON-ready dict (with the self-describing block)."""
        return {
            "_schema": {"note": _DEFAULTS_SCHEMA_NOTE},
            "trainer": self.trainer,
            "reward_type": self.reward_type,
        }

    def render(self) -> str:
        return json.dumps(self.to_obj(), indent=2, ensure_ascii=False) + "\n"


def load_defaults(path: str) -> SessionMetaDefaults:
    """Load the committed defaults from ``path``; empty defaults if it's absent.

    A malformed file (not a JSON object) yields empty defaults rather than
    raising, so the Session panel still builds (the operator can re-type), and
    is reported to :mod:`config_problems` (docs/decisions/0243)."""
    name = os.path.basename(path)
    consequence = " - trainer and reward type start blank unless remembered"
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return SessionMetaDefaults()
    except (ValueError, OSError) as exc:
        config_problems.report(name, path,
                               f"{type(exc).__name__}: {exc}{consequence}")
        return SessionMetaDefaults()
    if not isinstance(raw, dict):
        config_problems.report(name, path, f"not a JSON object{consequence}")
        return SessionMetaDefaults()
    config_problems.resolve(name)
    return SessionMetaDefaults(
        trainer=str(raw.get("trainer", "")).strip(),
        reward_type=str(raw.get("reward_type", "")).strip(),
    )


def resolve_defaults(prefs: Dict[str, Any],
                     committed: SessionMetaDefaults) -> SessionMetaDefaults:
    """The Session-panel starting values: what this machine last used (the
    git-ignored ``host/rig_prefs.json``, keys ``trainer`` / ``reward_type``)
    wins over the committed ``host/session_meta.json``, key by key. Blank or
    non-text remembered values fall back to the committed ones.

    Since docs/decisions/0243 the rig never writes ``host/session_meta.json``;
    Start remembers the values in ``rig_prefs.json`` so git stays clean."""
    def pick(key: str, fallback: str) -> str:
        val = (prefs or {}).get(key)
        return val.strip() if isinstance(val, str) and val.strip() else fallback

    return SessionMetaDefaults(trainer=pick("trainer", committed.trainer),
                               reward_type=pick("reward_type",
                                                committed.reward_type))
