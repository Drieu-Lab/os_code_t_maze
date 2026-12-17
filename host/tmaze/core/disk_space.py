"""
disk_space.py - free-disk-space display decision (pure core).

The Session panel shows how much room is left on the drive where the session
bundles are written, and flags it red when free space runs low (docs/decisions/
0151). The only logic that isn't Tk/OS wiring is turning a raw free-byte count +
the operator's threshold into (a) a short human label and (b) a yes/no "is this
low?" flag. That decision is pulled out here so it is stdlib-only and
headless-testable, like the other pure cores (session_timer.py, behavior_stats.py);
the Tk shell (session_controller.py) measures the disk via ``shutil.disk_usage``
and paints the label.

``free_bytes = None`` means the drive couldn't be measured (e.g. the folder's
path doesn't exist yet); we surface that as an explicit "unknown" rather than a
misleading 0 GB, and treat unknown as low so it draws attention.

The same module decides whether there is room for a session (design section 9,
docs/decisions/0317): :func:`start_space_check` before Start, and
:func:`storage_level` while recording. Both estimate the space a recording
needs from measured rates, so the thresholds follow the camera and codec
rather than a fixed number of GB.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

_BYTES_PER_GB = 1024 ** 3

# Measured recording rates, bytes per hour (docs/decisions/0317). H.264: the
# largest of 11 Cohort 1 sessions (CRF 18, 1280x1024, 25 fps, rat on the maze;
# range 14.3-15.1 GB/h). FFV1: ADR-0013's bench, ~70 MB/s at ~42 fps, kept as
# measured although the rig now runs at 25 fps. Everything else in a bundle
# (serial, trial, tracking and head files) measured ~0.03 GB/h; 0.1 covers it.
H264_BYTES_PER_HOUR = 15.1e9
FFV1_BYTES_PER_HOUR = 252e9
BEHAVIOR_BYTES_PER_HOUR = 0.1e9
VIDEO_BYTES_PER_HOUR = {"h264": H264_BYTES_PER_HOUR, "ffv1": FFV1_BYTES_PER_HOUR}

# Margin on every rate for scenes that compress worse than those measured.
SAFETY_FACTOR = 1.5
# Room kept free to finish the video file and close every behavioural file;
# about 100x the non-video content of a measured 41-minute bundle.
CLOSE_RESERVE_BYTES = 2e9
# Session length assumed at Start when there is no time limit (count limit
# only, or Free Recording): 1.5x the longest current limit (60 min). Owner,
# 2026-12-17.
NO_TIME_LIMIT_MINUTES = 90.0
# Recording time left at which space becomes critical (pause between trials,
# close the segment) and then urgent (pause now).
CRITICAL_MINUTES = 10.0
IMMEDIATE_MINUTES = 2.0

LEVEL_OK = "ok"
LEVEL_LOW = "low"
LEVEL_CRITICAL = "critical"
LEVEL_IMMEDIATE = "immediate"


@dataclass(frozen=True)
class DiskStatus:
    """The Session panel's free-space readout: the text to show, whether it is
    below the warning threshold (paint it red), and the measured free GB (``None``
    when the drive couldn't be read)."""
    text: str
    is_low: bool
    free_gb: Optional[float]


def disk_status(free_bytes: Optional[int],
                warn_gb: float) -> DiskStatus:
    """Turn a raw free-byte count and a warning threshold (GB) into the readout.

    ``free_bytes`` is ``None`` when the drive couldn't be measured; that shows as
    "Disk: unknown" and counts as low (so the operator notices). Otherwise the
    label is ``Disk: <N> GB free`` and ``is_low`` is true when the free space is
    at or below ``warn_gb``.
    """
    if free_bytes is None:
        return DiskStatus(text="Disk: unknown", is_low=True, free_gb=None)
    free_gb = free_bytes / _BYTES_PER_GB
    # Whole GB above ~10 GB (no false precision), one decimal when low so a
    # nearly-full drive reads e.g. "2.4 GB free" rather than a blunt "2 GB".
    shown = f"{free_gb:.0f}" if free_gb >= 10 else f"{free_gb:.1f}"
    return DiskStatus(text=f"Disk: {shown} GB free",
                      is_low=free_gb <= warn_gb,
                      free_gb=free_gb)


def recording_rate(video_codec: Optional[str]) -> float:
    """Bytes per hour a saved session is assumed to write, margin included.

    ``video_codec`` is ``"h264"`` or ``"ffv1"``, or None when video is off. An
    unrecognised codec is assumed to be as large as lossless FFV1."""
    video = 0.0
    if video_codec is not None:
        video = VIDEO_BYTES_PER_HOUR.get(str(video_codec).lower(),
                                         FFV1_BYTES_PER_HOUR)
    return (video + BEHAVIOR_BYTES_PER_HOUR) * SAFETY_FACTOR


def space_needed(video_codec: Optional[str], minutes: float) -> float:
    """Bytes to record ``minutes`` more and then close every file."""
    return (recording_rate(video_codec) * max(0.0, float(minutes)) / 60.0
            + CLOSE_RESERVE_BYTES)


def _gb(nbytes: float) -> str:
    return f"{nbytes / _BYTES_PER_GB:.1f} GB"


@dataclass(frozen=True)
class StartSpace:
    """Whether a saved session may start: ``ok``, the bytes it needs, and the
    plain-language reason when it may not ("" when ok)."""
    ok: bool
    needed_bytes: float
    reason: str


def start_space_check(free_bytes: Optional[int], video_codec: Optional[str],
                      max_minutes: Optional[float]) -> StartSpace:
    """Is there room for this session, including room to close its files?

    ``max_minutes`` is the session's time limit, or None when it has none
    (then :data:`NO_TIME_LIMIT_MINUTES` is assumed). A drive that cannot be
    measured refuses Start: room to close the records cannot be shown."""
    minutes = NO_TIME_LIMIT_MINUTES if max_minutes is None else float(max_minutes)
    needed = space_needed(video_codec, minutes)
    if free_bytes is None:
        return StartSpace(False, needed,
                          "Cannot measure free space on the recordings drive, so "
                          "there may be no room to save this session. Check the "
                          "recordings folder (Storage...) and try again.")
    if free_bytes < needed:
        what = (f"{minutes:g} min of {video_codec} video" if video_codec
                else f"{minutes:g} min of session files")
        return StartSpace(False, needed,
                          f"Not enough disk space for this session: it needs about "
                          f"{_gb(needed)} ({what} plus room to close the files) "
                          f"and {_gb(free_bytes)} is free. Free some space or "
                          f"choose another recordings folder.")
    return StartSpace(True, needed, "")


def storage_level(free_bytes: Optional[int], video_codec: Optional[str],
                  warn_gb: float,
                  minutes_left: Optional[float] = None) -> str:
    """How urgent free space is during a saved session.

    :data:`LEVEL_IMMEDIATE` below :data:`IMMEDIATE_MINUTES` of recording plus
    the closing reserve, :data:`LEVEL_CRITICAL` below
    :data:`CRITICAL_MINUTES`, :data:`LEVEL_LOW` at or below the operator's
    ``warn_gb`` or below what the rest of the session needs
    (``minutes_left``, None when there is no time limit), else
    :data:`LEVEL_OK`. A drive that cannot be measured is only low: a write
    that actually fails is caught as a lost record or lost video."""
    if free_bytes is None:
        return LEVEL_LOW
    if free_bytes < space_needed(video_codec, IMMEDIATE_MINUTES):
        return LEVEL_IMMEDIATE
    if free_bytes < space_needed(video_codec, CRITICAL_MINUTES):
        return LEVEL_CRITICAL
    if free_bytes / _BYTES_PER_GB <= warn_gb:
        return LEVEL_LOW
    if minutes_left is not None and free_bytes < space_needed(video_codec,
                                                              minutes_left):
        return LEVEL_LOW
    return LEVEL_OK
