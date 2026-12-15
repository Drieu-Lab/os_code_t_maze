"""
vision_actuator.py - the shared vision-actuator skeleton (ADR-0043 pattern).

Both host-owned task controllers - the Rules engine (``rules_view.py``) and
Phase 3 (``phase3_controller.py``) - drive reward / DAC hardware off the shared
maze-state pipeline's FAST view (``maze_pipeline``, ADR-0042). They independently
grew the *same* concurrency skeleton (ADR-0043); this module factors that
skeleton into one base class both mix in (ADR-0053, refactor A).

The skeleton, in one place:

  - **Fast-view subscription.** The pipeline pushes each frame INLINE on the
    tracking worker to ``_on_fast_state``, which must stay cheap - it only
    ENQUEUES the bundle for the actuation thread (never touches Tk or a core).
  - **Bounded hand-off queue.** ``_enqueue_act`` puts items on a fixed-size queue,
    dropping (and counting, as a lag indicator) the newest on overflow rather
    than blocking the worker or the serial reader.
  - **A single dedicated actuation thread.** While running, ``_actuation_loop``
    alone calls the engine / task cores, so they need no lock on
    the hot path: it drains the queue and hands each item to
    ``_process_act_item`` with the current snapshot, read once (atomically).
  - **An atomic Tk->thread snapshot.** The Tk poll builds an immutable snapshot
    of the gate state and assigns it to ``self._act_snapshot``; the thread reads
    the whole reference, so it never reads live Tk state or a live core config.

This base owns NO task / reward / DAC policy - the DAC-authority handshake, the
gate-edge resets, the snapshot's *contents*, and the per-item work all live in
the subclass. See ADR-0043 (skeleton) and ADR-0053 (this extraction).

Contract for the mixing view:
  - set ``self._pipeline`` (the shared ``MazeStatePipeline`` or ``None``) BEFORE
    calling ``_start_actuation`` / ``_stop_actuation``;
  - call ``_init_actuator(...)`` once (before the pipeline callbacks can fire);
  - assign an initial default ``self._act_snapshot`` so the thread never reads
    ``None`` if a frame arrives before the first Tk poll;
  - implement ``_process_act_item(item, snapshot)``.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Optional

from tmaze.core import runtime_errors

# Bounded hand-off queue: several seconds of frames at 30-60 fps. The per-item
# actuation work is tiny so it never backs up in practice; overflow drops the
# newest item (counted) rather than growing unbounded or blocking the tracking
# worker / serial reader. See ADR-0043.
ACT_QUEUE_MAX = 512


class VisionActuator:
    """Fast-view subscription + bounded queue + a dedicated actuation thread +
    an atomic Tk->thread snapshot hand-off (the ADR-0043 skeleton).

    Mix into a Tk view. Subclasses build their own snapshot dataclass, assign it
    to ``self._act_snapshot`` on the Tk poll, and implement ``_process_act_item``.
    """

    def _init_actuator(self, *, queue_max: int = ACT_QUEUE_MAX,
                       thread_name: str = "vision-actuation") -> None:
        """Initialise the queue / thread / snapshot machinery. Call once during
        ``__init__`` (before the pipeline can push frames). Does not touch the
        pipeline - the subclass owns ``self._pipeline``."""
        self._act_queue: "queue.Queue" = queue.Queue(maxsize=queue_max)
        self._act_stop = threading.Event()
        self._act_thread: Optional[threading.Thread] = None
        self._act_drops = 0                 # items dropped on a full queue (lag)
        self._act_snapshot = None           # immutable Tk->thread hand-off (subclass)
        self._act_thread_name = thread_name
        self._stop_at = None
        self._sealed = False
        self._closing = False  # Tk: no fresh Arm until after_stop succeeds
        self._admission = threading.Lock()
        self._closing_receipts = []
        self._armed_at = None

    @property
    def _withdrawn(self) -> bool:
        return self._stop_at is not None

    def withdraw_permission(self, cutoff: dict) -> None:
        """Stop takes priority over old snapshots, even inside a frame (ADR-0287)."""
        with self._admission:
            self._stop_at = cutoff
            self._closing = True

    def _allow_new_run(self) -> None:
        """Until DC06 a successful fresh Arm can start a new run."""
        with self._admission:
            self._armed_at = time.monotonic()
            self._sealed = False
            self._stop_at = None

    def _old_receipt(self, info) -> bool:
        """A line received before the new arm cannot belong to this run."""
        stamp = getattr(info, "recv_mono", None)
        return self._armed_at is not None and stamp is not None and stamp < self._armed_at

    def _may_send(self) -> bool:
        return not self._withdrawn and not self._sealed

    def hold_for_start(self) -> bool:
        """Hand the armed run to Session while it opens the files (ADR-0297).

        Unlike Stop this does not end the run. Wait for an in-flight frame
        before changing paths; no new frames can enter during a slow open.
        """
        with self._admission:
            if self._withdrawn or self._sealed:
                return False
            self._sealed = True
        return (self._act_thread is not None and self._act_thread.is_alive()
                and self._wait_for_worker())

    def recording_ready(self) -> None:
        """Release the held task only after Session has published its manifest."""
        with self._admission:
            self._sealed = False

    def finish_pending(self) -> bool:
        """After serial catch-up, hand the stopped task back to the UI thread.

        A marker behind accepted inputs also waits for work already taken off
        the queue. Never drop it like a frame, or mistake an empty queue for
        completed work. A stalled worker must not produce a success summary.
        """
        with self._admission:
            self._sealed = True
        if not self._wait_for_worker():
            return False
        # Tk now owns the stopped run. This finite batch came from the
        # reader at Stop; even a full frame queue must not drop its echoes.
        receipts, self._closing_receipts = self._closing_receipts, []
        for item in receipts:
            self._process_safely(item)
        return True

    def _wait_for_worker(self) -> bool:
        """A marker is not a frame: never let queue overflow discard it."""
        if self._act_thread is not None and self._act_thread.is_alive():
            finished = threading.Event()
            try:
                self._act_queue.put(finished, timeout=5.0)  # see ADR-0287
            except queue.Full:
                return False
            if not finished.wait(timeout=5.0):
                return False
        elif not self._act_queue.empty():
            return False
        return True

    def _start_actuation(self) -> None:
        """Subscribe to the pipeline's fast view and spawn the actuation thread.
        No-op without a pipeline (the subclass degrades to its own fallback)."""
        if getattr(self, "_pipeline", None) is None:
            return
        self._pipeline.subscribe_fast(self._on_fast_state)
        self._act_thread = threading.Thread(
            target=self._actuation_loop, name=self._act_thread_name, daemon=True)
        self._act_thread.start()

    def _on_fast_state(self, bundle) -> None:
        """Pipeline fast-view callback - runs INLINE on the tracking worker, so it
        must be cheap + non-blocking: just enqueue for the actuation thread
        (ADR-0042/0043). Never call a core or Tk from here."""
        self._enqueue_act(("frame", bundle))

    def _enqueue_act(self, item) -> None:
        """Put an item on the actuation queue, dropping (and counting) on overflow
        rather than blocking the caller (the tracking worker or the serial reader)."""
        with self._admission:
            if self._sealed:
                return
            if self._withdrawn:
                if item[0] not in ("frame", "cmd"):
                    self._closing_receipts.append(item)
                return
            # Check under the same lock as Arm: a delayed callback can span
            # Stop and the next animal's Arm before reaching here (ADR-0287).
            if item[0] == "frame" and self._armed_at is not None:
                stamp = getattr(item[1], "mono_ts", None)
                if stamp is not None and stamp < self._armed_at:
                    return
            try:
                self._act_queue.put_nowait(item)
            except queue.Full:
                self._act_drops += 1

    def _actuation_loop(self) -> None:
        """The single actuation thread: drain the queue in arrival order and hand
        each item to ``_process_act_item`` with the current snapshot (read once,
        atomically), so it is the sole caller of the single-threaded cores."""
        while not self._act_stop.is_set():
            try:
                item = self._act_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:                 # stop() sentinel
                continue
            if isinstance(item, threading.Event):
                item.set()
                continue
            self._process_safely(item)

    def _process_safely(self, item) -> None:
        try:
            self._process_act_item(item, self._act_snapshot)
        except Exception as exc:   # keep the thread alive, but say so (ADR-0255)
            runtime_errors.report("vision_actuation", exc,
                                  prefix=f"{self._act_thread_name}: ")

    def _process_act_item(self, item, snapshot) -> None:
        """Handle one queued item (the sole caller of the engine / task cores).
        Subclass responsibility - see the two callers for the frame / lick split."""
        raise NotImplementedError

    def _stop_actuation(self) -> None:
        """Stop the thread and unsubscribe from the fast view. Call BEFORE closing
        anything the thread writes to. Safe when the thread never started (no
        pipeline / unavailable tab)."""
        self._act_stop.set()
        if getattr(self, "_pipeline", None) is not None:
            try:
                self._pipeline.unsubscribe_fast(self._on_fast_state)
            except Exception:
                pass
        try:
            self._act_queue.put_nowait(None)   # wake the loop so it can exit
        except queue.Full:
            pass
        if self._act_thread is not None and self._act_thread.is_alive():
            self._act_thread.join(timeout=2.0)
