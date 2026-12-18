"""
dlc_pick_frames - save the video frames the live DeepLabCut model was least
sure about, for labelling before a retraining (docs/decisions/0231).

    python -m tmaze.tools.dlc_pick_frames --out <dir> --session 600_20261027_152320 [...]
        [--regions well_side returns] [--per-region 5] [--min-gap-s 2]
        [--max-likelihood 0.6]

Per session it reads ``video/<sid>_dlc_head.csv`` (the live head file) and the
video sidecar, keeps frames where the blob tracker was locked on
(``TRACKING``), the head centre's likelihood was below ``--max-likelihood`` and
at least one body part (neck, spine, tail base) was at or above it - the model
sees the rat but not its head - in the asked-for regions (classified from the blob centre with the session's
``config/zones.json``), and picks the lowest ones, at least ``--min-gap-s``
apart. It writes ``<out>/<sid>/img<frame>.png`` (DeepLabCut's labelled-frame
names) and ``<out>/picks.csv``. Nothing in the bundle or the DLC project is
changed: copying the images into the project is part of the retraining.

``--strategy spatial`` (docs/decisions/0322) reads many sessions at once
(``--from``/``--to``/``--animal``, or ``--session``), maps per animal how often
each body part is found in each grid square (``--cell-cm``) of the image, and
spreads ``--budget`` frames: split among animals by how often the head is
missed in the maze zones, then per animal ``--good-share`` from well-tracked
squares, ``--edge-per-animal`` from outside every zone, and the rest by each
square's head-miss rate x the square root of the time spent there (at most
``--cap`` per square), taking sessions in turn. It writes ``map_<animal>.png``, ``cell_stats.csv``,
``zone_stats.csv``, ``sessions.csv`` and ``plan.csv``; ``--map-only`` stops
there, otherwise the frames and ``picks.csv`` follow.

    python -m tmaze.tools.dlc_pick_frames --strategy spatial --from 2026-10-27 \
        --out <dir> [--budget 75] [--map-only]

Reads the video from start to end (~3 min for a 90k-frame session) because
seeking in H.264 is not frame-exact. Needs ``opencv-python`` (and
``matplotlib`` for the maps).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from tmaze.core import dlc_frame_pick as P
from tmaze.core.dlc_head import HEAD_PART
from tmaze.core.maze_state import ZoneMap
from tmaze.core.offline_track import find_video, video_problem

DETAIL_PARTS = ("nose", "right_ear", "left_ear", HEAD_PART, "neck", "mid_spine_neck")


def read_table(path: str) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    """(``# key: value`` header, rows) of a sidecar-style CSV."""
    header: Dict[str, str] = {}
    with open(path, encoding="utf-8", newline="") as fh:
        lines = []
        for ln in fh:
            if ln.startswith("#"):
                key, _, val = ln[1:].partition(":")
                header[key.strip()] = val.strip()
            else:
                lines.append(ln)
    return header, list(csv.DictReader(lines))


def _float(v: Optional[str]) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def join_keys(sidecar: Sequence[Dict[str, str]], dlc: Sequence[Dict[str, str]]
              ) -> Tuple[Dict[int, Dict[str, str]], List[int]]:
    """The DLC rows by frame key, and each sidecar row's key, so the two files
    join frame for frame."""
    dlc_has = bool(dlc) and bool(dlc[0].get("cam_block_id_unwrapped"))  # since ADR-0250
    if dlc_has:
        keys = [int(r["cam_block_id_unwrapped"]) for r in dlc]
    else:
        keys = P.unwrap_block_ids(int(r["cam_block_id"]) for r in dlc)
    by_key: Dict[int, Dict[str, str]] = {}
    for k, r in zip(keys, dlc):
        by_key.setdefault(k, r)
    # From format 8 the sidecar has the column too, counted from the same start
    # frame as the head file's (docs/decisions/0252).
    if dlc_has and sidecar and sidecar[0].get("cam_block_id_unwrapped"):
        side_keys = [int(r["cam_block_id_unwrapped"]) for r in sidecar]
    else:
        side_keys = P.unwrap_block_ids(int(r["cam_block_id"]) for r in sidecar)
    return by_key, side_keys


def candidates(sidecar: Sequence[Dict[str, str]], dlc: Sequence[Dict[str, str]],
               zones: ZoneMap, width: int, height: int, regions: Sequence[str],
               cutoff: float = 0.6
               ) -> Tuple[List[P.Candidate], Dict[int, Dict[str, str]]]:
    """Frames that may be picked, and the DLC row of each (by frame_idx)."""
    by_key, side_keys = join_keys(sidecar, dlc)
    out: List[P.Candidate] = []
    rows: Dict[int, Dict[str, str]] = {}
    for k, s in zip(side_keys, sidecar):
        d = by_key.get(k)
        if d is None or s.get("track_state") != "TRACKING" or d.get("dlc_status") not in ("ok", "low"):
            continue
        cx, cy, lk = _float(s.get("track_cx")), _float(s.get("track_cy")), \
            _float(d.get(f"{HEAD_PART}_likelihood"))
        body = [_float(d.get(f"{b}_likelihood")) for b in P.BODY_PARTS]
        if cx is None or cy is None or not P.head_unsure_body_seen(lk, body, cutoff):
            continue
        region = P.region_of(zones.classify_point(cx / width, cy / height))
        if region not in regions:
            continue
        f = int(s["frame_idx"])
        out.append(P.Candidate(f, region, lk))
        rows[f] = d
    return out, rows


def save_frames(video: str, frames: Sequence[int], folder: str, n_frames: int) -> List[int]:
    """Write the wanted frames as PNGs; return the ones found in the video."""
    import cv2
    os.makedirs(folder, exist_ok=True)
    want, done = set(frames), []
    cap = cv2.VideoCapture(video)
    try:
        i, last = 0, max(frames) if frames else -1
        while i <= last:
            ok = cap.grab()
            if not ok:
                break
            if i in want:
                ok, img = cap.retrieve()
                if ok:
                    cv2.imwrite(os.path.join(folder, P.image_name(i, n_frames)), img)
                    done.append(i)
            i += 1
    finally:
        cap.release()
    return done


def pick_session(bundle: str, sid: str, regions: Sequence[str], per_region: int,
                 min_gap_s: float, max_likelihood: float):
    """(picks, DLC rows by frame, frame count, fps) for one session."""
    v = os.path.join(bundle, "video")
    header, sidecar = read_table(os.path.join(v, sid + ".csv"))
    _, dlc = read_table(os.path.join(v, sid + "_dlc_head.csv"))
    with open(os.path.join(bundle, "config", "zones.json"), encoding="utf-8") as fh:
        zones = ZoneMap.from_dict(json.load(fh))
    fps = float(header.get("fps") or 25.0)
    cands, rows = candidates(sidecar, dlc, zones, int(header.get("width", 1280)),
                             int(header.get("height", 1024)), regions, max_likelihood)
    picks = P.pick(cands, per_region, max(1, int(round(min_gap_s * fps))))
    return picks, rows, len(sidecar), fps


# ------------------------------------------------- spatial strategy (ADR-0322)
@dataclass
class Scan:
    """One animal's sessions read together (``--strategy spatial``)."""
    cells: Dict[P.Cell, P.CellTally] = field(default_factory=dict)
    zones: Dict[str, P.CellTally] = field(default_factory=dict)
    weak: Dict[P.Cell, List[P.FrameRef]] = field(default_factory=dict)
    good: Dict[P.Cell, List[P.FrameRef]] = field(default_factory=dict)
    edge: List[P.FrameRef] = field(default_factory=list)
    in_zone: int = 0
    in_zone_missed: int = 0
    background: str = ""


def scan_session(scan: Scan, sid: str, sidecar: Sequence[Dict[str, str]],
                 dlc: Sequence[Dict[str, str]], zones: ZoneMap, width: int, height: int,
                 cell_px: float, cutoff: float = 0.6, good_every: int = 25) -> float:
    """Add one session to ``scan``; return the share of tracked frames that found
    their DLC row (a low share means the two files don't line up)."""
    by_key, side_keys = join_keys(sidecar, dlc)
    tracked = joined = 0
    for k, s in zip(side_keys, sidecar):
        if s.get("track_state") != "TRACKING":
            continue
        tracked += 1
        d = by_key.get(k)
        if d is None:
            continue
        joined += 1
        cx, cy = _float(s.get("track_cx")), _float(s.get("track_cy"))
        if d.get("dlc_status") not in ("ok", "low") or cx is None or cy is None:
            continue
        lks = {p: _float(d.get(f"{p}_likelihood")) for p in P.ALL_PARTS}
        zone = zones.classify_point(cx / width, cy / height)
        cell = P.cell_of(cx, cy, cell_px)
        scan.cells.setdefault(cell, P.CellTally()).add(lks, zone, cutoff)
        scan.zones.setdefault(zone or "", P.CellTally()).add(lks, zone, cutoff)
        head = lks.get(HEAD_PART)
        missed = P.head_unsure_body_seen(head, (lks.get(b) for b in P.BODY_PARTS), cutoff)
        f = int(s["frame_idx"])
        if zone:
            scan.in_zone += 1
            scan.in_zone_missed += missed
        if missed:
            ref = P.FrameRef(sid, f, head if head is not None else -1.0)
            (scan.weak.setdefault(cell, []) if zone else scan.edge).append(ref)
        elif zone and f % good_every == 0 and all(
                lk is not None and lk >= cutoff for lk in lks.values()):
            scan.good.setdefault(cell, []).append(P.FrameRef(sid, f, head))
    return joined / tracked if tracked else 0.0


@dataclass(frozen=True)
class Pick:
    animal: str
    kind: str               # weak / good / edge
    cell: Optional[P.Cell]
    zone: str
    ref: P.FrameRef


def plan(scans: Dict[str, Scan], budget: int, cap: int, good_share: float,
         edge_per_animal: int, min_gap: int, good_min_frames: int = 200,
         good_min_share: float = 0.95, weak_min_frames: int = 50) -> List[Pick]:
    """The frames to save: ``budget`` split among animals by in-zone head-miss
    rate; per animal ``good_share`` from well-tracked squares (one per square,
    busiest first), ``edge_per_animal`` from outside every zone, the rest by
    each square's head-miss rate x the square root of its frames (squares with
    fewer than ``weak_min_frames`` frames left out), at most ``cap`` per square."""
    rates = {a: s.in_zone_missed / s.in_zone for a, s in scans.items() if s.in_zone}
    budgets = P.animal_budgets(rates, budget, minimum=budget // (2 * max(len(rates), 1)))
    out: List[Pick] = []
    for a in sorted(budgets):
        s, b = scans[a], budgets[a]
        taken: List[P.FrameRef] = []
        n_good = int(round(good_share * b))
        n_edge = min(edge_per_animal, len(s.edge))
        good_cells = {c: float(t.frames) for c, t in s.cells.items()
                      if t.frames >= good_min_frames and t.share(HEAD_PART) >= good_min_share
                      and s.good.get(c)}
        for c, n in P.allocate(good_cells, n_good, cap=1).items():
            out += [Pick(a, "good", c, s.cells[c].zone(), r)
                    for r in P.spread(s.good[c], n, min_gap, taken)]
        out += [Pick(a, "edge", None, "", r) for r in P.spread(s.edge, n_edge, min_gap, taken)]
        # rate x sqrt(time) = missed / sqrt(frames): the busy start well doesn't
        # take every frame, and a rarely visited square doesn't either.
        weak = {c: len(v) / math.sqrt(s.cells[c].frames) for c, v in s.weak.items()
                if s.cells[c].frames >= weak_min_frames}
        n_weak = b - sum(1 for p in out if p.animal == a)
        for c, n in P.allocate(weak, n_weak, cap).items():
            out += [Pick(a, "weak", c, s.cells[c].zone(), r)
                    for r in P.spread(s.weak[c], n, min_gap, taken)]
    return out


def write_map(out: str, scans: Dict[str, Scan], cell_px: float, min_frames: int) -> None:
    """``cell_stats.csv``, ``zone_stats.csv`` and one ``map_<animal>.png`` per
    animal: the share of frames that found each part, per grid square."""
    parts = list(P.ALL_PARTS)
    with open(os.path.join(out, "cell_stats.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["animal", "col", "row", "x_px", "y_px", "zone", "frames", "head_missed"]
                   + [f"found_{p}" for p in parts])
        for a, s in sorted(scans.items()):
            for (c, r), t in sorted(s.cells.items()):
                w.writerow([a, c, r, round(c * cell_px), round(r * cell_px), t.zone(), t.frames,
                            t.head_missed] + [round(t.share(p), 4) for p in parts])
    with open(os.path.join(out, "zone_stats.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["animal", "zone", "frames", "head_missed"] + [f"found_{p}" for p in parts])
        for a, s in sorted(scans.items()):
            for z, t in sorted(s.zones.items()):
                w.writerow([a, z or "(outside zones)", t.frames, t.head_missed]
                           + [round(t.share(p), 4) for p in parts])
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    for a, s in sorted(scans.items()):
        bg = plt.imread(s.background) if s.background else None
        fig, axes = plt.subplots(3, 4, figsize=(20, 14))
        panels = [(p, p.replace("_", " ")) for p in parts] + [
            ("frames", "time spent (log scale)"), ("head_missed", "head missed, frames (log scale)")]
        for ax, (key, title) in zip(axes.ravel(), panels):
            if bg is not None:
                ax.imshow(bg, cmap="gray")
            cells = [(c, t) for c, t in s.cells.items() if t.frames >= min_frames]
            if key in ("frames", "head_missed"):
                # Log scale: the start-well squares hold most of the time.
                top = math.log1p(max((getattr(t, key) for _, t in cells), default=1) or 1)
                val = {c: math.log1p(getattr(t, key)) / top for c, t in cells}
                cmap = plt.get_cmap("magma")
            else:
                val = {c: t.share(key) for c, t in cells}
                cmap = plt.get_cmap("RdYlGn")
            for (c, r), v in val.items():
                ax.add_patch(Rectangle((c * cell_px, r * cell_px), cell_px, cell_px,
                                       color=cmap(v), alpha=0.85, lw=0))
            ax.set_title(title)
            ax.axis("off")
        fig.suptitle(f"{a}: share of frames each part is found (likelihood >= 0.6) per "
                     f"square; red 0, green 1; squares with < {min_frames} frames left out")
        fig.savefig(os.path.join(out, f"map_{a}.png"), dpi=60, bbox_inches="tight")
        plt.close(fig)


def _cm_per_px(bundle: str) -> float:
    try:
        with open(os.path.join(bundle, "config", "rig_scale.json"), encoding="utf-8") as fh:
            return float(json.load(fh)["cm_per_px"])
    except (OSError, KeyError, ValueError, TypeError):
        return 0.233


def select_sessions(bundles: Dict[str, str], sessions: Sequence[str], date_from: str,
                    date_to: str, animals: Sequence[str],
                    known: Optional[Sequence[str]]) -> List[str]:
    """``--session`` ids as given, else every bundle in the date range (and of
    the asked-for animals) whose animal is in ``animals.json``."""
    from tmaze.tools.dlc_offline import session_animal_date
    if sessions:
        return list(sessions)
    out = []
    for sid in sorted(bundles):
        animal, day = session_animal_date(sid)
        if not day or (date_from and day < date_from) or (date_to and day > date_to):
            continue
        if (animals and animal not in animals) or (known is not None and animal not in known):
            continue
        out.append(sid)
    return out


def run_spatial(a, bundles: Dict[str, str], sids: Sequence[str]) -> int:
    scans: Dict[str, Scan] = {}
    log = []
    cell_px = None
    videos: Dict[str, Tuple[str, int, float]] = {}
    for sid in sids:
        bundle = bundles.get(sid)
        video = find_video(bundle, sid) if bundle else None
        v = os.path.join(bundle, "video") if bundle else ""
        why = video_problem(bundle) if bundle else ""
        if why:
            log.append((sid, f"skipped: {why}", 0, ""))
            print(f"{sid}: skipped - {why}")
            continue
        if not video or not os.path.isfile(os.path.join(v, sid + "_dlc_head.csv")):
            log.append((sid, "skipped: no bundle / video / _dlc_head.csv", 0, ""))
            continue
        if cell_px is None:
            cell_px = a.cell_cm / _cm_per_px(bundle)
        header, sidecar = read_table(os.path.join(v, sid + ".csv"))
        _, dlc = read_table(os.path.join(v, sid + "_dlc_head.csv"))
        with open(os.path.join(bundle, "config", "zones.json"), encoding="utf-8") as fh:
            zones = ZoneMap.from_dict(json.load(fh))
        animal = sid.split("_")[0]
        trial = Scan()
        share = scan_session(trial, sid, sidecar, dlc, zones, int(header.get("width", 1280)),
                             int(header.get("height", 1024)), cell_px, a.max_likelihood)
        if share < a.min_join:
            log.append((sid, f"skipped: only {share:.0%} of tracked frames match a DLC row",
                        len(sidecar), f"{share:.3f}"))
            print(f"{sid}: skipped, only {share:.0%} of tracked frames match a DLC row")
            continue
        _merge(scans.setdefault(animal, Scan()), trial)
        bg = os.path.join(v, sid + "_background.png")
        if os.path.isfile(bg):
            scans[animal].background = bg
        videos[sid] = (video, len(sidecar), float(header.get("fps") or 25.0))
        log.append((sid, "used", len(sidecar), f"{share:.3f}"))
        print(f"{sid}: read ({len(sidecar)} frames)")
    with open(os.path.join(a.out, "sessions.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["session", "status", "frames", "joined_share"])
        w.writerows(log)
    if not scans:
        print("no usable sessions")
        return 1
    write_map(a.out, scans, cell_px, a.map_min_frames)
    picks = plan(scans, a.budget, a.cap, a.good_share, a.edge_per_animal,
                 max(1, int(round(a.min_gap_s * 25.0))))
    with open(os.path.join(a.out, "plan.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["animal", "kind", "col", "row", "zone", "session", "frame_idx",
                    "head_center_likelihood"])
        for p in picks:
            w.writerow([p.animal, p.kind, *(p.cell or ("", "")), p.zone, p.ref.session,
                        p.ref.frame_idx, round(p.ref.likelihood, 4)])
    for an in sorted(scans):
        mine = [p for p in picks if p.animal == an]
        kinds = {k: sum(1 for p in mine if p.kind == k) for k in ("weak", "good", "edge")}
        print(f"{an}: {len(mine)} frames planned ({', '.join(f'{k} {n}' for k, n in kinds.items())})")
    print(f"map and plan written to {a.out}")
    if a.map_only:
        return 0
    rows = []
    for sid in sorted({p.ref.session for p in picks}):
        video, n, fps = videos[sid]
        mine = [p for p in picks if p.ref.session == sid]
        saved = set(save_frames(video, [p.ref.frame_idx for p in mine], os.path.join(a.out, sid), n))
        for p in mine:
            if p.ref.frame_idx in saved:
                rows.append({"session": sid, "frame_idx": p.ref.frame_idx,
                             "image": f"{sid}/{P.image_name(p.ref.frame_idx, n)}",
                             "t_s": round(p.ref.frame_idx / fps, 2), "kind": p.kind,
                             "zone": p.zone, "head_center_likelihood": round(p.ref.likelihood, 4)})
        print(f"{sid}: {len(saved)} frames saved")
    _write_picks(a.out, rows)
    return 0


def _merge(into: Scan, new: Scan) -> None:
    for src, dst in ((new.cells, into.cells), (new.zones, into.zones)):
        for k, t in src.items():
            d = dst.setdefault(k, P.CellTally())
            d.frames += t.frames
            d.head_missed += t.head_missed
            for p, n in t.found.items():
                d.found[p] = d.found.get(p, 0) + n
            for z, n in t.zones.items():
                d.zones[z] = d.zones.get(z, 0) + n
    for src, dst in ((new.weak, into.weak), (new.good, into.good)):
        for c, v in src.items():
            dst.setdefault(c, []).extend(v)
    into.edge.extend(new.edge)
    into.in_zone += new.in_zone
    into.in_zone_missed += new.in_zone_missed


def _write_picks(out: str, rows: List[Dict]) -> None:
    path = os.path.join(out, "picks.csv")
    if rows:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} frames listed in {path}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="folder for <sid>/img*.png + picks.csv")
    ap.add_argument("--session", action="append", default=[], help="session id (repeatable)")
    ap.add_argument("--from", dest="date_from", default="", metavar="YYYY-MM-DD",
                    help="sessions recorded on or after this day (instead of --session)")
    ap.add_argument("--to", dest="date_to", default="", metavar="YYYY-MM-DD")
    ap.add_argument("--animal", action="append", default=[], help="only this animal (repeatable)")
    ap.add_argument("--strategy", choices=["per-region", "spatial"], default="per-region",
                    help="per-region: N lowest per region per session (ADR-0231); spatial: "
                         "map every part over a grid, then spread --budget frames by head-miss "
                         "rate x sqrt(time spent) per square (ADR-0322)")
    ap.add_argument("--regions", nargs="+", default=["well_side", "returns"],
                    choices=sorted(P.REGIONS))
    ap.add_argument("--per-region", type=int, default=5, help="frames per region per session")
    ap.add_argument("--min-gap-s", type=float, default=2.0)
    ap.add_argument("--max-likelihood", type=float, default=0.6)
    sp = ap.add_argument_group("spatial strategy")
    sp.add_argument("--budget", type=int, default=75, help="frames in total, all animals")
    sp.add_argument("--cell-cm", type=float, default=5.0, help="grid square size")
    sp.add_argument("--cap", type=int, default=3, help="most frames from one square")
    sp.add_argument("--good-share", type=float, default=0.1,
                    help="share of each animal's frames from well-tracked squares")
    sp.add_argument("--edge-per-animal", type=int, default=2,
                    help="frames per animal from outside every zone (head out of view)")
    sp.add_argument("--min-join", type=float, default=0.9,
                    help="skip a session where fewer tracked frames match a DLC row")
    sp.add_argument("--map-min-frames", type=int, default=50,
                    help="leave squares with fewer frames off the maps")
    sp.add_argument("--map-only", action="store_true",
                    help="write the maps and plan.csv, don't read the videos")
    a = ap.parse_args(argv)

    from tmaze.tools.dlc_offline import known_animals, parse_day
    try:
        a.date_from, a.date_to = parse_day(a.date_from), parse_day(a.date_to)
    except ValueError as e:
        ap.error(str(e))
    if not a.session and not a.date_from:
        ap.error("give --session or --from")
    from tmaze.io.derivatives_io import session_bundles
    bundles = session_bundles()
    os.makedirs(a.out, exist_ok=True)
    sids = select_sessions(bundles, a.session, a.date_from, a.date_to, a.animal,
                           None if a.session else known_animals())
    if a.strategy == "spatial":
        return run_spatial(a, bundles, sids)
    out_rows = []
    for sid in sids:
        bundle = bundles.get(sid)
        video = find_video(bundle, sid) if bundle else None
        why = video_problem(bundle) if bundle else ""
        if why:
            print(f"{sid}: skipped - {why}")
            continue
        if not video or not os.path.isfile(os.path.join(bundle, "video", sid + "_dlc_head.csv")):
            print(f"{sid}: no bundle / video / _dlc_head.csv - skipped")
            continue
        picks, rows, n, fps = pick_session(bundle, sid, a.regions, a.per_region,
                                           a.min_gap_s, a.max_likelihood)
        saved = set(save_frames(video, [p.frame_idx for p in picks], os.path.join(a.out, sid), n))
        for p in picks:
            if p.frame_idx not in saved:
                continue
            d = rows[p.frame_idx]
            out_rows.append({"session": sid, "frame_idx": p.frame_idx,
                             "image": f"{sid}/{P.image_name(p.frame_idx, n)}",
                             "t_s": round(p.frame_idx / fps, 2), "region": p.region,
                             **{f"{q}_likelihood": d.get(f"{q}_likelihood", "")
                                for q in DETAIL_PARTS}})
        by = {r: sum(1 for p in picks if p.region == r) for r in a.regions}
        print(f"{sid}: {len(saved)} frames saved ({', '.join(f'{r} {k}' for r, k in by.items())})")
    _write_picks(a.out, out_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
