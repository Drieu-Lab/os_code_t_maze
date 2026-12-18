"""
bundle_audit_inputs.py - read one session bundle from disk into ``BundleInputs``.

The file-reading half of the bundle audit (docs/decisions/0204); the checks in
``bundle_audit`` never touch the disk. Everything is best-effort: a missing or
unreadable file leaves its field empty and the check that needs it reports
"not checked" (or the missing stream). Never writes anything.

Reads only small files plus the video SIDECAR (one CSV row per frame); the video
itself is never opened. Stdlib only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, List, Optional

from tmaze.core.phase3.phase3_log_reader import _parse_header
from tmaze.core.records import parse_commented_csv
from tmaze.core.reward import valve_liquids
from tmaze.core.reward import deliveries, delivery_check
from tmaze.core.session import (manual_pulse_log, recording_layout, session_serial,
                                settings_evidence)
from tmaze.core.session.bundle_audit import (BundleInputs, SegmentData, StreamFile,
                                             rebase_stream)
from tmaze.core.session.session_config import sha256_file
from tmaze.core.sync import spans

# Manifest stream values that are not file paths.
NOT_A_PATH = ("camera_codec",)


def _json(path: str) -> Optional[Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _text(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def _size(path: str) -> Optional[int]:
    try:
        return os.path.getsize(path) if os.path.exists(path) else None
    except OSError:
        return None


def _streams(manifest: dict, bundle: str, sid: str) -> List[StreamFile]:
    out = []
    for name, path in (manifest.get("streams") or {}).items():
        if name in NOT_A_PATH or not isinstance(path, str) or not path:
            continue
        # This copy's own file wins: an absolute path from an older manifest
        # can still name the original folder, and auditing a copy must not
        # check the original's files (docs/decisions/0249).
        expected, inside = rebase_stream(path, bundle, sid)
        if inside and os.path.exists(expected):
            relocated = (os.path.normcase(os.path.normpath(expected))
                         != os.path.normcase(os.path.normpath(os.path.join(bundle, path))))
            out.append(StreamFile(name, path, expected, _size(expected), True,
                                  relocated=relocated))
        elif not inside and os.path.exists(path):
            out.append(StreamFile(name, path, path, _size(path), False))
        else:
            out.append(StreamFile(name, path, None, None, inside))
    return out


def _firmware_proto(b: BundleInputs) -> Optional[int]:
    """The firmware protocol version this session ran: the board's own
    ``VERSION,<proto>,...`` reply in the capture, else the manifest's record
    (``firmware_proto_seen`` is ``"unknown"`` on every session so far)."""
    for _n, _w, line in b.serial_rows:
        parts = line.split(",")
        if len(parts) > 2 and parts[1] == "VERSION" and parts[2].isdigit():
            return int(parts[2])
    v = ((b.manifest or {}).get("provenance") or {}).get("firmware_proto_seen")
    return v if isinstance(v, int) else None


def load_inputs(bundle: str) -> BundleInputs:
    """Everything ``bundle_audit.audit_bundle`` needs from one bundle folder."""
    sid = os.path.basename(os.path.normpath(bundle))
    b = BundleInputs(folder_id=sid)
    b.manifest = _json(os.path.join(bundle, f"session_{sid}.json"))
    if isinstance(b.manifest, dict):
        b.streams = _streams(b.manifest, bundle, sid)
    else:
        b.manifest = None

    text = _text(os.path.join(bundle, "task", f"phase3_{sid}.csv"))
    if text:
        b.trial_header = _parse_header(text)
        # Each intervention has its own window, signal and max_block_len.
        # The historical flat reader keeps only the last of each (ADR-0294).
        for line in text.splitlines():
            if not line.startswith("#"):
                break
            for block in ("debias_blocks", "alternation_blocks"):
                if line.startswith(f"# {block} "):
                    b.trial_header[block] = _parse_header(line)
        try:
            b.trial_rows = parse_commented_csv(text).rows
        except ValueError:
            b.trial_rows = []

    pulses = _text(os.path.join(bundle, "task", manual_pulse_log.filename(sid)))
    if pulses is not None:
        try:
            b.manual_pulse_rows = manual_pulse_log.parse_csv(pulses)
        except ValueError:
            b.manual_pulse_rows = []

    ledger_path = os.path.join(bundle, "task", deliveries.filename(sid))
    if os.path.lexists(ledger_path):
        b.delivery_path = ledger_path
        _rows, b.delivery_problem = delivery_check.read_ledger(ledger_path)
    ledger = _text(ledger_path)
    if ledger is not None:
        try:
            b.delivery_rows = deliveries.parse_csv(ledger)
        except ValueError:
            b.delivery_rows = []

    capture = session_serial.resolve_capture_path(os.path.join(bundle, "serial"), sid)
    serial = _text(capture)
    if serial:
        lines = serial.splitlines()
        b.serial_header = _parse_header("\n".join(l for l in lines if l.startswith("#")))
        # The capture writer gives session_id a line of its own. Preserve
        # spaces within the canonical animal ID (ADR-0293).
        for line in lines:
            if line.startswith("# session_id=") and "=" not in line.partition("=")[2]:
                b.serial_header["session_id"] = line.partition("=")[2].strip()
                break
        b.serial_rows = spans.parse_serial_csv(lines)
        b.serial_filtered = os.path.basename(capture) != session_serial.capture_filename(sid)

    b.summary = _json(os.path.join(bundle, "summary", f"session_summary_{sid}.json"))
    cfg = os.path.join(bundle, "config")
    b.valve_liquids = _text(os.path.join(cfg, valve_liquids.FILENAME))
    b.animal_state = _json(os.path.join(cfg, "animal_state.json"))
    meta = _json(os.path.join(cfg, "session_meta.json"))
    b.session_meta = meta if isinstance(meta, dict) else None
    try:
        b.snapshot = settings_evidence.read_snapshot(Path(bundle))
        evidence = settings_evidence.read_evidence(Path(bundle), b.tags.session_mode, b.snapshot)
        b.settings_unknown = evidence.effective is None   # Free's {} is positive evidence
        b.plan = evidence.plan
        if b.plan and text and text.startswith("# phase3_session animal="):
            # The general header reader splits on spaces. The two IDs in
            # this fixed first line can themselves contain spaces (ADR-0075).
            first = text.partition("\n")[0].removeprefix("# phase3_session animal=")
            animal, marker, rest = first.partition(" session_id=")
            session_id, seed_marker, _ = rest.partition(" seed=")
            if marker and seed_marker:
                b.trial_header.update(animal=animal, session_id=session_id)
    except Exception as exc:
        b.settings_error = str(exc) or "unreadable settings"
    for f in (b.snapshot or {}).get("files", []):
        if f.get("present"):
            b.config_hashes[f["name"]] = sha256_file(os.path.join(cfg, f["name"]))
    b.firmware_proto = _firmware_proto(b)

    sidecar = _text(os.path.join(bundle, "video", f"{sid}.csv"))
    if sidecar:
        header, frames = spans.parse_sidecar_csv(sidecar.splitlines())
        b.sidecar_header = header
        b.sidecar_rows = len(frames)
        times = [f.host_unix_s for f in frames if f.host_unix_s is not None]
        if times:
            b.sidecar_span_s = (min(times), max(times))
    b.camera_stats = _json(os.path.join(bundle, "video", f"{sid}_camera_stats.json"))
    b.start_problem = recording_layout.start_not_confirmed_in(bundle)
    _load_layout(b, bundle)
    return b


def _load_layout(b: BundleInputs, bundle: str) -> None:
    """Format 12+: every declared video segment and the tracking file
    (docs/decisions/0314). An older bundle leaves both empty."""
    layout = recording_layout.from_manifest(b.manifest)
    if not layout.declared:
        return
    for seg in layout.segments:
        d = SegmentData(seg.n)
        for key in ("video", "sidecar", "camera_stats", "dlc_head"):
            rel = getattr(seg, key)
            if rel and not os.path.isfile(recording_layout.resolve(bundle, rel)):
                d.missing.append(key)
        if seg.sidecar and "sidecar" not in d.missing:
            # A sidecar on disk is either unreadable or holds some number of
            # frames, possibly none; the audit reports both (ADR-0321).
            text = _text(recording_layout.resolve(bundle, seg.sidecar))
            if text is None:
                d.sidecar_unreadable = True
            else:
                _header, frames = spans.parse_sidecar_csv(text.splitlines())
                d.sidecar_rows = len(frames)
                times = [f.host_unix_s for f in frames if f.host_unix_s is not None]
                if times:
                    d.sidecar_span_s = (min(times), max(times))
        if seg.camera_stats:
            d.camera_stats = _json(recording_layout.resolve(bundle, seg.camera_stats))
        b.segments.append(d)
    if layout.tracking:
        expected, inside = rebase_stream(layout.tracking, bundle, b.folder_id)
        if inside and os.path.isfile(expected):
            text = _text(expected)
            b.tracking_header, b.tracking_times = (
                recording_layout.tracking_times(text.splitlines())
                if text is not None else ({}, []))
