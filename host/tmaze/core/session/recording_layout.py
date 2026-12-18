"""recording_layout.py - which video segments and tracking file a session has.

A session can have zero or more stretches of video ("segments"): five trials
before video, forty filmed and three afterwards are 48 trials in ONE session
(docs/system-design.md sections 2 and 4). Tracking is meant to run through the
video-off stretches into its own file. This module is the one reader of that
layout for the audit and every offline tool (docs/decisions/0314):

- From format 12 the manifest holds a ``video`` block::

      "video": {"requested": true,
                "segments": [{"n": 1, "video": "video/<id>.mp4",
                              "sidecar": "video/<id>.csv",
                              "camera_stats": "video/<id>_camera_stats.json",
                              "dlc_head": "video/<id>_dlc_head.csv",
                              "start": {"wall": ..., "iso": ...},
                              "end": {"wall": ..., "iso": ...} or null,
                              "started_by": "start" | "operator" | "recovery",
                              "ended_by": "stop" | "operator" | "lost" | null,
                              "close_incomplete": true (only when set)}]}

  and ``streams.tracking`` names ``tracking/<id>_tracking.csv``. Segment 1
  keeps the single-file names (``<id>.mp4``) so a session filmed throughout
  looks exactly like an older one; segment N > 1 is ``<id>_vNN.*``. A null
  ``ended_by`` means nothing recorded why the segment ended (e.g. a crash).
- An older manifest has no block: its one video is ``streams.camera_video``
  (``video/<id>.mp4|.mkv``) and there is no tracking file.

A tool that handles only one video asks :func:`single_video_in` and reports its
reason instead of treating the first file as the whole session.

Stdlib only. The parsing is pure; the ``*_in(bundle)`` helpers read the disk.
Headless tests: python -m unittest tests.test_recording_layout
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

VIDEO_BLOCK = "video"
TRACKING_STREAM = "tracking"
TRACKING_SUBDIR = "tracking"
VIDEO_SUBDIR = "video"
VIDEO_EXTS = (".mp4", ".mkv")

# Why a segment started / ended. Deliberate video-off ("operator") is
# coverage, not a fault; "lost" is unexpected loss of requested video.
STARTED_BY = ("start", "operator", "recovery")
ENDED_BY = ("stop", "operator", "lost")

# The tracking file's leading columns; the sidecar's track_* / head_* / task_*
# columns follow in the sidecar's order. video_segment / video_frame_idx are
# blank while no segment was saving.
TRACKING_COLUMNS = ("host_unix_s", "cam_block_id", "cam_block_id_unwrapped",
                    "cam_timestamp", "video_segment", "video_frame_idx")

# Markers of a Start that never completed (docs/decisions/0297): the folder is
# preserved evidence, not a session.
START_FAILED = "START_FAILED.txt"
UNPUBLISHED = "UNPUBLISHED.json"


def segment_stem(session_id: str, n: int) -> str:
    """File stem of video segment ``n`` (1-based): ``<id>`` then ``<id>_v02``."""
    return session_id if n == 1 else f"{session_id}_v{n:02d}"


def tracking_path(session_id: str) -> str:
    """The tracking file's path relative to the bundle folder."""
    return f"{TRACKING_SUBDIR}/{session_id}_tracking.csv"


def new_segment(n: int, video: str, sidecar: str, start: Dict[str, Any],
                started_by: str) -> Dict[str, Any]:
    """A manifest ``video.segments`` entry for a segment just confirmed saving
    (the writer's side of :func:`from_manifest`). Paths are bundle-relative;
    ``start`` is a clock snapshot. Companion files are filled in once written."""
    if started_by not in STARTED_BY:
        raise ValueError(f"started_by {started_by!r}")
    return {"n": n, "video": video, "sidecar": sidecar, "camera_stats": None,
            "dlc_head": None, "start": start, "end": None,
            "started_by": started_by, "ended_by": None}


def end_segment(segment: Dict[str, Any], end: Optional[Dict[str, Any]],
                ended_by: str) -> bool:
    """Record why (and, when known, when) a segment ended. Only the first
    end counts; False if it had already ended."""
    if ended_by not in ENDED_BY:
        raise ValueError(f"ended_by {ended_by!r}")
    if segment.get("ended_by"):
        return False
    segment["end"], segment["ended_by"] = end, ended_by
    return True


@dataclass(frozen=True)
class Segment:
    """One stretch of saved video. Paths are relative to the bundle folder."""
    n: int
    video: Optional[str]
    sidecar: Optional[str]
    camera_stats: Optional[str] = None
    dlc_head: Optional[str] = None
    start_s: Optional[float] = None
    end_s: Optional[float] = None
    started_by: str = ""
    ended_by: str = ""
    # The writer had not closed the files when the session stopped waiting;
    # they may be incomplete or have changed afterwards.
    close_incomplete: bool = False


@dataclass(frozen=True)
class RecordingLayout:
    """``declared`` is False for a manifest before format 12 (no ``video``
    block); ``problem`` is non-empty when the block cannot be read."""
    declared: bool
    requested: Optional[bool]
    segments: Tuple[Segment, ...]
    tracking: Optional[str]
    problem: str = ""


def _wall(stamp: Any) -> Optional[float]:
    if isinstance(stamp, dict):
        w = stamp.get("wall")
        if isinstance(w, (int, float)) and not isinstance(w, bool):
            return float(w)
    return None


def _text(v: Any) -> Optional[str]:
    return v if isinstance(v, str) and v else None


def _segment(raw: Any, position: int) -> Tuple[Optional[Segment], str]:
    if not isinstance(raw, dict):
        return None, f"segment {position} is not an object"
    n = raw.get("n")
    if not isinstance(n, int) or isinstance(n, bool) or n != position:
        return None, f"segment {position} has number {n!r}"
    started_by = raw.get("started_by") or ""
    ended_by = raw.get("ended_by") or ""
    if started_by not in STARTED_BY:
        return None, f"segment {n} has started_by {started_by!r}"
    if ended_by and ended_by not in ENDED_BY:
        return None, f"segment {n} has ended_by {ended_by!r}"
    if _text(raw.get("video")) is None:
        return None, f"segment {n} names no video file"
    for key in ("video", "sidecar", "camera_stats", "dlc_head"):
        path = _text(raw.get(key)) or ""
        if os.path.isabs(path) or path[1:3] in (":\\", ":/") or ".." in path.replace("\\", "/").split("/"):
            return None, f"segment {n} {key} is not a path inside the bundle"
    return Segment(n, raw["video"], _text(raw.get("sidecar")),
                   _text(raw.get("camera_stats")), _text(raw.get("dlc_head")),
                   _wall(raw.get("start")), _wall(raw.get("end")),
                   started_by, ended_by,
                   raw.get("close_incomplete") is True), ""


def from_manifest(manifest: Optional[dict]) -> RecordingLayout:
    """The layout a session manifest describes (see the module docstring)."""
    manifest = manifest if isinstance(manifest, dict) else {}
    streams = manifest.get("streams") if isinstance(manifest.get("streams"), dict) else {}
    tracking = _text(streams.get(TRACKING_STREAM))
    if VIDEO_BLOCK not in manifest:
        video = _text(streams.get("camera_video"))
        sidecar = _text(streams.get("camera_sidecar"))
        segs = (Segment(1, video, sidecar, _text(streams.get("camera_stats")),
                        _text(streams.get("dlc_head")), started_by="start"),) \
            if video or sidecar else ()
        return RecordingLayout(False, None, segs, tracking)
    block = manifest[VIDEO_BLOCK]
    if not isinstance(block, dict) or not isinstance(block.get("segments"), list):
        return RecordingLayout(True, None, (), tracking, "the video block is unreadable")
    requested = block.get("requested")
    if not isinstance(requested, bool):
        return RecordingLayout(True, None, (), tracking,
                               "the video block does not say whether video was requested")
    segs: List[Segment] = []
    for i, raw in enumerate(block["segments"], 1):
        seg, why = _segment(raw, i)
        if seg is None:
            return RecordingLayout(True, requested, (), tracking, why)
        segs.append(seg)
    return RecordingLayout(True, requested, tuple(segs), tracking)


def single_video_problem(layout: RecordingLayout) -> str:
    """Why a one-video tool cannot treat this session's video as the whole
    session, or "" when it can (zero or one segment)."""
    if layout.problem:
        return f"unreadable video layout: {layout.problem}"
    if len(layout.segments) > 1:
        return (f"the session has {len(layout.segments)} video segments; this tool "
                "handles one video only (see docs/decisions/0314)")
    return ""


def tracking_times(lines: Iterable[str]) -> Tuple[Dict[str, str], List[float]]:
    """Tracking file rows -> (``# key: value`` header, host_unix_s per row).
    Rows without a readable time are skipped."""
    header: Dict[str, str] = {}
    times: List[float] = []
    col: Optional[int] = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        if line.startswith("#"):
            key, sep, value = line[1:].partition(":")
            if sep:
                header[key.strip()] = value.strip()
            continue
        parts = line.split(",")
        if col is None:
            names = [p.strip() for p in parts]
            col = names.index("host_unix_s") if "host_unix_s" in names else -1
            continue
        if 0 <= col < len(parts):
            try:
                times.append(float(parts[col]))
            except ValueError:
                pass
    return header, times


def gaps(times: Iterable[float], start: Optional[float], end: Optional[float],
         longest: float) -> List[Tuple[float, float]]:
    """Intervals of ``start..end`` longer than ``longest`` s with no time in
    ``times`` (the start and end edges count). Unknown edges are skipped."""
    ts = sorted(times)
    if start is not None:
        ts = [t for t in ts if t >= start]
    if end is not None:
        ts = [t for t in ts if t <= end]
    edges = ([start] if start is not None else []) + ts + ([end] if end is not None else [])
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a > longest]


# ----------------------------------------------------------------- disk

def resolve(bundle: str, rel: str) -> str:
    """A declared segment path (relative, either slash) under ``bundle``."""
    return os.path.join(bundle, *rel.replace("\\", "/").split("/"))


def start_not_confirmed_in(bundle: str) -> str:
    """Why this folder is a Start that never completed, or "" (ADR-0297)."""
    if os.path.lexists(os.path.join(bundle, START_FAILED)):
        return f"{START_FAILED} is present: Start was not confirmed"
    if os.path.lexists(os.path.join(bundle, UNPUBLISHED)):
        return f"{UNPUBLISHED} is present: Start was not confirmed"
    return ""


def layout_in(bundle: str) -> RecordingLayout:
    """The layout of the bundle folder's manifest. A folder without one reads
    as an older single-file bundle; one whose manifest exists but cannot be
    read has a problem, since it may list several segments."""
    sid = os.path.basename(os.path.normpath(bundle))
    name = f"session_{sid}.json"
    try:
        with open(os.path.join(bundle, name), encoding="utf-8") as fh:
            manifest = json.load(fh)
    except FileNotFoundError:
        manifest = None
    except (OSError, ValueError) as exc:
        return RecordingLayout(True, None, (), None,
                               f"{name} could not be read ({type(exc).__name__})")
    return from_manifest(manifest)


def legacy_video_in(bundle: str, session_id: str) -> Optional[str]:
    """``video/<id>.mp4|.mkv`` if present - the single-file naming."""
    for ext in VIDEO_EXTS:
        p = os.path.join(bundle, VIDEO_SUBDIR, session_id + ext)
        if os.path.isfile(p):
            return p
    return None


def single_video_in(bundle: str) -> Tuple[Optional[str], str]:
    """(the session's one video, "") for a one-video tool, or (None, why not).
    A folder with no video and no problem gives (None, ""). This is the only
    path a one-video tool may read: a file the manifest never confirmed, or
    the first of several files no manifest lists, is never the session
    (ADR-0320)."""
    sid = os.path.basename(os.path.normpath(bundle))
    layout = layout_in(bundle)
    why = single_video_problem(layout)
    if why:
        return None, why
    if layout.declared:
        if not layout.segments:
            stray = legacy_video_in(bundle, sid)
            if stray:
                return None, (f"{VIDEO_SUBDIR}/{os.path.basename(stray)} is not a "
                              "video segment the manifest confirmed")
            return None, ""
        path = resolve(bundle, layout.segments[0].video)
        return (path, "") if os.path.isfile(path) else (None, "")
    if _later_segment_files(bundle, sid):
        return None, ("later video segment files are present but no manifest "
                      "lists them")
    return legacy_video_in(bundle, sid), ""


def _later_segment_files(bundle: str, session_id: str) -> List[str]:
    """Video files named as segment 2 or later (``<id>_vNN.<ext>``)."""
    folder = os.path.join(bundle, VIDEO_SUBDIR)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    pattern = re.compile(re.escape(session_id) + r"_v\d{2}(\.[A-Za-z0-9]+)$")
    return sorted(n for n in names
                  if (m := pattern.match(n)) and m.group(1).lower() in VIDEO_EXTS)
