"""trim_real_bundle.py - cut a real session bundle down to a small test fixture.

Builds ``host/tests/fixtures/real_trimmed/<session_id>/``: a real recorded
bundle with a few seconds of every text stream and no video, so the standalone
loader example (``examples/load_bundle_minimal.py``) is tested on real files and
not only on the synthetic golden bundle. The source bundle is only read.

The window runs from ``--pad-s`` seconds before trial ``--first-trial`` starts
to ``--pad-s`` seconds after trial ``first + n - 1`` ends, on the host clock.
Inside it the tool keeps, line for line as recorded:

- the trial and excursion rows, the video sidecar frames, the DLC head rows of
  those frames (matched on ``cam_block_id``), the serial lines, and the LED
  sync rows of those frames; every ``#`` header line and column row is kept;
- the serial ``PROTO`` / ``VERSION`` lines even when they fall before the window.

Copied whole: the manifest (its absolute rig-PC stream paths are kept on
purpose: the example must rebase them), ``config/format.json``,
``session_meta.json``, ``animal_state.json``, the camera stats and the clock
fit. The clock fit can come from ``--sync-dir`` (for example a
``sync_fit --dry-run --out`` folder) when the bundle has none.

The tool refuses a bundle whose firmware clock restarts before the window ends:
the trimmed serial file would then number the clock-fit segments wrongly.

Run (rig conda env ``drieu_t_maze``, from ``host/``):

    python -m tools.trim_real_bundle <bundle_dir> --sync-dir <folder> [--out DIR]

See PROGRAMS.md and host/tests/fixtures/real_trimmed/README.md.
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
from datetime import datetime
from typing import Iterable, List, Optional, Sequence, Set

COPY_WHOLE = ("config/format.json", "config/session_meta.json",
              "config/animal_state.json", "video/{sid}_camera_stats.json")


def _lines(path: str) -> List[str]:
    """File lines with their own line endings, so the copy is byte-faithful."""
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.readlines()


def _write(path: str, lines: Iterable[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.writelines(lines)


def _unix(iso: str) -> Optional[float]:
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return None


def _split_table(lines: Sequence[str]):
    """(header lines incl. the column row, column names, data lines)."""
    i = 0
    while i < len(lines) and lines[i].startswith("#"):
        i += 1
    columns = next(csv.reader([lines[i]])) if i < len(lines) else []
    return list(lines[:i + 1]), columns, list(lines[i + 1:])


def _cell(line: str, columns: List[str], name: str) -> str:
    cells = next(csv.reader([line]), [])
    try:
        return cells[columns.index(name)]
    except (ValueError, IndexError):
        return ""


def trial_window(task_lines: Sequence[str], first: int, n: int, pad_s: float):
    """(start, end) host epoch seconds spanning trials ``first..first+n-1``."""
    _, columns, data = _split_table(task_lines)
    stamps: List[float] = []
    for line in data:
        cells = dict(zip(columns, next(csv.reader([line]), [])))
        if not cells.get("trial", "").isdigit() or not first <= int(cells["trial"]) < first + n:
            continue
        stamps += [t for k, v in cells.items() if k.endswith("_iso") and v
                   for t in [_unix(v)] if t is not None]
    if not stamps:
        raise SystemExit(f"no timed rows for trials {first}..{first + n - 1}")
    return min(stamps) - pad_s, max(stamps) + pad_s


def _keep_rows(lines: Sequence[str], keep) -> List[str]:
    header, columns, data = _split_table(lines)
    return header + [ln for ln in data if keep(columns, ln)]


def trim_serial(lines: Sequence[str], start: float, end: float) -> List[str]:
    """Header + lines received inside the window + any PROTO/VERSION line."""
    out, prev_ms = [], None
    for ln in lines:
        if ln.startswith("#"):
            out.append(ln)
            continue
        parts = ln.rstrip("\r\n").split(",")
        if len(parts) < 3 or not parts[1].isdigit():
            continue
        t, ms = _unix(parts[0]), int(parts[1])
        if prev_ms is not None and ms < prev_ms - 1 and t is not None and t <= end:
            raise SystemExit("firmware clock restarts before the window ends; pick a "
                             "session or window without a restart")
        prev_ms = ms
        if parts[2] in ("PROTO", "VERSION") or (t is not None and start <= t <= end):
            out.append(ln)
    return out


def trim_bundle(bundle: str, out_root: str, *, sync_dir: Optional[str] = None,
                first_trial: int = 1, n_trials: int = 2, pad_s: float = 2.0) -> str:
    bundle = os.path.abspath(bundle)
    sid = os.path.basename(bundle.rstrip("\\/"))
    dst = os.path.join(out_root, sid)
    if os.path.exists(dst):
        raise SystemExit(f"{dst} exists; delete it first")
    src = lambda *p: os.path.join(bundle, *p)

    task = _lines(src("task", f"phase3_{sid}.csv"))
    start, end = trial_window(task, first_trial, n_trials, pad_s)

    def in_window(column):
        def keep(columns, ln):
            t = _unix(_cell(ln, columns, column))
            return t is not None and start <= t <= end
        return keep

    def trial_in_range(columns, ln):
        t = _cell(ln, columns, "trial")
        return t.isdigit() and first_trial <= int(t) < first_trial + n_trials

    _write(os.path.join(dst, "task", f"phase3_{sid}.csv"), _keep_rows(task, trial_in_range))
    exc = src("task", f"phase3_{sid}_excursions.csv")
    if os.path.exists(exc):
        _write(os.path.join(dst, "task", os.path.basename(exc)),
               _keep_rows(_lines(exc), in_window("iso")))

    def sidecar_keep(columns, ln):
        try:
            return start <= float(_cell(ln, columns, "host_unix_s")) <= end
        except ValueError:
            return False

    sidecar = _keep_rows(_lines(src("video", f"{sid}.csv")), sidecar_keep)
    _write(os.path.join(dst, "video", f"{sid}.csv"), sidecar)
    _, columns, frames = _split_table(sidecar)
    frame_ids: Set[str] = {_cell(ln, columns, "frame_idx") for ln in frames}
    block_ids: Set[str] = {_cell(ln, columns, "cam_block_id") for ln in frames}

    dlc = src("video", f"{sid}_dlc_head.csv")
    if os.path.exists(dlc):
        _write(os.path.join(dst, "video", os.path.basename(dlc)),
               _keep_rows(_lines(dlc), lambda c, ln: _cell(ln, c, "cam_block_id") in block_ids))

    _write(os.path.join(dst, "serial", f"serial_{sid}.csv"),
           trim_serial(_lines(src("serial", f"serial_{sid}.csv")), start, end))

    sync_src = sync_dir or src("sync")
    events = os.path.join(sync_src, f"led_events_{sid}.csv")
    if os.path.exists(events):
        _write(os.path.join(dst, "sync", os.path.basename(events)),
               _keep_rows(_lines(events), lambda c, ln: _cell(ln, c, "frame_idx") in frame_ids))
    fit = os.path.join(sync_src, f"clock_fit_{sid}.json")
    if os.path.exists(fit):
        os.makedirs(os.path.join(dst, "sync"), exist_ok=True)
        shutil.copyfile(fit, os.path.join(dst, "sync", os.path.basename(fit)))

    shutil.copyfile(src(f"session_{sid}.json"), os.path.join(dst, f"session_{sid}.json"))
    for rel in COPY_WHOLE:
        p = src(*rel.format(sid=sid).split("/"))
        if os.path.exists(p):
            os.makedirs(os.path.dirname(os.path.join(dst, rel.format(sid=sid))), exist_ok=True)
            shutil.copyfile(p, os.path.join(dst, *rel.format(sid=sid).split("/")))
    print(f"trimmed {sid}: host window {end - start:.1f} s, {len(frames)} frames -> {dst}")
    return dst


def _default_out() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "tests", "fixtures", "real_trimmed")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("bundle", help="source session bundle folder (only read)")
    ap.add_argument("--sync-dir", help="folder holding clock_fit_<id>.json + "
                                       "led_events_<id>.csv (default <bundle>/sync)")
    ap.add_argument("--out", help="output root (default host/tests/fixtures/real_trimmed)")
    ap.add_argument("--first-trial", type=int, default=1)
    ap.add_argument("--n-trials", type=int, default=2)
    ap.add_argument("--pad-s", type=float, default=2.0)
    a = ap.parse_args(argv)
    trim_bundle(a.bundle, a.out or _default_out(), sync_dir=a.sync_dir,
                first_trial=a.first_trial, n_trials=a.n_trials, pad_s=a.pad_s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
