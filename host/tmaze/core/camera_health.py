"""camera_health.py - pure helpers for camera acquisition-health accounting.

Kept stdlib-only and headless-testable so the Tk/pypylon camera shell
(``tmaze.ui.camera_view``) stays thin (pure core + thin shell). See
docs/decisions/0147.
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional, Tuple

# The camera's BlockID counts 1..65535 and then starts again at 1 (GigE Vision
# 1.x reserves 0), so frame-number arithmetic is modulo 65535; see
# docs/decisions/0241.
CAM_BLOCK_ID_MODULUS = 65535


def block_id_step(older: int, newer: int) -> int:
    """Frames from ``older`` forward to ``newer`` across the 65535 -> 1 wrap
    (0..65534). A ``newer`` that is really behind ``older`` comes out near
    65534, so callers treat large steps as "not ahead"."""
    return (int(newer) - int(older)) % CAM_BLOCK_ID_MODULUS


class BlockIdUnwrapper:
    """Turns BlockIDs, fed in recording order, into a count that never
    restarts: each id moves from the previous one by the shortest step around
    the 1..65535 cycle, forward or back, so 65535, 1 becomes 65535, 65536.

    Shortest step, not "a big drop is a restart": the DLC head file is written
    from two threads, so a row can come one frame late, also right at a restart
    (``65533, 1, 65535, 3``), and that must not count as two restarts. Each
    value is the raw id plus 65535 per restart; see docs/decisions/0250.

    ``anchor`` is a BlockID seen just before the first fed id (the newest frame
    when recording started). Counting from it, rather than from each file's own
    first row, gives the sidecar and the DLC head file the same unwrapped value
    for the same frame even when a restart falls between their first rows
    (docs/decisions/0252). None = count from the first fed id."""

    def __init__(self, anchor: Optional[int] = None) -> None:
        self._raw: Optional[int] = None
        self._unwrapped = 0
        if anchor is not None:
            self._raw = self._unwrapped = int(anchor)

    def feed(self, block_id) -> Optional[int]:
        """The unwrapped id, or None for a blank / non-numeric id (which
        leaves the count untouched)."""
        try:
            raw = int(block_id)
        except (TypeError, ValueError):
            return None
        if self._raw is None:
            self._unwrapped = raw
        else:
            step = block_id_step(self._raw, raw)
            if step > CAM_BLOCK_ID_MODULUS // 2:
                step -= CAM_BLOCK_ID_MODULUS
            self._unwrapped += step
        self._raw = raw
        return self._unwrapped


def fps_measured(saved_frames: int,
                 first_host_unix_s: Optional[float],
                 last_host_unix_s: Optional[float]) -> Optional[float]:
    """The recording's ACTUAL frame rate from the sidecar's host-grab stamps.

    The mp4 container timestamps frames at the *nominal* rate (``pts += 1`` at
    ``round(fps)``), so the video's own timestamps are not real time (review
    finding S5); the truth is the per-frame ``host_unix_s`` in the sidecar. This
    reduces that to one number a bundle reader can trust: the mean rate over the
    saved span = (N-1) intervals / (last - first grab time). Returns ``None`` when
    it can't be computed (< 2 frames, or a non-positive/absent span), so the
    caller writes ``null`` rather than a divide-by-zero or a fake rate.

    N-1 (not N) because N frames define N-1 inter-frame gaps; the difference is
    immaterial at session length but keeps the number honest for short clips.
    """
    if (saved_frames is None or saved_frames < 2
            or first_host_unix_s is None or last_host_unix_s is None):
        return None
    span = last_host_unix_s - first_host_unix_s
    if span <= 0:
        return None
    return (saved_frames - 1) / span


def recording_deltas(current: Mapping[str, int],
                     baseline: Mapping[str, int]) -> Dict[str, int]:
    """Per-recording counter deltas = current cumulative minus the snapshot taken
    when the recording opened (docs/decisions/0147, review finding L8).

    The camera-health counters (``grabbed`` / ``src_drops`` / ``incomplete`` /
    ``queue_drops`` / ``track_skips``) run cumulatively since app launch; only
    ``saved`` resets per recording. Subtracting the open-time baseline gives the
    count FOR THIS recording - what a multi-recording session bundle needs to
    answer "how many drops happened in THIS video" (bug #260810_CameraSrcDrops),
    which the lifetime totals alone can't. A key present in ``current`` but not in
    ``baseline`` is treated as baseline 0; each delta is clamped at 0 so a counter
    reset / rollover can never report a negative."""
    out: Dict[str, int] = {}
    for k, v in current.items():
        d = v - baseline.get(k, 0)
        out[k] = d if d >= 0 else 0
    return out


def account_block_gap(last_block: Optional[int],
                      block_id: Optional[int]) -> Tuple[Optional[int], int]:
    """Fold one delivered frame's camera BlockID into the source-drop tally.

    The camera stamps every buffer it delivers - complete OR incomplete - with a
    monotonically increasing BlockID. A jump larger than +1 between consecutive
    *delivered* buffers means the camera produced frames the host never received
    at all (true source drops). Returns ``(new_last_block, src_drop_delta)``.

    Call this on EVERY delivered buffer, including incomplete ones. Advancing
    ``last_block`` on an incomplete grab is what stops it from manufacturing a
    phantom gap (and thus a phantom source drop) for the next good frame - the
    pre-0147 double-count where ``src-drop`` mirrored ``incomplete`` one-for-one
    (bug #260810_CameraSrcDrops).

    Edge cases: a missing BlockID (``None``) can't be reasoned about, so the
    tally is untouched; the first delivered frame seeds ``last_block`` with no
    drop; the 65535 -> 1 counter wrap is an ordinary step forward (ADR-0241); a
    duplicate or an out-of-order BlockID (one that is behind ``last_block``,
    i.e. more than half the counter range "ahead") keeps ``last_block`` and
    counts nothing, so the tally can never go negative.
    """
    if block_id is None:
        return last_block, 0
    if last_block is None:
        return block_id, 0
    step = block_id_step(last_block, block_id)
    if 0 < step < CAM_BLOCK_ID_MODULUS // 2:
        return block_id, step - 1
    return last_block, 0
