"""
runtime_errors.py - remember which background parts of the rig failed (pure core).

The rig's background threads (the actuation thread that fires cues and rewards,
the tracker, the camera grab loop, the DeepLabCut head helper, ...) must keep
running when one frame or one write goes wrong, so they catch the error and
carry on. Carrying on is right; doing it without a word is not (review [A-09]):
a cue that stopped firing or a head file that stopped growing looked exactly
like a normal session. Each of those places now reports here instead.

What a report does (docs/decisions/0255):

  - counts the error per ``source`` (a short fixed name such as ``"tracker"``);
  - prints one line to the console, the first time and then at most once every
    :data:`LOG_EVERY_S` per source with how many were left out (a
    *rate-limited log*, see docs/glossary.md), so a fault that repeats on every
    frame cannot flood the window;
  - feeds the red error badge in Experiment Control and, while a session is
    recorded, one session note per source (the Session panel reads
    :func:`new_since`).

An *ongoing* report marks a lasting state (the DeepLabCut helper has stopped,
the camera is not grabbing) rather than a one-off error; the reporter calls
:func:`resolve` once it recovers. Session Start and the badge's Clear button
drop the one-off errors but keep the ongoing ones, so a part that is still
broken stays red and is noted in the new session.

Module-level state guarded by a lock (reporters run on worker threads, the
badge and the Session panel on the Tk thread), like ``config_problems``.
Stdlib only; headless tests: test_runtime_errors.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional

# At most one console line per source per this many seconds (plus the first
# one). Long enough that a per-frame fault (25-60 a second) cannot flood the
# console window, short enough that a fault that persists keeps showing up while
# someone watches. See docs/decisions/0255.
LOG_EVERY_S = 30.0

KIND_ERROR = "error"   # something raised; the part carried on
KIND_WRITE = "write"   # a file write failed; data after this may not be on disk

# Plain-language meaning of each source, shown in the badge's details window so
# an operator knows what stopped working. A source missing here still shows.
SOURCE_HELP: Dict[str, str] = {
    "vision_actuation": "the thread that fires cues/rewards from the rat's position",
    "track_subscriber": "a consumer of the live tracking result",
    "fast_view_subscriber": "a consumer of the fast maze-state view (cue/reward gate)",
    "tracker": "the rat tracker (position for this frame lost)",
    "task_position": "picking the task position (head or body centre)",
    "dlc_submit": "handing frames to the DeepLabCut head helper",
    "dlc_helper": "the DeepLabCut head helper stopped (no head tracking)",
    "dlc_head_file": "writing the DeepLabCut head file (_dlc_head.csv)",
    "camera_grab": "reading frames from the camera",
    "camera_open": "the camera is not open / not grabbing",
    "video_sidecar": "saving the video's per-frame CSV to disk",
    "video_file": "finishing the video file (its last frames may be missing)",
    "tracking_file": "saving the session's tracking file to disk (tracking "
                     "after the error is missing from the bundle)",
    "phase3_trial_file": "saving the Phase 3 trial file to disk",
    "phase3_excursion_file": "saving the Phase 3 excursion file to disk",
    "rules_log_file": "saving the Rules tab's rule-event file to disk",
    "phase3_reward_send": "a Phase 3 reward command did not reach the Due",
    "phase3_cue_send": "a Phase 3 cue command did not reach the Due",
    "rules_reward_send": "a Rules reward command did not reach the Due",
    "firmware_txdrop": "the Due dropped serial lines (some beam/lick/event lines lost)",
    "session_summary": "building the end-of-session summary",
    "manual_pulse": "recording a Solenoid-test press in the session (water "
                    "count or manual_pulses file)",
    "phase3_task": "the Phase 3 tab answering the Session panel at Start/Stop "
                   "(that part of the bundle may be missing)",
    "rules_task": "the Rules tab answering the Session panel at Start/Stop "
                  "(that part of the bundle may be missing)",
}


@dataclass
class RigError:
    """One source's errors so far."""
    source: str
    kind: str
    count: int
    first_text: str
    last_text: str
    last_wall: float       # time.time() of the latest report
    seq: int               # order in which sources first failed (see new_since)
    ongoing: bool = False

    def describe(self) -> str:
        when = time.strftime("%H:%M:%S", time.localtime(self.last_wall))
        state = "  [still failing]" if self.ongoing else ""
        help_text = SOURCE_HELP.get(self.source)
        head = f"{self.source}" + (f" - {help_text}" if help_text else "")
        lines = [f"{head}{state}",
                 f"    {self.count}x, last at {when}: {self.last_text}"]
        if self.first_text != self.last_text:
            lines.append(f"    first: {self.first_text}")
        return "\n".join(lines)


_LOCK = threading.Lock()
_ERRORS: Dict[str, RigError] = {}
_SEQ = 0
_LAST_LOG: Dict[str, float] = {}     # monotonic time of the last console line
_SKIPPED: Dict[str, int] = {}        # reports since then that printed nothing


def _text(error, prefix: str) -> str:
    try:
        if isinstance(error, BaseException):
            body = f"{type(error).__name__}: {error}"
        else:
            body = str(error)
    except Exception:
        # An exception whose str() itself raises must not escape report().
        body = f"{type(error).__name__}: <message unreadable>"
    return f"{prefix}{body}"


def report(source: str, error, *, prefix: str = "", kind: str = KIND_ERROR,
           ongoing: bool = False, stream=None,
           now: Optional[float] = None) -> None:
    """Count one error for ``source`` and print a rate-limited console line.

    ``error`` is the exception or a short text; ``prefix`` goes in front of it.
    Pass the exception itself rather than formatting it in the caller: the text
    is built here, inside the guard, so this never raises and is safe in an
    ``except`` block on any thread. ``now`` (monotonic seconds) and ``stream``
    (default ``sys.stderr``) are for tests."""
    global _SEQ
    text = _text(error, prefix)
    mono = time.monotonic() if now is None else now
    line = None
    with _LOCK:
        entry = _ERRORS.get(source)
        if entry is None:
            _SEQ += 1
            entry = RigError(source=source, kind=kind, count=0, first_text=text,
                             last_text=text, last_wall=time.time(), seq=_SEQ)
            _ERRORS[source] = entry
        entry.count += 1
        entry.last_text = text
        entry.last_wall = time.time()
        entry.ongoing = entry.ongoing or ongoing
        last = _LAST_LOG.get(source)
        if last is None or mono - last >= LOG_EVERY_S:
            skipped = _SKIPPED.pop(source, 0)
            _LAST_LOG[source] = mono
            more = f" ({skipped} more since the last line)" if skipped else ""
            line = f"[rig error] {source}: {text}{more}"
        else:
            _SKIPPED[source] = _SKIPPED.get(source, 0) + 1
    if line is not None:
        try:
            print(line, file=stream if stream is not None else sys.stderr,
                  flush=True)
        except Exception:
            pass   # no console (pythonw) must not turn a report into a crash


def resolve(source: str) -> None:
    """Forget ``source`` (an ongoing fault has recovered). No-op if absent."""
    with _LOCK:
        _ERRORS.pop(source, None)
        _LAST_LOG.pop(source, None)
        _SKIPPED.pop(source, None)


def clear(*, keep_ongoing: bool = False) -> None:
    """Forget the reported errors. With ``keep_ongoing`` (session Start and the
    badge's Clear button), the ongoing ones stay - they report once and never
    again, so dropping them would hide a part that is still broken. Their count
    restarts at 1 and they get a fresh ``seq``, so :func:`new_since` a mark
    taken just before lists them again. Only :func:`resolve` removes them."""
    global _SEQ
    with _LOCK:
        kept: Dict[str, RigError] = {}
        if keep_ongoing:
            for src, e in sorted(_ERRORS.items(), key=lambda kv: kv[1].seq):
                if e.ongoing:
                    _SEQ += 1
                    e.count = 1
                    e.seq = _SEQ
                    kept[src] = e
        _ERRORS.clear()
        _ERRORS.update(kept)
        for d in (_LAST_LOG, _SKIPPED):
            for src in list(d):
                if src not in kept:
                    del d[src]


def entries() -> List[RigError]:
    """Copies of every outstanding entry, in the order the sources first failed."""
    with _LOCK:
        return [replace(e) for e in sorted(_ERRORS.values(), key=lambda e: e.seq)]


def get(source: str) -> Optional[RigError]:
    with _LOCK:
        e = _ERRORS.get(source)
        return replace(e) if e is not None else None


def total() -> int:
    """All errors counted across sources (0 = nothing to show)."""
    with _LOCK:
        return sum(e.count for e in _ERRORS.values())


def mark() -> int:
    """A position in the order sources first failed; see :func:`new_since`."""
    with _LOCK:
        return _SEQ


def new_since(position: int) -> List[RigError]:
    """Copies of the entries whose source first failed after ``position``."""
    with _LOCK:
        return [replace(e) for e in sorted(_ERRORS.values(), key=lambda e: e.seq)
                if e.seq > position]


def badge_text(items: Optional[List[RigError]] = None) -> str:
    """The red badge's text, or "" when there is nothing to show."""
    items = entries() if items is None else items
    if not items:
        return ""
    n = sum(e.count for e in items)
    kinds = len(items)
    what = "problem" if kinds == 1 else "problems"
    return f"! {kinds} rig {what} ({n}x) - click for details"


def details_text(items: Optional[List[RigError]] = None) -> str:
    """The badge's details window text, or "" when there is nothing to show."""
    items = entries() if items is None else items
    if not items:
        return ""
    lines = ["These parts of the rig reported errors (the rig kept running):", ""]
    for e in items:
        lines += [e.describe(), ""]
    lines += ["What to do: see 'Red error badge' in docs/operator-runbook.md. "
              "Problems during a recorded session are also in that session's "
              "notes. See docs/decisions/0255."]
    return "\n".join(lines)


def disk_write_warning(names: Iterable[str]) -> str:
    """The loud status-line prefix naming data files that could not be
    written to disk, or "" when there are none: one wording for Phase 3
    (docs/decisions/0121), the Session panel (0174) and the Rules tab
    (0269)."""
    files = ", ".join(sorted(set(names)))
    if not files:
        return ""
    return f"!! DISK WRITE FAILED: {files} - data not saved !!  "


class TxDropWatch:
    """Follows the Due's cumulative dropped-line count (``<ms>,TXDROP,<n>``,
    sent after each ``STATUS`` reply) and says when it rises.

    Feed every count, also between sessions, and :meth:`reset` at session
    Start: the last count seen before Start is the baseline, so lines dropped
    between Start and the first count after it are caught. Only when no count
    was ever seen does the first one become the baseline. A count below the
    last one means the Due restarted and its count began again at 0, so the
    whole new count is lines dropped since the restart."""

    def __init__(self) -> None:
        self._last: Optional[int] = None
        self._dropped = 0

    def reset(self) -> None:
        """Start counting from here; keeps the last count as the baseline."""
        self._dropped = 0

    def feed(self, count: int) -> Optional[int]:
        """Lines newly dropped since the previous count, or None if none."""
        if self._last is None:
            self._last = count
            return None
        rise = count if count < self._last else count - self._last
        self._last = count
        if rise <= 0:
            return None
        self._dropped += rise
        return rise

    @property
    def dropped_since_reset(self) -> int:
        """Lines dropped since :meth:`reset` (summed across any restarts)."""
        return self._dropped
