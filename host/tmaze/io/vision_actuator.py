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
from dataclasses import replace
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

    Subclasses publish an immutable snapshot with ``_set_snapshot`` on the
    Tk thread and implement ``_process_act_item`` on the worker.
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
        self._sealed = True
        self._closing = False
        self._admission = threading.Lock()
        self._closing_receipts = []
        self._started_at = None
        self._permit = None
        self._gate_times = ()  # alternating open/closed instants in this recording
        # Pause bookkeeping (docs/decisions/0303): the instant of the latest
        # Resume, so an observation captured before it (a frame stamped during
        # the Pause, or a lick received during it) can never act afterwards.
        self._was_paused = False
        self._resumed_at = None
        self._worker = threading.local()
        self._unwatch_gate = None

    @property
    def _withdrawn(self) -> bool:
        return self._stop_at is not None

    def withdraw_permission(self, cutoff: dict) -> None:
        """Stop takes priority over old snapshots, even inside a frame (ADR-0287)."""
        with self._admission:
            self._permit = None
            self._stop_at = cutoff
            self._closing = True

    def _set_snapshot(self, snapshot) -> None:
        """Record every gate change, even between frames or display polls (ADR-0299)."""
        with self._admission:
            self._act_snapshot = snapshot
            if not self._sealed and not self._withdrawn:
                self._update_gate(time.monotonic())

    def _update_gate(self, now):
        opened = self._act_snapshot.gate_open
        began = False
        if opened != bool(len(self._gate_times) % 2):
            if opened and self._pipeline is not None:
                # Position history for automatic decisions begins at this
                # same instant. No frame can enter until admission reopens.
                now = self._pipeline.begin_actuation()
                began = True
            self._gate_times += (now,)
        paused = bool(getattr(self._act_snapshot, "paused", False))
        if self._was_paused and not paused:
            if opened and not began and self._pipeline is not None:
                # Resume with the gate still open starts fresh position history
                # too: the dwell, the body estimate and any held DLC head point
                # captured before Resume (or of unknown origin) can never
                # stand in for a new sighting (docs/decisions/0303).
                now = self._pipeline.begin_actuation()
            self._resumed_at = now
        self._was_paused = paused
        if not opened or paused:
            self._permit = None
        elif self._permit is None:
            # A waiting sender must never borrow permission from a later opening.
            self._permit = object()

    def command_permission(self):
        """Only the owner of the work in progress may spend this permission."""
        current = self._permit
        if current is None or getattr(self._worker, "permit", current) is not current:
            return None
        # The socket can become writable between a tracking/zone change and
        # its notification. Check the live, thread-safe prerequisites too.
        if self._pipeline is not None and self._shared_gate_block() is not None:
            return None
        return current if current is self._permit else None

    def _refresh_gate(self) -> None:
        """Tk change notification, including off/on between two display polls."""
        if not self._sealed and not self._withdrawn:
            self._set_snapshot(replace(self._act_snapshot, gate_open=self._gate_open()))

    def _gate_opened_at(self):
        """The opening belonging to the snapshot in use, even during a new transition."""
        times = getattr(self._worker, "times", self._gate_times)
        return times[-1] if len(times) % 2 else None

    def _old_receipt(self, info) -> bool:
        """Ignore task inputs received during setup or in an earlier recording."""
        stamp = getattr(info, "recv_mono", None)
        return self._started_at is not None and stamp is not None and stamp < self._started_at

    def _before_resume(self, info) -> bool:
        """True for a serial line the host received before the latest Resume
        (e.g. a lick during the Pause, handed over late). It must not top up
        or earn anything after Resume (docs/decisions/0303)."""
        stamp = getattr(info, "recv_mono", None)
        return (self._resumed_at is not None and stamp is not None
                and stamp < self._resumed_at)

    def _may_send(self) -> bool:
        return self.command_permission() is not None

    def hold_for_start(self) -> bool:
        """Only a closed, idle worker may prepare a new recording."""
        with self._admission:
            if self._closing or not self._sealed:
                return False
            self._started_at = None
            self._gate_times = ()
            self._was_paused = False
            self._resumed_at = None
        return (self._act_thread is not None and self._act_thread.is_alive()
                and self._wait_for_worker())

    def recording_ready(self) -> None:
        """Session calls this once, after confirmation of all writers (ADR-0299)."""
        with self._admission:
            if self._closing or not self._sealed or not self._session_id:
                raise RuntimeError("No new recording ready for activation")
            self._started_at = time.monotonic()
            self._stop_at = None
            self._sealed = False
            self._update_gate(self._started_at)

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
        if hasattr(self._pipeline, "watch_gate"):
            self._unwatch_gate = self._pipeline.watch_gate(self._refresh_gate)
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
            # Read-only firmware discovery must work before Start and after Stop.
            query = item == ("cmd", "version")
            if self._sealed and not query:
                return
            if self._withdrawn and not query:
                if item[0] not in ("frame", "cmd"):
                    self._closing_receipts.append(item)
                return
            # Compare under the same lock as activation, not before admission.
            if item[0] == "frame" and self._started_at is not None:
                stamp = getattr(item[1], "mono_ts", None)
                since = self._gate_times[-1] if self._gate_times else self._started_at
                if self._resumed_at is not None:
                    # A frame captured before Resume, even if delivered after it,
                    # cannot supply the fresh hub observation a retry needs.
                    since = max(since, self._resumed_at)
                if stamp is not None and stamp < since:
                    return
            try:
                self._act_queue.put_nowait((item, self._permit))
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
                self._idle_safely()
                continue
            if item is None:                 # stop() sentinel
                continue
            if isinstance(item, threading.Event):
                item.set()
                continue
            item, permit = item
            # Take the gate and its identity together. Never hold the admission
            # lock across a task call, a disk write or a wait for the broker.
            with self._admission:
                if (item[0] in ("frame", "cmd") and item != ("cmd", "version")
                        and permit is not self._permit and self._permit is not None):
                    continue
                if item[0] == "frame" and self._started_at is not None:
                    # A frame admitted before a Resume can still be queued behind
                    # it: judge its capture time again now, so it cannot stand in
                    # for the fresh observation a retry needs.
                    stamp = getattr(item[1], "mono_ts", None)
                    since = self._gate_times[-1] if self._gate_times else self._started_at
                    if self._resumed_at is not None:
                        since = max(since, self._resumed_at)
                    if stamp is not None and stamp < since:
                        continue
                snapshot = self._act_snapshot
                self._worker.times = self._gate_times
                self._worker.permit = permit
            try:
                self._process_safely(item, snapshot)
            finally:
                del self._worker.permit, self._worker.times

    def _process_safely(self, item, snapshot=None) -> None:
        try:
            self._process_act_item(item, self._act_snapshot if snapshot is None else snapshot)
        except Exception as exc:   # keep the thread alive, but say so (ADR-0255)
            runtime_errors.report("vision_actuation", exc,
                                  prefix=f"{self._act_thread_name}: ")

    def _on_idle(self, snapshot) -> None:
        """No item arrived for a moment (actuation thread). A task whose
        time limit must fire with no new frame overrides this; the default
        does nothing (docs/decisions/0301)."""

    def _idle_safely(self) -> None:
        try:
            self._on_idle(self._act_snapshot)
        except Exception as exc:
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
        if self._unwatch_gate is not None:
            self._unwatch_gate()
            self._unwatch_gate = None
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
