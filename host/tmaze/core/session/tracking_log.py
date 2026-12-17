"""tracking_log.py - the session's tracking file, independent of video.

Every tracker result of a session becomes one row of
``tracking/<id>_tracking.csv`` (format 12, docs/decisions/0314 and 0315),
whether or not video is being saved. A row says when its frame was grabbed
(``host_unix_s``, ``cam_block_id``), and, only when that same frame is
confirmed written to a video segment, which segment and frame
(``video_segment``, ``video_frame_idx``). A frame the video never got (a
dropped queue entry, a failed write, video off) leaves both blank: a blank is
"not linked", never a guess.

Three threads feed one :class:`TrackingTimeline`:

- the camera grab thread notes each grabbed frame (:meth:`note_grab`): its
  wall time, its never-restarting frame count and, when the frame was queued
  for a session segment, that recording's token;
- the track worker adds each result (:meth:`add`);
- the encoder reports each frame it wrote (:meth:`saved`) and each recording
  it finished (:meth:`closed`).

Rows leave in grab order. A row waiting for the encoder is released when the
frame is written, when its recording closes, or after ``LINK_WAIT_S`` (the
encoder is late or stuck: tracking keeps flowing and the link stays blank).

:class:`TrackingFile` writes the released rows from its own thread, so disk
latency never reaches the tracker, and flushes to disk at least once a second
like the video sidecar (docs/decisions/0174).

Stdlib only. Headless tests: python -m unittest tests.test_tracking_log
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from tmaze.core import runtime_errors

# How long a row waits for the encoder to confirm its frame. Longer than the
# encoder normally lags (a few frames), short enough that a stuck video writer
# cannot hold back tracking (docs/decisions/0315).
LINK_WAIT_S = 2.0
# Grabs noted but not (yet) tracked: the track worker takes the newest frame,
# so older notes are never asked for. ~4 s at 30 fps.
_NOTES_KEPT = 120
# Written frames remembered for a result that arrives after the encoder.
_SAVED_KEPT_S = 10.0
WRITE_INTERVAL_S = 0.1
FLUSH_INTERVAL_S = 1.0
ERROR_SOURCE = "tracking_file"


@dataclass
class _Row:
    mono: float
    wall: float
    token: Optional[int]
    block_id: object
    count: Optional[int]
    cam_ts: object
    values: Tuple
    link: Optional[Tuple[int, int]] = None
    done: bool = False


def _cell(v) -> str:
    return "" if v is None else str(v)


def _frame_key(wall: float, block_id) -> Tuple[float, str]:
    """One grabbed frame, as both the grab thread and the encoder see it
    (the sidecar writes a missing BlockID as "")."""
    return wall, _cell(block_id)


class TrackingTimeline:
    """Orders tracker results and links them to saved video frames (see the
    module docstring). ``anchor_block_id`` / ``anchor_count`` are the newest
    frame's BlockID and never-restarting count when the session started;
    ``cam_block_id_unwrapped`` counts from that BlockID, as video segment 1's
    sidecar does (docs/decisions/0252)."""

    def __init__(self, anchor_block_id: Optional[int], anchor_count: Optional[int]):
        self._lock = threading.Lock()
        self._anchor = (anchor_block_id, anchor_count)
        self._notes: "OrderedDict[float, Tuple[float, Optional[int], Optional[int]]]" = OrderedDict()
        self._saved: "OrderedDict[Tuple[float, str], Optional[Tuple[int, int, int]]]" = OrderedDict()
        self._closed: set = set()
        self._pending: "deque[_Row]" = deque()
        self._finished = False

    def note_grab(self, mono: float, wall: float, count: Optional[int],
                  token: Optional[int]) -> None:
        """Grab thread: one frame grabbed (``token`` = the session recording
        it was queued for, else None)."""
        with self._lock:
            if self._finished:
                return
            # Two grabs on one clock reading cannot be told apart: no row.
            self._notes[mono] = None if mono in self._notes else (wall, count, token)
            while len(self._notes) > _NOTES_KEPT:
                self._notes.popitem(last=False)

    def add(self, mono: float, block_id, cam_ts, values: Sequence) -> bool:
        """Track worker: one result for the frame grabbed at ``mono``. False
        (no row) for a frame grabbed before the session or no longer noted."""
        with self._lock:
            note = None if self._finished else self._notes.pop(mono, None)
            if note is None:
                return False
            wall, count, token = note
            saved = self._saved.get(_frame_key(wall, block_id))
            link = saved[1:] if saved is not None and saved[0] == token else None
            done = token is None or link is not None or token in self._closed
            self._pending.append(_Row(mono, wall, token, block_id, count, cam_ts,
                                      tuple(values), link, done))
            return True

    def saved(self, wall: float, block_id, token: int, segment: int,
              frame_idx: int) -> None:
        """Encoder: the frame grabbed at ``wall`` with camera ``block_id`` is
        frame ``frame_idx`` of video segment ``segment``, written by recording
        ``token``. Only a row of that frame queued for that same recording is
        linked."""
        key = _frame_key(wall, block_id)
        with self._lock:
            if key in self._saved:
                # Two saved frames that look the same: link neither.
                self._saved[key] = None
                for row in self._pending:
                    if _frame_key(row.wall, row.block_id) == key:
                        row.link = None
                return
            self._saved[key] = (token, segment, frame_idx)
            while self._saved and next(iter(self._saved))[0] < wall - _SAVED_KEPT_S:
                self._saved.popitem(last=False)
            for row in self._pending:
                if (_frame_key(row.wall, row.block_id) == key and row.token == token
                        and not row.done):
                    row.link, row.done = (segment, frame_idx), True

    def closed(self, token: int) -> None:
        """Encoder: recording ``token`` is finished; no more of its frames
        will be written."""
        with self._lock:
            self._closed.add(token)
            for row in self._pending:
                if row.token == token:
                    row.done = True

    def take_ready(self, now_mono: float, finish: bool = False) -> List[List[str]]:
        """Rows ready to write, in grab order. ``finish`` releases every row
        and stops accepting more."""
        out = []
        with self._lock:
            while self._pending:
                head = self._pending[0]
                if not (head.done or finish or now_mono - head.mono > LINK_WAIT_S):
                    break
                out.append(self._render(self._pending.popleft()))
            if finish:
                self._finished = True
        return out

    def _render(self, row: _Row) -> List[str]:
        anchor, anchor_count = self._anchor
        unwrapped = (anchor + row.count - anchor_count
                     if None not in (anchor, anchor_count, row.count) else None)
        segment, frame_idx = row.link if row.link is not None else (None, None)
        return ([f"{row.wall:.6f}", _cell(row.block_id), _cell(unwrapped),
                 _cell(row.cam_ts), _cell(segment), _cell(frame_idx)]
                + [_cell(v) for v in row.values])


class TrackingFile:
    """Writes a :class:`TrackingTimeline` to ``path`` from its own thread.

    The header and column row are written and flushed to disk in the
    constructor, so a file that cannot be created fails Start (raises
    ``OSError``). After a write error the file stops growing, the error is
    reported once under ``tracking_file`` and :attr:`failed` is set; rows are
    still drained so memory does not grow."""

    def __init__(self, path: str, header: Dict[str, object], columns: Sequence[str],
                 timeline: TrackingTimeline,
                 clock: Callable[[], float] = time.monotonic):
        self.path = path
        self.timeline = timeline
        self.failed = False
        self._clock = clock
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._fh = open(path, "x", encoding="utf-8", newline="")
        try:
            for key, value in header.items():
                self._fh.write(f"# {key}: {_cell(value)}\n")
            self._fh.write(",".join(columns) + "\n")
            self._fh.flush()
            os.fsync(self._fh.fileno())
        except OSError:
            self._fh.close()
            raise
        self._last_flush = clock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="tracking-file", daemon=True)
        self._thread.start()

    def close(self, timeout: float) -> bool:
        """Write every remaining row and close the file. False if the writer
        did not finish within ``timeout`` s."""
        self._stop.set()
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _run(self) -> None:
        try:
            while not self._stop.wait(WRITE_INTERVAL_S):
                self._drain(False)
            self._drain(True)
        finally:
            try:
                self._fh.close()
            except OSError as exc:
                self._fail(exc)

    def _drain(self, finish: bool) -> None:
        rows = self.timeline.take_ready(self._clock(), finish)
        if self.failed:
            return
        try:
            for row in rows:
                self._fh.write(",".join(row) + "\n")
            now = self._clock()
            if finish or now - self._last_flush >= FLUSH_INTERVAL_S:
                self._fh.flush()
                os.fsync(self._fh.fileno())
                self._last_flush = now
        except Exception as exc:   # any failure stops the file and is reported (ADR-0318)
            self._fail(exc)

    def _fail(self, exc: BaseException) -> None:
        if not self.failed:
            self.failed = True
            runtime_errors.report(ERROR_SOURCE, exc, kind=runtime_errors.KIND_WRITE)
