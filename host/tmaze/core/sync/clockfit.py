"""
clockfit.py - the straight line between two hardware clocks.

Given matched pairs (x = firmware ms of a serial edge, y = camera ticks of the
video frame that first shows the LED change), fit

    y = offset[segment] + rate * x

and report how well it holds. Choices, each measured on real footage (design
doc section 3.7):

- **Robust line (Theil-Sen).** The median of the slopes between pairs of
  points, then the median intercept. A dozen mis-paired points among thousands
  do not move it, unlike least squares. With thousands of points the number of
  point-pairs is millions, so the slopes are taken over a seeded random sample
  of at most ``max_pairs`` pairs: deterministic, fast in pure Python, and
  statistically indistinguishable from the full set.
- **Shared rate, one offset per segment.** The firmware clock restarts on a MODE
  switch (ADR-0064) but does not change speed, so slopes are taken only between
  points of the same segment and each segment gets its own offset.
- **One offset per edge polarity.** An LED that turns ON part-way through an
  exposure still clears the threshold in that frame; one that turns OFF still
  leaves enough light to stay above it, so OFF edges land one frame later
  (+32 ms vs +62-69 ms measured). The fit reports the median residual per edge
  polarity so a consumer can correct for it, and uses ON edges for the
  intercept when both are present.
- **Residuals in milliseconds of firmware time**, i.e. (y - prediction) / rate,
  so the numbers are comparable across cameras with different tick rates.
- **Host-clock step check.** The pairs also carry the *host* lag (frame stamp
  minus serial-line stamp). It should sit at a roughly constant ~60 ms; a jump
  between consecutive blocks of pairs means the PC's wall clock stepped (e.g. a
  Windows time resync) and the host-based join is untrustworthy from then on.
  Reported, never silently absorbed.
- **Typical rate for a short session.** The drift rate is a property of the
  camera + Arduino pair (sessions agree to ~0.4 ppm). A session whose own rate
  is uncertain by more than ``RATE_SE_MAX_PPM`` (short, or few matched edges)
  uses the typical rate instead; its offsets are still its own. Which rate was
  used, and the session's own estimate, are always recorded (ADR-0209).
- **Applying a saved fit.** ``apply_clock_fit`` / ``invert_clock_fit`` work on
  the parsed ``clock_fit_<id>.json`` (what an analysis script holds) and pick
  the segment whose firmware-ms range and host-minus-firmware offset both fit
  the event, from the file's ``segment_bounds`` (ADR-0251). examples/load_bundle_minimal.{py,m} carry twins of them.

Stdlib-only; tests in tests/test_sync_core.py.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from tmaze.core.sync.matching import mad, median
from tmaze.core.sync.spans import SegmentBound

ON, OFF = "on", "off"

VERDICT_OK = "ok"
VERDICT_TOO_FEW = "too_few_events"
VERDICT_HOST_STEP = "host_clock_step"

RATE_FITTED, RATE_TYPICAL = "fitted", "typical"
# A session whose own rate is less certain than this (1 SE, ppm) uses the typical
# rate. Below it, the own rate moves a 30 min session's ends by < 2 ms, so the
# session keeps it as an independent check of the typical value (ADR-0209).
RATE_SE_MAX_PPM = 2.0
# A well-determined rate this many combined SEs from the typical one is flagged:
# the camera or the Arduino may have changed, making the typical rate stale.
RATE_FAR_SIGMAS = 4.0
# 1.4826 * MAD estimates a standard deviation for normally distributed data.
MAD_TO_SD = 1.4826


NOMINAL_RATE = 1e6       # 1 GHz camera ticks per 1 kHz firmware ms: zero drift


def drift_ppm(rate: float) -> float:
    """How fast the camera clock runs against the Arduino's, in parts per million."""
    return (rate / NOMINAL_RATE - 1.0) * 1e6


@dataclass(frozen=True)
class RatePrior:
    """The typical drift rate of this rig's camera + Arduino (y units per x unit),
    its between-session spread and where it came from."""
    rate: float
    sd_ppm: float
    source: str = ""


@dataclass(frozen=True)
class Pair:
    """One matched edge: the same electrical event seen by two clocks."""
    x: float               # firmware ms (serial side)
    y: float               # camera ticks (video side)
    channel: str
    edge: str              # ON: the LED lit up at this edge; OFF: it went dark
    host_lag_s: float      # frame host stamp minus serial host stamp
    host_t: float          # serial host stamp, for ordering the step check
    segment: int = 0


@dataclass(frozen=True)
class ResidualStats:
    n: int
    median_ms: float
    mad_ms: float
    p5_ms: float
    p95_ms: float


@dataclass(frozen=True)
class HostStep:
    """A jump in the host lag between two consecutive blocks of pairs."""
    host_t: float
    delta_s: float


@dataclass(frozen=True)
class ClockFit:
    rate: float                                  # y units per x unit
    offsets: Dict[int, float]                    # per segment
    n_pairs: int
    residuals: ResidualStats
    per_channel: Dict[str, ResidualStats] = field(default_factory=dict)
    per_edge_offset_ms: Dict[str, float] = field(default_factory=dict)   # median residual, ON / OFF
    host_lag_median_s: float = float("nan")
    host_lag_mad_s: float = float("nan")
    host_steps: List[HostStep] = field(default_factory=list)
    verdict: str = VERDICT_OK
    rate_source: str = RATE_FITTED               # fitted | typical
    own_rate: float = float("nan")               # the session's own estimate
    own_rate_se_ppm: float = float("nan")
    typical_rate: Optional[float] = None         # the prior, when one was given
    rate_far_from_typical: bool = False

    def predict(self, x: float, segment: int = 0) -> float:
        return self.offsets[segment] + self.rate * x

    def to_dict(self) -> dict:
        return {
            "rate": self.rate,
            "offsets": {str(k): v for k, v in self.offsets.items()},
            "n_pairs": self.n_pairs,
            "residual_ms": vars(self.residuals),
            "per_channel_ms": {k: vars(v) for k, v in self.per_channel.items()},
            "per_edge_offset_ms": dict(self.per_edge_offset_ms),
            "host_lag_median_s": self.host_lag_median_s,
            "host_lag_mad_s": self.host_lag_mad_s,
            "host_steps": [vars(s) for s in self.host_steps],
            "verdict": self.verdict,
            "rate_source": self.rate_source,
            "own_rate": _finite(self.own_rate),
            "own_rate_se_ppm": _finite(self.own_rate_se_ppm),
            "typical_rate": self.typical_rate,
            "rate_far_from_typical": self.rate_far_from_typical,
        }


# ---------------------------------------------------------------- Theil-Sen

def _sample_pairs(n: int, max_pairs: int, seed: int) -> List[Tuple[int, int]]:
    total = n * (n - 1) // 2
    if total <= max_pairs:
        return [(i, j) for i in range(n) for j in range(i + 1, n)]
    rng = random.Random(seed)
    out: List[Tuple[int, int]] = []
    while len(out) < max_pairs:
        i, j = rng.randrange(n), rng.randrange(n)
        if i != j:
            out.append((i, j))
    return out


def theil_sen(xs: Sequence[float], ys: Sequence[float], max_pairs: int = 20000, seed: int = 0
              ) -> Tuple[float, float]:
    """Robust line y = a + b x -> (a, b). Pairs with equal x are skipped."""
    if len(xs) < 2:
        raise ValueError("theil_sen needs at least two points")
    slopes = [(ys[j] - ys[i]) / (xs[j] - xs[i])
              for i, j in _sample_pairs(len(xs), max_pairs, seed) if xs[j] != xs[i]]
    if not slopes:
        raise ValueError("theil_sen: all x values identical")
    b = median(slopes)
    a = median([y - b * x for x, y in zip(xs, ys)])
    return a, b


def _percentile(sorted_xs: Sequence[float], p: float) -> float:
    if not sorted_xs:
        return float("nan")
    k = (len(sorted_xs) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (k - lo)


def residual_stats(resid_ms: Sequence[float]) -> ResidualStats:
    s = sorted(resid_ms)
    return ResidualStats(len(s), median(s), mad(s), _percentile(s, 5), _percentile(s, 95))


# --------------------------------------------------------------- the fit

def host_lag_steps(pairs: Sequence[Pair], block: int = 50, threshold_s: float = 0.1
                   ) -> List[HostStep]:
    """Jumps of the host lag between consecutive blocks of ``block`` pairs.

    Pairs are taken in host-time order, cut into blocks, and the median host
    lag of each block compared with the previous one; a difference beyond
    ``threshold_s`` is a step. Blocks, not single pairs, so one mis-pair cannot
    raise a false alarm.
    """
    ordered = sorted(pairs, key=lambda p: p.host_t)
    if len(ordered) < 2 * block:
        return []
    medians: List[Tuple[float, float]] = []
    for start in range(0, len(ordered) - block + 1, block):
        chunk = ordered[start:start + block]
        medians.append((chunk[0].host_t, median([p.host_lag_s for p in chunk])))
    steps: List[HostStep] = []
    for (_, m0), (t1, m1) in zip(medians, medians[1:]):
        if abs(m1 - m0) > threshold_s:
            steps.append(HostStep(t1, m1 - m0))
    return steps


def _finite(v: float) -> Optional[float]:
    """JSON has no inf/nan: an unknown number is written as null."""
    return v if math.isfinite(v) else None


def _offsets(by_seg: Dict[int, List[Pair]], rate: float, min_pairs: int) -> Dict[int, float]:
    out: Dict[int, float] = {}
    for seg, seg_pairs in by_seg.items():
        on = [p for p in seg_pairs if p.edge == ON]
        basis = on if len(on) >= max(2, min_pairs // 2) else seg_pairs
        out[seg] = median([p.y - rate * p.x for p in basis])
    return out


def rate_se_ppm(by_seg: Dict[int, List[Pair]], resid_ms: Sequence[float]) -> float:
    """How uncertain a fitted rate is, in ppm (one standard error).

    The straight-line slope error ``sd(residual) / (sd(x) * sqrt(n))``, with the
    residual SD taken robustly from the MAD and the x spread pooled within
    segments (each segment has its own offset, so only within-segment spread
    tells about the rate). It errs high rather than low (up to ~2x for flat
    frame-quantisation noise, which Theil-Sen handles better than this formula
    assumes); on the archive it matched the scatter of long sessions' rates.
    Used only to decide whether the session pins its rate at all. ``inf`` when
    there is no spread."""
    n = sum(len(v) for v in by_seg.values())
    ss = 0.0
    for seg_pairs in by_seg.values():
        m = sum(p.x for p in seg_pairs) / len(seg_pairs)
        ss += sum((p.x - m) ** 2 for p in seg_pairs)
    sd_x = (ss / n) ** 0.5 if n else 0.0
    if sd_x <= 0 or n < 2:
        return float("inf")
    return MAD_TO_SD * mad(resid_ms) / (sd_x * n ** 0.5) * 1e6


def fit_clock(pairs: Sequence[Pair], min_pairs: int = 30, max_pairs: int = 20000, seed: int = 0,
              step_block: int = 50, step_threshold_s: float = 0.1,
              prior: Optional[RatePrior] = None,
              max_se_ppm: float = RATE_SE_MAX_PPM) -> Optional[ClockFit]:
    """Fit y = offset[segment] + rate * x over the pairs. None if too few.

    Slopes are computed within segments only (shared rate); each segment's
    offset is the median of ``y - rate * x`` over its ON edges when it has at
    least ``min_pairs // 2`` of them, else over all its pairs.

    With a ``prior`` (the rig's typical rate), a session whose own rate is
    uncertain by more than ``max_se_ppm`` uses the prior's rate, with offsets
    and residuals recomputed under it; a well-determined own rate far from the
    prior is flagged (``rate_far_from_typical``) but kept.
    """
    if len(pairs) < min_pairs:
        return None
    by_seg: Dict[int, List[Pair]] = {}
    for p in pairs:
        by_seg.setdefault(p.segment, []).append(p)
    # Shared rate: sample slopes per segment, in proportion to its size.
    slopes: List[float] = []
    for seg_pairs in by_seg.values():
        if len(seg_pairs) < 2:
            continue
        share = max(2, int(max_pairs * len(seg_pairs) / len(pairs)))
        xs = [p.x for p in seg_pairs]
        ys = [p.y for p in seg_pairs]
        slopes.extend((ys[j] - ys[i]) / (xs[j] - xs[i])
                      for i, j in _sample_pairs(len(xs), share, seed) if xs[j] != xs[i])
    if not slopes:
        return None
    own_rate = rate = median(slopes)
    offsets = _offsets(by_seg, rate, min_pairs)
    resid = [(p.y - (offsets[p.segment] + rate * p.x)) / rate for p in pairs]
    own_se = rate_se_ppm(by_seg, resid)
    source, far = RATE_FITTED, False
    if prior is not None:
        if own_se > max_se_ppm:
            rate, source = prior.rate, RATE_TYPICAL
            offsets = _offsets(by_seg, rate, min_pairs)
            resid = [(p.y - (offsets[p.segment] + rate * p.x)) / rate for p in pairs]
        else:
            gap_ppm = abs(own_rate - prior.rate) / prior.rate * 1e6
            far = gap_ppm > RATE_FAR_SIGMAS * (own_se ** 2 + prior.sd_ppm ** 2) ** 0.5
    per_channel: Dict[str, List[float]] = {}
    per_edge: Dict[str, List[float]] = {}
    for p, r in zip(pairs, resid):
        per_channel.setdefault(p.channel, []).append(r)
        per_edge.setdefault(p.edge, []).append(r)
    host_lags = [p.host_lag_s for p in pairs]
    steps = host_lag_steps(pairs, step_block, step_threshold_s)
    return ClockFit(
        rate=rate, offsets=offsets, n_pairs=len(pairs),
        residuals=residual_stats(resid),
        per_channel={k: residual_stats(v) for k, v in sorted(per_channel.items())},
        per_edge_offset_ms={k: median(v) for k, v in sorted(per_edge.items())},
        host_lag_median_s=median(host_lags), host_lag_mad_s=mad(host_lags),
        host_steps=steps,
        verdict=VERDICT_HOST_STEP if steps else VERDICT_OK,
        rate_source=source, own_rate=own_rate, own_rate_se_ppm=own_se,
        typical_rate=prior.rate if prior is not None else None,
        rate_far_from_typical=far,
    )


# ------------------------------------------------------ applying a saved fit

def segment_bounds_record(bounds: Sequence[SegmentBound], fit: Optional[ClockFit]) -> List[dict]:
    """``segment_bounds`` as written to ``clock_fit_<id>.json``: each serial
    segment, whether the fit has an offset for it, and if so the camera-tick
    range its first..last line maps to (ADR-0251)."""
    out = []
    for b in bounds:
        d = dict(vars(b))
        fitted = fit is not None and b.segment in fit.offsets
        d["fitted"] = fitted
        d["cam_ticks_first"] = fit.predict(b.first_fw_ms, b.segment) if fitted else None
        d["cam_ticks_last"] = fit.predict(b.last_fw_ms, b.segment) if fitted else None
        out.append(d)
    return out


# An event belongs to a segment only if its firmware ms lies within the
# segment's first..last line (give or take SEGMENT_FW_MARGIN_MS) AND its host
# time agrees with the segment's host-minus-firmware clock offset to within
# SEGMENT_HOST_TOL_S. The tolerance covers the ~60 ms serial lag, a trial
# decision stamped before its echo arrives, host/Arduino drift over a long
# segment (~0.5 s in 3 h) and small Windows clock steps; a reboot or MODE
# switch moves the offset by the previous segment's whole length (ADR-0251).
SEGMENT_FW_MARGIN_MS = 1000.0
SEGMENT_HOST_TOL_S = 5.0


def _host_minus_fw_s(b: dict) -> float:
    """The segment's host-minus-firmware clock offset (s). A line's host stamp
    is its ARRIVAL, never earlier than the event, so the smaller of the first-
    and last-line estimates is the less delayed one."""
    return min(float(b["first_host_unix_s"]) - float(b["first_fw_ms"]) / 1000.0,
               float(b["last_host_unix_s"]) - float(b["last_fw_ms"]) / 1000.0)


def _mismatch_s(b: dict, fw_ms: float, host_unix_s: float) -> Optional[float]:
    """How far (s) an event's host time is from where this segment's clocks put
    it, or None if the event cannot belong to the segment."""
    if not (float(b["first_fw_ms"]) - SEGMENT_FW_MARGIN_MS <= fw_ms
            <= float(b["last_fw_ms"]) + SEGMENT_FW_MARGIN_MS):
        return None
    miss = abs(host_unix_s - fw_ms / 1000.0 - _host_minus_fw_s(b))
    return miss if miss <= SEGMENT_HOST_TOL_S else None


def _best(cands: List[Tuple[float, int]]) -> Optional[int]:
    return min(cands)[1] if cands else None


def segment_of_event(doc: dict, fw_ms: float, host_unix_s: float) -> Optional[int]:
    """The firmware-clock segment an event stamped ``fw_ms`` on the Arduino and
    ``host_unix_s`` on the PC belongs to, from the parsed ``clock_fit_<id>.json``.
    None when no segment fits both stamps (never a guess). A fit written before
    ``segment_bounds`` existed (tool_version < 5) is accepted when it has a
    single offset; with several it cannot say, so it raises."""
    bounds = doc.get("segment_bounds")
    if not bounds:
        return _only_segment(doc)
    return _best([(m, int(b["segment"])) for b in bounds
                  for m in [_mismatch_s(b, fw_ms, host_unix_s)] if m is not None])


def _only_segment(doc: dict) -> int:
    bounds = doc.get("segment_bounds") or []
    offsets = (doc.get("fit") or {}).get("offsets") or {}
    if len(bounds) <= 1 and len(offsets) == 1:
        return int(next(iter(offsets)))
    if not bounds:
        raise ValueError("this clock fit has several segments but no segment_bounds "
                         "(written before tool_version 5): re-run "
                         "python -m tmaze.tools.sync_fit <bundle> --refit")
    raise ValueError("this clock fit has several segments: pass segment= or host_unix_s=")


def _fit_params(doc: dict) -> Tuple[Dict[str, float], float]:
    fit = doc.get("fit")
    if not fit:
        raise ValueError(f"no clock fit in this file (verdict {doc.get('verdict')!r})")
    return ({k: float(v) for k, v in (fit.get("offsets") or {}).items()},
            float(fit["rate"]))


def apply_clock_fit(doc: dict, fw_ms: float, *, segment: Optional[int] = None,
                    host_unix_s: Optional[float] = None) -> Optional[float]:
    """Firmware ms -> camera ticks (``offset[segment] + rate * fw_ms``) from a
    parsed ``clock_fit_<id>.json``. The segment is ``segment`` when given, else
    ``segment_of_event`` with ``host_unix_s`` (the event's host stamp, e.g. a
    trial row's ``*_iso`` twin), else the only one. None when no segment fits
    the event or it has no offset (no LED edges matched in it). Check
    ``doc["verdict"]`` first."""
    offsets, rate = _fit_params(doc)
    if segment is not None:
        seg: Optional[int] = segment
    elif host_unix_s is not None:
        seg = segment_of_event(doc, fw_ms, host_unix_s)
    else:
        seg = _only_segment(doc)
    if seg is None or str(seg) not in offsets:
        return None
    return offsets[str(seg)] + rate * fw_ms


def invert_clock_fit(doc: dict, cam_ticks: float, *, segment: Optional[int] = None,
                     host_unix_s: Optional[float] = None) -> Optional[Tuple[float, int]]:
    """Camera ticks -> (firmware ms, segment): the inverse of
    ``apply_clock_fit``. With ``host_unix_s`` (a video frame's sidecar stamp)
    each fitted segment is tried and kept only if the firmware ms it gives
    fits that segment (``segment_of_event``'s test). None when none does."""
    offsets, rate = _fit_params(doc)
    bounds = doc.get("segment_bounds")
    if segment is None and host_unix_s is not None and bounds:
        cands = []
        for b in bounds:
            off = offsets.get(str(b["segment"]))
            if off is None:
                continue
            m = _mismatch_s(b, (cam_ticks - off) / rate, host_unix_s)
            if m is not None:
                cands.append((m, int(b["segment"])))
        seg = _best(cands)
    else:
        seg = segment if segment is not None else _only_segment(doc)
    if seg is None or str(seg) not in offsets:
        return None
    return (cam_ticks - offsets[str(seg)]) / rate, seg
