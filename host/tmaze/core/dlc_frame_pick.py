"""
dlc_frame_pick - which video frames to label next for the DeepLabCut model
(docs/decisions/0231; the spatial pick across sessions: 0312).

From a session's live head file (``<session>_dlc_head.csv``, ADR-0224) joined
to its video sidecar: frames where the model clearly sees the rat's body but
is unsure of the head centre, in the regions asked for, lowest head
likelihood first, at least ``min_gap`` frames apart so the picks are not
near-copies of each other. Frames where no body part is found are left out:
they are mostly not the rat (an operator's hand, the rat being lifted out).

Also ``unwrap_block_ids``: the camera's ``cam_block_id`` counts to 65535 and
starts again at 1 (docs/decisions/0241), and it does not restart with the
recording, so a session can cross a restart at any point and one longer than
65,535 frames (~44 min at 25 fps) holds the same id twice. Joining the two files on the raw id pairs
frames ~44 min apart; join on the unwrapped id instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

BLOCK_ID_PERIOD = 65536
# A drop this large between consecutive rows is a restart, not dropped frames.
_RESTART_DROP = BLOCK_ID_PERIOD // 2

# Region name -> the zones (tmaze.core.maze_state) it covers.
REGIONS: Dict[str, Sequence[str]] = {
    "well_side": ("HUB",),
    "stem": ("CENTRAL_STEM",),
    "junction_side": ("JUNCTION", "LEFT_CHOICE", "RIGHT_CHOICE"),
    "returns": ("LEFT_RETURN", "RIGHT_RETURN"),
}


def unwrap_block_ids(ids: Iterable[int]) -> List[int]:
    """Each id plus 65536 per restart seen so far, so every frame is unique.
    The ids must be in recording order."""
    out: List[int] = []
    offset, prev = 0, None
    for i in ids:
        i = int(i)
        if prev is not None and i < prev - _RESTART_DROP:
            offset += BLOCK_ID_PERIOD
        out.append(i + offset)
        prev = i
    return out


BODY_PARTS = ("neck", "mid_spine_neck", "mid_spine_tail", "tail_base")


def head_unsure_body_seen(head: Optional[float], body: Iterable[Optional[float]],
                          cutoff: float = 0.6) -> bool:
    """True when the head centre is below ``cutoff`` and at least one body part
    is at or above it."""
    return head is not None and head < cutoff and \
        any(b is not None and b >= cutoff for b in body)


def region_of(zone: Optional[str]) -> Optional[str]:
    for name, zones in REGIONS.items():
        if zone in zones:
            return name
    return None


@dataclass(frozen=True)
class Candidate:
    frame_idx: int          # the video frame (the sidecar's frame_idx)
    region: str
    likelihood: float       # head_center likelihood


def pick(cands: Sequence[Candidate], per_region: int, min_gap: int) -> List[Candidate]:
    """Up to ``per_region`` candidates per region, lowest likelihood first
    (earliest frame on a tie), none closer than ``min_gap`` frames to another
    pick from any region. Returned in frame order."""
    chosen: List[Candidate] = []
    count: Dict[str, int] = {}
    for c in sorted(cands, key=lambda c: (c.likelihood, c.frame_idx)):
        if count.get(c.region, 0) >= per_region:
            continue
        if any(abs(c.frame_idx - p.frame_idx) < min_gap for p in chosen):
            continue
        chosen.append(c)
        count[c.region] = count.get(c.region, 0) + 1
    return sorted(chosen, key=lambda c: c.frame_idx)


def image_name(frame_idx: int, n_frames: int) -> str:
    """DeepLabCut's labelled-frame name: ``img`` + the frame index padded to the
    number of digits of the video's frame count."""
    return f"img{frame_idx:0{len(str(max(n_frames, 1)))}d}.png"


# --------------------------------------------------- spatial pick (ADR-0312)
# Across many sessions: map how often each body part is found in each square
# of the camera image, then spend a frame budget where the head is missed
# most often, plus a few frames from well-tracked squares (so the retrained
# model does not get worse there) and a few from outside every zone (the rat
# at the image edge with its head out of view: labelled with the visible parts).

ALL_PARTS = ("nose", "right_ear", "left_ear", "head_center", "neck", "mid_spine_neck",
             "mid_spine_tail", "tail_base", "tail_mid", "tail_end")

Cell = Tuple[int, int]      # (column, row) of the grid square


def cell_of(x: float, y: float, cell_px: float) -> Cell:
    return int(x // cell_px), int(y // cell_px)


@dataclass
class CellTally:
    """Frames with the blob centre in one square, and how many of them found
    each part (likelihood >= cutoff). ``zones`` counts the zone of each frame."""
    frames: int = 0
    found: Dict[str, int] = field(default_factory=dict)
    head_missed: int = 0        # head below cutoff while a body part is found
    zones: Dict[str, int] = field(default_factory=dict)

    def add(self, likelihoods: Dict[str, Optional[float]], zone: Optional[str],
            cutoff: float = 0.6) -> None:
        self.frames += 1
        for p, lk in likelihoods.items():
            if lk is not None and lk >= cutoff:
                self.found[p] = self.found.get(p, 0) + 1
        if head_unsure_body_seen(likelihoods.get("head_center"),
                                 (likelihoods.get(b) for b in BODY_PARTS), cutoff):
            self.head_missed += 1
        z = zone or ""
        self.zones[z] = self.zones.get(z, 0) + 1

    def share(self, part: str) -> float:
        return self.found.get(part, 0) / self.frames if self.frames else 0.0

    def zone(self) -> str:
        """The zone most of the square's frames fell in ("" = outside every zone)."""
        return max(self.zones, key=lambda z: self.zones[z]) if self.zones else ""


def allocate(weights: Dict[Cell, float], budget: int, cap: int) -> Dict[Cell, int]:
    """Share ``budget`` frames among the squares in proportion to ``weights``,
    at most ``cap`` per square; what a capped square can't take goes to the
    others. Largest remainder rounding, ties to the heavier then the lower
    square. Fewer than ``budget`` only when every square is full."""
    out: Dict[Cell, int] = {}
    left = dict((c, w) for c, w in weights.items() if w > 0)
    remaining = budget
    while remaining > 0 and left:
        total = sum(left.values())
        raw = {c: remaining * w / total for c, w in left.items()}
        give = {c: min(int(r), cap - out.get(c, 0)) for c, r in raw.items()}
        rest = remaining - sum(give.values())
        order = sorted(left, key=lambda c: (-(raw[c] - int(raw[c])), -left[c], c))
        for c in order:
            if rest <= 0:
                break
            if out.get(c, 0) + give[c] < cap:
                give[c] += 1
                rest -= 1
        for c, n in give.items():
            out[c] = out.get(c, 0) + n
        remaining -= sum(give.values())
        left = {c: w for c, w in left.items() if out.get(c, 0) < cap}
        if not any(give.values()):
            break
    return {c: n for c, n in out.items() if n > 0}


def animal_budgets(miss_rates: Dict[str, float], total: int, minimum: int) -> Dict[str, int]:
    """Split ``total`` frames among animals in proportion to how often each one's
    head is missed in the maze zones, each getting at least ``minimum``."""
    names = sorted(miss_rates)
    if not names:
        return {}
    base = {a: min(minimum, total // len(names)) for a in names}
    extra = total - sum(base.values())
    weights = {(i, 0): max(miss_rates[a], 1e-9) for i, a in enumerate(names)}
    add = allocate(weights, extra, cap=extra)
    return {a: base[a] + add.get((i, 0), 0) for i, a in enumerate(names)}


@dataclass(frozen=True)
class FrameRef:
    session: str
    frame_idx: int
    likelihood: float           # head_center likelihood


def spread(cands: Sequence[FrameRef], n: int, min_gap: int,
           taken: List[FrameRef]) -> List[FrameRef]:
    """Up to ``n`` of ``cands``, one session at a time in turn (sessions with the
    most candidates first) so the picks span days, lowest likelihood first
    within a session, none within ``min_gap`` frames of a frame already in
    ``taken`` from the same session. The chosen frames are appended to ``taken``."""
    by: Dict[str, List[FrameRef]] = {}
    for c in sorted(cands, key=lambda c: (c.likelihood, c.frame_idx)):
        by.setdefault(c.session, []).append(c)
    order = sorted(by, key=lambda s: (-len(by[s]), s))
    got: List[FrameRef] = []
    while len(got) < n and any(by[s] for s in order):
        for s in order:
            if len(got) >= n:
                break
            while by[s]:
                c = by[s].pop(0)
                if all(t.session != s or abs(t.frame_idx - c.frame_idx) >= min_gap for t in taken):
                    got.append(c)
                    taken.append(c)
                    break
    return got
