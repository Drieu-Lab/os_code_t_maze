"""
session_log.py - the host session manifest (pure core).

A single session spreads across several independently-written files that share
no common id today: the Phase 3 task record (``phase3_<animal>_<ts>.csv``, see
docs/decisions/0047), the camera video + per-frame sidecar (see docs/decisions/
0011), and the raw serial stream from the separate ``rig_logger.py`` process
(see docs/decisions/0009). Alignment already works (host wall clock everywhere;
firmware ``ms`` <-> wall via the serial log), but nothing records WHICH files
belong to one session or anchors them to a shared instant.

This core builds that index: a ``SessionManifest`` holding a ``session_id``, the
animal, a start/end clock anchor, and a map of the session's stream files, plus
``path_within_session`` - the rule for whether a resolved path actually belongs to
this session's folder tree (see docs/decisions/0066). The thin
``session_controller.py`` shell mints the manifest, fills the stream paths as they
resolve, and writes it to disk; this module only builds and renders it (no file
I/O, no Tk/serial), so it is headlessly testable like the other pure cores.

The clock anchor (``clock_snapshot``) captures the same instant in three host
clocks - ``wall`` (``time.time()`` epoch seconds, absolute + shareable),
``mono`` (``time.monotonic()``, steady but arbitrary-origin), and ``iso`` (human
readable) - because capturing ``wall`` and ``mono`` together is the only way to
place the wall-clocked disk logs and the monotonic-clocked live vision/rules
streams on one timeline (see docs/decisions/0048).

The ``fiducial`` field records that today the anchor is host-only ("host-t0",
tens-of-ms precision, serial latency in the loop) and points at the deferred
hardware upgrade (a firmware SYNC TTL + a camera-visible LED barcode) that would
attach at the SAME session-start seam for sub-ms, Open-Ephys-grade sync.

Headless tests: python -m unittest test_session_log.
"""

from __future__ import annotations

import json
import os.path
import time
from dataclasses import asdict, dataclass, field, fields
from tmaze.core.session.session_meta import (EPOCH_TASK, MODE_PHASE3,
                                             TAG_KEYS)
from tmaze.core.timeutil import now_iso
from typing import Any, Dict, Optional

# Bump when the manifest layout changes so an offline reader can branch on it.
# v2 adds the ``config_dir`` / ``config_snapshot`` streams (docs/decisions/0072).
# v3 adds the ``provenance`` block (code/firmware/env versions) and the append-only
# ``post_hoc`` edit log (docs/decisions/0180).
# v4 adds the ``firmware_resets`` list - mid-session Due reboots the host detected
# and survived (docs/decisions/0184). Empty on a clean session.
# v5 adds the session labels ``session_mode`` / ``epoch`` / ``session_group`` /
# ``test`` / ``ephys`` (session_meta.SessionTags; docs/decisions/0244).
# v6 stores stream paths relative to the bundle folder (``task/x.csv``) and lists
# the camera stats / DLC head / background files (docs/decisions/0249).
# v7 adds the ``video`` block (the session's video segments) and the
# ``tracking`` stream (recording_layout; docs/decisions/0314, 0315). An older
# manifest never gains a ``video`` key when re-saved.
SCHEMA_VERSION = 7
# The first version whose rendered manifest carries the session labels.
TAGS_FROM_VERSION = 5

# How the session is anchored today, and the deferred hardware upgrade that would
# attach at the same session-start seam (see docs/future-work.md FW-0018).
FIDUCIAL_METHOD = "host-t0"
FIDUCIAL_PENDING = "firmware SYNC TTL + camera LED barcode (see docs/future-work.md FW-0018)"


def clock_snapshot() -> Dict[str, Any]:
    """Capture one instant in the three host clocks (see module docstring).

    ``wall``/``iso`` are the same real-time clock (epoch float vs ISO string);
    ``mono`` is the steady monotonic clock. The wall+mono PAIR fixes the offset
    between the absolute and monotonic timelines at this instant.
    """
    return {
        "wall": time.time(),
        "mono": time.monotonic(),
        "iso": now_iso(),  # offset-aware (docs/decisions/0182)
    }


def path_within_session(path: str, session_dir: str) -> bool:
    """Whether ``path`` lies inside ``session_dir``'s folder tree.

    The test behind the manifest's "a stream file belongs to this session" rule
    (see docs/decisions/0049, 0066): a recorder can hand back a path it bound
    before this session existed, and the manifest must refuse it rather than point
    at another session's data.

    Pure path-*string* logic (``os.path`` normalisation only - no filesystem
    access, no current directory), so it stays headlessly testable like the rest of
    this core. Case- and separator-insensitive, as Windows paths require. A path on
    a different drive (the ``host/data`` fallback vs a recordings drive) or the
    folder itself is not "within".
    """
    if not path or not session_dir:
        return False
    base = os.path.normcase(os.path.normpath(session_dir))
    target = os.path.normcase(os.path.normpath(path))
    if target == base:
        return False
    try:
        return os.path.commonpath([base, target]) == base
    except ValueError:
        # Different drives, or one path relative and the other absolute.
        return False


def bundle_relative(path: str, session_dir: str) -> str:
    """How a stream path is stored in the manifest (docs/decisions/0249).

    A path inside ``session_dir`` becomes relative to it with forward slashes
    (``task/phase3_<id>.csv``, ``config``), so the manifest still resolves after
    the bundle is moved or copied. Anything else - outside the folder, another
    drive, empty - is returned unchanged, so the bundle audit can still flag a
    stream that points outside its bundle. Pure string logic, like
    ``path_within_session``.
    """
    if not path_within_session(path, session_dir):
        return path
    rel = os.path.relpath(os.path.normpath(path), os.path.normpath(session_dir))
    return rel.replace("\\", "/")


def _default_fiducial() -> Dict[str, Any]:
    return {"method": FIDUCIAL_METHOD, "pending": FIDUCIAL_PENDING}


@dataclass
class SessionManifest:
    """The per-session index: id + animal + clock anchor + the stream files.

    ``t0`` / ``t_end`` are ``clock_snapshot()`` dicts (``t_end`` set on stop).
    ``streams`` maps a stream name (``phase3_task``, ``camera_video``, ...) to its
    resolved path (or a small descriptor dict for the serial log, whose exact
    filename the host can't know - it names itself in a separate process).
    ``provenance`` records what produced the session - code/firmware/env versions
    (from ``tmaze.core.provenance``; docs/decisions/0180). ``post_hoc`` is an
    append-only log of edits an OFFLINE tool made after Stop (e.g. ``sync_fit``
    registering the clock fit) - the rig writes it empty; only post-hoc tools
    append.

    The session labels (``session_mode`` ... ``ephys``; docs/decisions/0244) are
    rendered only from manifest v5, so an older manifest re-saved by an offline
    tool keeps exactly the keys it had. ``extra`` holds top-level keys this code
    does not know (a newer manifest); they are written back unchanged.
    """
    session_id: str
    animal: str
    t0: Dict[str, Any]
    t_end: Optional[Dict[str, Any]] = None
    streams: Dict[str, Any] = field(default_factory=dict)
    fiducial: Dict[str, Any] = field(default_factory=_default_fiducial)
    provenance: Dict[str, Any] = field(default_factory=dict)
    post_hoc: list = field(default_factory=list)
    firmware_resets: list = field(default_factory=list)
    session_mode: str = MODE_PHASE3
    epoch: Optional[str] = EPOCH_TASK
    session_group: Optional[str] = None
    test: bool = False
    ephys: Optional[Dict[str, Any]] = None
    # The video segments (recording_layout.new_segment); None = an older
    # manifest, which has no ``video`` key.
    video: Optional[Dict[str, Any]] = None
    schema_version: int = SCHEMA_VERSION
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SessionManifest":
        """Reconstruct a manifest from its parsed JSON - the inverse of ``render``.

        Lets an offline tool read an existing ``session_<id>.json``, update a few
        fields (e.g. register the ``sync/`` streams and flip ``fiducial.method``
        after a post-hoc LED clock fit; see ``tmaze.tools.sync_fit``) and write it
        back, rather than clobbering the file the rig wrote. Stays a pure builder
        (no file I/O - the caller reads/writes); unknown keys are kept in
        ``extra`` and rendered back, so a newer on-disk manifest round-trips
        without losing fields, and missing optional keys fall back to the
        dataclass defaults. The session labels are kept AS WRITTEN (read them
        with ``session_meta.resolve_tags`` for their meaning).
        """
        known = {f.name for f in fields(cls)} - {"extra"}
        tags = {k: d[k] for k in TAG_KEYS if k in d}
        return cls(
            extra={k: v for k, v in d.items() if k not in known},
            **tags,
            session_id=d.get("session_id", ""),
            animal=d.get("animal", ""),
            t0=dict(d.get("t0") or {}),
            t_end=d.get("t_end"),
            streams=dict(d.get("streams") or {}),
            fiducial=dict(d.get("fiducial") or _default_fiducial()),
            provenance=dict(d.get("provenance") or {}),
            post_hoc=list(d.get("post_hoc") or []),
            firmware_resets=list(d.get("firmware_resets") or []),
            video=d.get("video"),
            schema_version=d.get("schema_version", SCHEMA_VERSION),
        )

    def set_stream(self, name: str, value: Any) -> None:
        """Record (or update) one stream's path/descriptor. Idempotent."""
        self.streams[name] = value

    def set_end(self, t_end: Dict[str, Any]) -> None:
        """Stamp the session-end clock anchor."""
        self.t_end = t_end

    def set_provenance(self, provenance: Dict[str, Any]) -> None:
        """Record the code/firmware/env versions that produced this session
        (from ``tmaze.core.provenance.collect``; docs/decisions/0180)."""
        self.provenance = dict(provenance)

    def add_post_hoc(self, entry: Dict[str, Any]) -> None:
        """Append one post-Stop edit record - used by offline tools like
        ``sync_fit`` when they write back into the manifest (docs/decisions/0180).

        This is the *only* sanctioned way an offline tool changes a rig-written
        manifest, per the post-Stop **edit contract** (docs/decisions/0189): after
        Stop a tool may register the ``sync_*`` stream pointers and flip
        ``fiducial.method`` to ``led-fit`` on a genuine fit, and it MUST leave a
        breadcrumb here; the session identity / ``t0`` / ``provenance`` / task
        streams are immutable. The entry carries at least ``{tool, tool_version,
        at, fields_changed}`` (a tool may add its own keys, e.g. ``sync_fit``'s
        ``result`` summary). The list is APPEND-ONLY - a re-run adds another entry
        rather than rewriting - so it is a faithful edit history; a reader must
        tolerate zero-or-more entries."""
        self.post_hoc.append(dict(entry))

    def add_firmware_reset(self, host_iso: str, last_fw_ms: Optional[int]) -> None:
        """Record one mid-session firmware reboot the host detected + survived
        (docs/decisions/0184): ``host_iso`` is the host receipt time of the boot
        handshake, ``last_fw_ms`` the firmware session-clock ms seen just before
        the reset (``None`` if unknown). Lets an offline reader split the firmware
        timeline at each reboot (its ms restarts at 0)."""
        self.firmware_resets.append(
            {"host_iso": host_iso, "last_fw_ms": last_fw_ms})

    def render(self) -> str:
        """Render the whole manifest as pretty JSON text (the shell writes it).

        Cheap enough to re-render on every update (a handful of keys)."""
        d = asdict(self)
        extra = d.pop("extra")
        if d["video"] is None:
            d.pop("video")
        version = d.get("schema_version")
        if not (isinstance(version, int) and version >= TAGS_FROM_VERSION):
            for k in TAG_KEYS:
                d.pop(k)
        for k, v in extra.items():
            d.setdefault(k, v)
        return json.dumps(d, indent=2) + "\n"
