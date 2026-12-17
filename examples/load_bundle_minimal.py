#!/usr/bin/env python3
"""load_bundle_minimal.py - read one T-maze session bundle without the rig code.

A stand-alone starting point for analysis. It uses only the Python standard
library and never imports the rig package ``tmaze``, so it runs on any PC with
Python 3.8 or newer. Each step deals with one of the traps listed in
docs/bundle-data-dictionary.md; the "Trap N" labels below match that document.

Usage (any folder):
    python examples/load_bundle_minimal.py <bundle_dir>

It prints a short summary. To use the parsed data, import this file and call
``load_bundle(bundle_dir)``: it returns plain lists and dicts (rows are dicts of
strings, exactly as written; convert the columns you need).
"""
from __future__ import annotations

import bisect
import csv
import json
import os
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# Camera frame counter (cam_block_id) runs 1..65535, then starts again at 1
# (docs/decisions/0241). Unwrapping takes the shortest step around this cycle.
CAM_BLOCK_ID_CYCLE = 65535

# Firmware serial protocol from which a beam/lick state of 1 means "broken /
# tongue on the port"; older firmware wrote the opposite (docs/decisions/0164).
CORRECTED_POLARITY_PROTO = 8
CORRECTED = "corrected"
LEGACY = "legacy_inverted"

# Default camera clock rate when the sidecar header does not give one (ns ticks).
DEFAULT_CAM_TICK_HZ = 1e9

# Manifest stream values that are labels, not file paths.
NOT_A_PATH = {"camera_codec"}

# Where each file sits inside a bundle when the manifest does not list it
# (older bundles; manifests before schema 6 never list the DLC head file or
# the camera stats).
CONVENTIONAL = {
    "phase3_task": ["task/phase3_{sid}.csv"],
    "phase3_excursions": ["task/phase3_{sid}_excursions.csv"],
    "rules_task": ["task/rules_{sid}.csv"],
    "serial_full": ["serial/serial_{sid}.csv", "serial/sensors_{sid}.csv"],
    "camera_sidecar": ["video/{sid}.csv"],
    "dlc_head": ["video/{sid}_dlc_head.csv"],
    "camera_stats": ["video/{sid}_camera_stats.json"],
    "format": ["config/format.json"],
    "sync_clock_fit": ["sync/clock_fit_{sid}.json"],
    "sync_led_events": ["sync/led_events_{sid}.csv"],
}


# ------------------------------------------------------------ Trap 1: '#' lines

def _parse_header_line(text: str, header: Dict[str, str]) -> None:
    """One ``#`` line -> header entries. Two styles exist:
    ``# key: value`` (video sidecar, DLC head file) and
    ``# word key=value key=value`` (trial and excursions files)."""
    key, sep, value = text.partition(": ")
    if sep and key and " " not in key and "=" not in key:
        header[key] = value.strip()
        return
    for token in text.split():
        k, eq, v = token.partition("=")
        if eq and k:
            header[k] = v


def read_commented_csv(path: str) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    """A bundle CSV -> (header, rows). Lines starting with ``#`` are metadata,
    not data; the first other line is the column row. Rows are dicts of strings."""
    header: Dict[str, str] = {}
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        lines = fh.read().splitlines()
    i = 0
    while i < len(lines) and (lines[i].startswith("#") or not lines[i].strip()):
        if lines[i].startswith("#"):
            _parse_header_line(lines[i][1:].strip(), header)
        i += 1
    if i == len(lines):
        return header, []
    reader = csv.reader(lines[i:])
    columns = next(reader)
    rows = [dict(zip(columns, cells)) for cells in reader if cells]
    return header, rows


# ------------------------------------------------- Trap 4: absolute stream paths

def rebase_stream(path: str, bundle_dir: str, session_id: str) -> Tuple[str, bool]:
    """Where a manifest stream path is for THIS copy of the bundle, and whether
    it names this bundle at all. From schema 6 paths are relative to the bundle
    and are joined on. Older manifests (all of Cohort 1) store absolute paths on
    the rig PC (``C:\\Users\\...\\<session_id>\\task\\...``); the part after the
    ``<session_id>`` folder is re-rooted onto ``bundle_dir``."""
    if not (os.path.isabs(path) or path[1:3] in (":\\", ":/")):
        return os.path.join(bundle_dir, path), True
    parts = path.replace("\\", "/").split("/")
    if session_id not in parts:
        return path, False
    last = len(parts) - 1 - parts[::-1].index(session_id)
    return os.path.join(bundle_dir, *parts[last + 1:]), True


def resolve_streams(manifest: Dict[str, Any], bundle_dir: str,
                    session_id: str) -> Dict[str, str]:
    """{stream key: existing file path} from the manifest, rebased onto this
    folder, plus the conventional files the manifest does not list."""
    out: Dict[str, str] = {}
    for key, value in (manifest.get("streams") or {}).items():
        if key in NOT_A_PATH or not isinstance(value, str):
            continue
        local, ours = rebase_stream(value, bundle_dir, session_id)
        if ours and os.path.exists(local):
            out[key] = local
    for key, candidates in CONVENTIONAL.items():
        if key in out:
            continue
        for rel in candidates:
            p = os.path.join(bundle_dir, *rel.format(sid=session_id).split("/"))
            if os.path.exists(p):
                out[key] = p
                break
    return out


# ------------------------------------------------------------- serial file

def read_serial(path: str) -> List[Dict[str, Any]]:
    """The raw serial capture -> one dict per firmware line.

    Each row is ``<host ISO at receipt>,<firmware ms>,<TYPE>,<fields...>``; the
    number of fields depends on TYPE, so the file is not a regular table.
    ``segment`` counts firmware clock restarts (the ms value going backwards,
    for example after Free Roam): a clock fit has one offset per segment
    (Trap 6). Count segments over the WHOLE file, from its first line."""
    rows: List[Dict[str, Any]] = []
    segment, prev_ms = 0, None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.rstrip("\r\n")
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split(",")
            if len(parts) < 3:
                continue
            try:
                ms = int(parts[1])
            except ValueError:
                continue
            if prev_ms is not None and ms < prev_ms - 1:
                segment += 1
            prev_ms = ms
            rows.append({"line": n, "iso": parts[0], "ms": ms, "type": parts[2],
                         "fields": parts[3:], "segment": segment})
    return rows


# ------------------------------------------------- Trap 3: beam/lick polarity

def firmware_proto_from_serial(serial_rows: List[Dict[str, Any]]) -> Optional[int]:
    """Firmware protocol from a ``0,PROTO,<n>`` boot line or a
    ``<ms>,VERSION,<proto>,...`` reply, if the capture has one."""
    for r in serial_rows:
        if r["type"] in ("PROTO", "VERSION") and r["fields"]:
            try:
                return int(r["fields"][0])
            except ValueError:
                continue
    return None


def infer_polarity_from_durations(serial_rows: List[Dict[str, Any]],
                                  min_ratio: float = 5.0) -> Optional[str]:
    """Read the polarity off the data: a beam crossing or a lick lasts well under
    two seconds, the resting state minutes. Each sensor compares its LONGEST
    span in state 0 and in state 1 and votes when one is ``min_ratio`` times the
    other; the answer is the unanimous vote, else None. Same rule as the rig's
    ``tmaze.core.sync.spans.infer_polarity``."""
    last: Dict[str, Tuple[int, str, int]] = {}
    longest: Dict[Tuple[str, str], int] = {}
    for r in serial_rows:
        if r["type"] not in ("S", "L") or len(r["fields"]) < 2:
            continue
        sensor, bit = r["type"] + r["fields"][0].strip(), r["fields"][1].strip()
        if bit not in ("0", "1"):
            continue
        prev = last.get(sensor)
        if prev is not None and prev[1] != bit and prev[2] == r["segment"]:
            key = (sensor, prev[1])
            longest[key] = max(longest.get(key, 0), r["ms"] - prev[0])
        last[sensor] = (r["ms"], bit, r["segment"])
    votes = {"0": 0, "1": 0}
    for sensor in {s for s, _ in longest}:
        long0, long1 = longest.get((sensor, "0")), longest.get((sensor, "1"))
        if long0 is None or long1 is None:
            continue
        if long1 >= min_ratio * long0:
            votes["0"] += 1                       # 0 is the brief state -> active
        elif long0 >= min_ratio * long1:
            votes["1"] += 1
    if not (votes["0"] or votes["1"]) or (votes["0"] and votes["1"]):
        return None
    return LEGACY if votes["0"] else CORRECTED


def resolve_polarity(fmt: Dict[str, Any],
                     serial_rows: List[Dict[str, Any]]) -> Tuple[str, str]:
    """(polarity, where it came from). ``corrected``: ``S,<i>,1`` = beam broken,
    ``L,<i>,1`` = tongue contact. ``legacy_inverted`` (firmware before v8): 1 is
    the RESTING state. Bundles written before docs/decisions/0200 may say
    ``unknown``; then the firmware version in the serial capture decides, and
    when the capture has none (before firmware v9) the beam/lick durations do."""
    pol = fmt.get("sensor_polarity")
    if pol in (CORRECTED, LEGACY):
        return pol, "format.json"
    proto = firmware_proto_from_serial(serial_rows)
    source = "serial PROTO/VERSION line"
    if proto is None and isinstance(fmt.get("firmware_proto"), int):
        proto, source = fmt["firmware_proto"], "format.json firmware_proto"
    if proto is not None:
        return (CORRECTED if proto >= CORRECTED_POLARITY_PROTO else LEGACY), source
    inferred = infer_polarity_from_durations(serial_rows)
    if inferred is None:
        raise ValueError("beam/lick polarity unknown: format.json does not say, the "
                         "serial capture has no PROTO/VERSION line, and the beam/lick "
                         "durations do not agree; see docs/bundle-data-dictionary.md "
                         "(Trap 3)")
    return inferred, "inferred from beam/lick durations"


def sensor_events(serial_rows: List[Dict[str, Any]], polarity: str) -> List[Dict[str, Any]]:
    """Beam (``S``) and lick (``L``) edges with ``active`` = True when the beam
    was broken / the tongue touched, whatever the firmware version wrote."""
    active_bit = "1" if polarity == CORRECTED else "0"
    out = []
    for r in serial_rows:
        if r["type"] not in ("S", "L") or len(r["fields"]) < 2:
            continue
        out.append({"ms": r["ms"], "segment": r["segment"], "iso": r["iso"],
                    "kind": r["type"], "index": r["fields"][0],
                    "active": r["fields"][1].strip() == active_bit})
    return out


# ------------------------------------------ Trap 2: superseded and UNCUED trials

def counting_trials(task_rows: List[Dict[str, str]]
                    ) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """(rows that count, superseded rows). A Repeat/Back or an uncued trip keeps
    the old attempt with ``superseded == 1``; drop those before counting.
    Rows that still say ``UNCUED`` had no cue and are not a choice either way."""
    counted = [r for r in task_rows if r.get("superseded", "") != "1"]
    superseded = [r for r in task_rows if r.get("superseded", "") == "1"]
    return counted, superseded


def accuracy(counted: List[Dict[str, str]]) -> Optional[float]:
    """Fraction correct over CORRECT + INCORRECT rows (UNCUED/ABANDONED excluded)."""
    scored = [r for r in counted if r.get("outcome") in ("CORRECT", "INCORRECT")]
    if not scored:
        return None
    return sum(r["outcome"] == "CORRECT" for r in scored) / len(scored)


def excursion_proto(header: Dict[str, str]) -> int:
    """Excursions file version. In ``proto=1`` files (all Cohort 1 sessions before
    docs/decisions/0239) every stem trip says ``scored``, so their ``scored``
    count is too high; ``proto=2`` files say scored / uncued / denied."""
    try:
        return int(header.get("proto", "1"))
    except ValueError:
        return 1


# ------------------------------------------- Trap 5: the 16-bit frame counter

def unwrap_block_ids(ids: List[int]) -> List[int]:
    """cam_block_id in recording order -> a counter that never restarts.
    65535 is followed by 1, so 65535, 1, 2 becomes 65535, 65536, 65537 and the
    difference between two values is the true number of frames between them.

    Each id moves from the previous one by the shortest step around the cycle,
    forward or back. DLC head rows can be one frame out of order, also right at
    a restart (65533, 1, 65535, 3); "every big drop is a restart" would count
    that as two restarts and lose every row after it (docs/decisions/0250)."""
    out: List[int] = []
    for i in ids:
        if not out:
            out.append(i)
            continue
        step = (i - out[-1]) % CAM_BLOCK_ID_CYCLE
        if step > CAM_BLOCK_ID_CYCLE // 2:
            step -= CAM_BLOCK_ID_CYCLE
        out.append(out[-1] + step)
    return out


def _ints(rows: List[Dict[str, str]], column: str) -> List[Optional[int]]:
    out: List[Optional[int]] = []
    for r in rows:
        try:
            out.append(int(r.get(column, "")))
        except ValueError:
            out.append(None)
    return out


def join_dlc_to_sidecar(frames: List[Dict[str, str]],
                        dlc_rows: List[Dict[str, str]]) -> Dict[int, Dict[str, str]]:
    """{sidecar frame_idx: DLC head row} matched on the unwrapped cam_block_id.

    Bundles from format 8 on (December 2026) have ``cam_block_id_unwrapped`` in
    BOTH files, counted from the same start frame, so they are joined on it
    directly. In older bundles each file is unwrapped on its own, in its own row
    order (a DLC head file may already carry the column), then joined
    (docs/decisions/0250, 0252)."""
    def keyed(rows):
        pairs = [(r, b) for r, b in zip(rows, _ints(rows, "cam_block_id")) if b is not None]
        return [(r, u) for (r, _), u in zip(pairs, unwrap_block_ids([b for _, b in pairs]))]

    def written(rows):
        return [(r, u) for r, u in zip(rows, _ints(rows, "cam_block_id_unwrapped"))
                if u is not None]
    dlc_has = bool(dlc_rows) and "cam_block_id_unwrapped" in dlc_rows[0]
    side_has = bool(frames) and "cam_block_id_unwrapped" in frames[0]
    dlc_by_id = {u: r for r, u in (written(dlc_rows) if dlc_has else keyed(dlc_rows))}
    out: Dict[int, Dict[str, str]] = {}
    for r, u in (written(frames) if side_has and dlc_has else keyed(frames)):
        if u in dlc_by_id:
            out[int(r["frame_idx"])] = dlc_by_id[u]
    return out


# ------------------------------------------------------ Trap 6: the clock fit

def load_clock_fit(path: str) -> Dict[str, Any]:
    """``sync/clock_fit_<id>.json`` (written by tmaze.tools.sync_fit) -> rate,
    per-segment offsets, segment bounds, verdict. Only trust a fit whose verdict
    is ``ok``. Fits written before December 2026 have no ``segment_bounds``
    (they all have one segment)."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    fit = doc.get("fit") or {}
    return {"rate": float(fit["rate"]),
            "offsets": {int(k): float(v) for k, v in fit["offsets"].items()},
            "segment_bounds": doc.get("segment_bounds") or [],
            "verdict": doc.get("verdict", fit.get("verdict")),
            "mad_ms": (fit.get("residual_ms") or {}).get("mad_ms")}


def host_iso_to_unix(iso: str) -> float:
    """A host ISO stamp (``*_iso`` columns, serial file) -> POSIX seconds, the
    axis of the sidecar's ``host_unix_s`` and of ``segment_bounds``. Stamps
    without a UTC offset (before format v4) are read as the PC's local time."""
    return datetime.fromisoformat(iso).timestamp()


# An event belongs to a segment only if its firmware ms lies in the segment's
# range (give or take 1 s) and its host time agrees with the segment's
# host-minus-firmware offset to within 5 s. Same constants as the rig's
# tmaze.core.sync.clockfit (docs/decisions/0251).
SEGMENT_FW_MARGIN_MS = 1000.0
SEGMENT_HOST_TOL_S = 5.0


def _segment_mismatch_s(b: Dict[str, Any], fw_ms: float, host_unix_s: float) -> Optional[float]:
    """Seconds between an event's host time and where this segment's clocks
    put it; None if the event cannot belong to the segment. Host stamps of
    serial lines are arrival times (never early), so the smaller of the first-
    and last-line offsets is the better one."""
    if not (float(b["first_fw_ms"]) - SEGMENT_FW_MARGIN_MS <= fw_ms
            <= float(b["last_fw_ms"]) + SEGMENT_FW_MARGIN_MS):
        return None
    offset = min(float(b["first_host_unix_s"]) - float(b["first_fw_ms"]) / 1000.0,
                 float(b["last_host_unix_s"]) - float(b["last_fw_ms"]) / 1000.0)
    miss = abs(host_unix_s - fw_ms / 1000.0 - offset)
    return miss if miss <= SEGMENT_HOST_TOL_S else None


def _only_segment(fit: Dict[str, Any]) -> int:
    if len(fit["segment_bounds"]) <= 1 and len(fit["offsets"]) == 1:
        return next(iter(fit["offsets"]))
    if not fit["segment_bounds"]:
        raise ValueError("clock fit has several segments but no segment_bounds: "
                         "re-run python -m tmaze.tools.sync_fit <bundle> --refit")
    raise ValueError("clock fit has several segments: pass segment= or host_unix_s=")


def segment_of_event(fit: Dict[str, Any], fw_ms: float, host_unix_s: float) -> Optional[int]:
    """The firmware clock segment of an event stamped ``fw_ms`` on the Arduino
    and ``host_unix_s`` on the PC; None when no segment fits both. Do not use
    "the segment that started last before this time": a trial file's ``*_iso``
    is when the PC acted, which can come before the first line of the new
    segment reached it. Same rule as ``tmaze.core.sync.clockfit.segment_of_event``."""
    if not fit["segment_bounds"]:
        return _only_segment(fit)
    cands = [(m, int(b["segment"])) for b in fit["segment_bounds"]
             for m in [_segment_mismatch_s(b, fw_ms, host_unix_s)] if m is not None]
    return min(cands)[1] if cands else None


def apply_clock_fit(fit: Dict[str, Any], fw_ms: float, segment: Optional[int] = None,
                    host_unix_s: Optional[float] = None) -> Optional[float]:
    """Firmware ms -> camera ticks. The segment is ``segment`` when given, else
    ``segment_of_event`` with ``host_unix_s`` (the event's host time, e.g. from
    the trial row's matching ``*_iso`` column), else the only one. None when no
    segment fits or it has no offset (no LED blinks were matched in it)."""
    if segment is not None:
        seg: Optional[int] = segment
    elif host_unix_s is not None:
        seg = segment_of_event(fit, fw_ms, host_unix_s)
    else:
        seg = _only_segment(fit)
    if seg is None or seg not in fit["offsets"]:
        return None
    return fw_ms_to_cam_ticks(fw_ms, seg, fit)


def invert_clock_fit(fit: Dict[str, Any], ticks: float, segment: Optional[int] = None,
                     host_unix_s: Optional[float] = None) -> Optional[Tuple[float, int]]:
    """Camera ticks -> (firmware ms, segment). With ``host_unix_s`` (a video
    frame's sidecar stamp) each fitted segment is tried and kept only if the
    firmware ms it gives fits that segment. None when none does."""
    if segment is None and host_unix_s is not None and fit["segment_bounds"]:
        cands = []
        for b in fit["segment_bounds"]:
            seg_b = int(b["segment"])
            if seg_b not in fit["offsets"]:
                continue
            m = _segment_mismatch_s(b, cam_ticks_to_fw_ms(ticks, seg_b, fit), host_unix_s)
            if m is not None:
                cands.append((m, seg_b))
        seg = min(cands)[1] if cands else None
    else:
        seg = segment if segment is not None else _only_segment(fit)
    if seg is None or seg not in fit["offsets"]:
        return None
    return cam_ticks_to_fw_ms(ticks, seg, fit), seg


def fw_ms_to_cam_ticks(fw_ms: float, segment: int, fit: Dict[str, Any]) -> float:
    """Firmware ms -> camera clock ticks: ``offset[segment] + rate * fw_ms``."""
    return fit["offsets"][segment] + fit["rate"] * fw_ms


def cam_ticks_to_fw_ms(ticks: float, segment: int, fit: Dict[str, Any]) -> float:
    """Camera clock ticks -> firmware ms (the inverse of the line above)."""
    return (ticks - fit["offsets"][segment]) / fit["rate"]


def nearest_frame(frames: List[Dict[str, str]], ticks: float) -> Optional[int]:
    """frame_idx of the saved frame whose cam_timestamp is closest to ``ticks``."""
    pairs = sorted((t, int(r["frame_idx"]))
                   for r, t in zip(frames, _ints(frames, "cam_timestamp")) if t is not None)
    if not pairs:
        return None
    times = [t for t, _ in pairs]
    k = bisect.bisect_left(times, ticks)
    best = min((j for j in (k - 1, k) if 0 <= j < len(pairs)),
               key=lambda j: abs(times[j] - ticks))
    return pairs[best][1]


# ------------------------------------------------ Trap 7: angles and video time

def image_heading_to_math_deg(head_dir_deg: float) -> float:
    """Sidecar ``head_dir_deg`` is measured on the IMAGE: 0 = image right,
    90 = image DOWN (rows count downward). This returns the usual maths angle
    (0 = right, 90 = up, counter-clockwise), in (-180, 180]."""
    a = (-head_dir_deg) % 360.0
    return a - 360.0 if a > 180.0 else a


def frame_times_s(frames: List[Dict[str, str]], header: Dict[str, str]) -> List[Optional[float]]:
    """Per-frame time in seconds on the camera clock (cam_timestamp / tick rate).
    Never use the video file's own timestamps: they assume a perfect frame rate."""
    tick_hz = float(header.get("cam_timestamp_tick_hz") or DEFAULT_CAM_TICK_HZ)
    return [None if t is None else t / tick_hz for t in _ints(frames, "cam_timestamp")]


# ------------------------------------------------------------- whole bundle

def _load_json(path: Optional[str]) -> Dict[str, Any]:
    if not path:
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def video_segments(manifest: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The session's video segments from the manifest's ``video`` block
    (format 12+, docs/decisions/0314), or None for an older bundle, whose one
    video is ``video/<id>.mp4``. A session can have no video, or several
    segments with gaps between them; ``camera_sidecar`` is then segment 1 only,
    so never treat it as the whole session."""
    block = manifest.get("video")
    if not isinstance(block, dict):
        return None
    return [s for s in block.get("segments") or [] if isinstance(s, dict)]


def load_bundle(bundle_dir: str) -> Dict[str, Any]:
    """Read every stream that exists in ``bundle_dir``; missing ones are None."""
    bundle_dir = os.path.abspath(bundle_dir)
    sid = os.path.basename(bundle_dir.rstrip("\\/"))
    manifest = _load_json(os.path.join(bundle_dir, f"session_{sid}.json"))
    sid = manifest.get("session_id", sid)
    streams = resolve_streams(manifest, bundle_dir, sid)
    out: Dict[str, Any] = {
        "session_id": sid, "manifest": manifest, "streams": streams,
        # Absent label keys (every Cohort 1 bundle) mean a Phase 3 task session.
        "session_mode": manifest.get("session_mode") or "phase3",
        "format": _load_json(streams.get("format")),
        "video_segments": video_segments(manifest),
    }
    out["serial"] = read_serial(streams["serial_full"]) if "serial_full" in streams else None
    if out["serial"] is not None:
        try:
            out["polarity"], out["polarity_source"] = resolve_polarity(out["format"], out["serial"])
            out["sensor_events"] = sensor_events(out["serial"], out["polarity"])
        except ValueError as e:
            out["polarity"], out["polarity_source"], out["sensor_events"] = None, str(e), None
    for key in ("phase3_task", "phase3_excursions", "rules_task", "camera_sidecar",
                "dlc_head", "sync_led_events"):
        out[key] = read_commented_csv(streams[key]) if key in streams else None
    if out["phase3_task"] is not None:
        out["trials"], out["superseded"] = counting_trials(out["phase3_task"][1])
    out["clock_fit"] = (load_clock_fit(streams["sync_clock_fit"])
                        if "sync_clock_fit" in streams else None)
    return out


def summarize(b: Dict[str, Any]) -> List[str]:
    """Human-readable summary lines for ``load_bundle``'s result."""
    lines = [f"session {b['session_id']}  mode={b['session_mode']}",
             "streams found: " + ", ".join(sorted(b["streams"]))]
    if b.get("serial") is not None:
        n_seg = 1 + max((r["segment"] for r in b["serial"]), default=0)
        lines.append(f"serial: {len(b['serial'])} lines, {n_seg} firmware clock segment(s); "
                     f"polarity={b['polarity']} ({b['polarity_source']})")
    if b.get("phase3_task") is not None:
        uncued = sum(r.get("outcome") == "UNCUED" for r in b["trials"])
        acc = accuracy(b["trials"])
        lines.append(f"trials: {len(b['trials'])} counted, {len(b['superseded'])} superseded, "
                     f"{uncued} UNCUED; accuracy "
                     + ("n/a" if acc is None else f"{acc:.1%}"))
    if b.get("phase3_excursions") is not None:
        proto = excursion_proto(b["phase3_excursions"][0])
        note = " (proto 1: 'scored' counts every stem trip)" if proto < 2 else ""
        lines.append(f"excursions: {len(b['phase3_excursions'][1])} rows, proto={proto}{note}")
    if b.get("rules_task") is not None:
        lines.append(f"rules events: {len(b['rules_task'][1])} rows")
    fit = b.get("clock_fit")
    if fit is not None:
        lines.append(f"clock fit: verdict={fit['verdict']} rate={fit['rate']:.3f} ticks/ms "
                     f"segments={sorted(fit['offsets'])}")
        for s in fit["segment_bounds"]:
            lines.append(f"  segment {s['segment']}: {s['first_host_iso']} .. "
                         f"{s['last_host_iso']}"
                         + ("" if s["fitted"] else " (no offset: cannot be placed on video)"))
        n_seg = 1 + max((r["segment"] for r in b.get("serial") or []), default=0)
        if (b.get("serial") is not None and fit["segment_bounds"]
                and n_seg != len(fit["segment_bounds"])):
            lines.append(f"  WARNING: the serial file has {n_seg} segment(s) by this "
                         "script's count but the clock fit lists "
                         f"{len(fit['segment_bounds'])}; trust the clock fit's list")
    segs = b.get("video_segments")
    if segs is not None:
        lines.append(f"video segments: {len(segs)}"
                     + "".join(f"\n  segment {s.get('n')}: {s.get('video')} "
                               f"(started by {s.get('started_by')}, "
                               f"ended by {s.get('ended_by') or 'unknown'})" for s in segs))
        if len(segs) > 1:
            lines.append("  WARNING: the video sidecar below is segment 1 only, "
                         "not the whole session")
    if b.get("camera_sidecar") is not None:
        header, frames = b["camera_sidecar"]
        ids = [i for i in _ints(frames, "cam_block_id") if i is not None]
        wraps = sum(1 for a, c in zip(ids, ids[1:]) if c < a - CAM_BLOCK_ID_CYCLE // 2)
        lines.append(f"video sidecar: {len(frames)} frames, {wraps} cam_block_id restart(s)")
        if b.get("dlc_head") is not None:
            joined = join_dlc_to_sidecar(frames, b["dlc_head"][1])
            lines.append(f"DLC head rows joined to frames: {len(joined)}")
        events = b.get("sensor_events") or []
        if fit is not None:
            first = next((e for e in events if e["active"] and e["segment"] in fit["offsets"]), None)
            if first is not None:
                ticks = apply_clock_fit(fit, first["ms"],
                                        host_unix_s=host_iso_to_unix(first["iso"]))
                where = ("not placed (no segment fits)" if ticks is None
                         else f"video frame {nearest_frame(frames, ticks)}")
                lines.append(f"first active {first['kind']}{first['index']} at fw {first['ms']} ms "
                             f"-> {where}")
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python examples/load_bundle_minimal.py <bundle_dir>")
        return 2
    for line in summarize(load_bundle(argv[0])):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
