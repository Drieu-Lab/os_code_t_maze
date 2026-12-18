# ADR 0322: Pick frames to label by where in the maze the model misses the head (`dlc_pick_frames --strategy spatial`)

- **Status:** Accepted
- **Date:** 2026-12-17
- **Number:** committed as ADR-0312 on the live branch (e694114); renumbered 0322 when merged into dev (WP-DC14d), where 0312 was already taken
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/dlc_frame_pick.py` (grid squares, per-square
  tallies, budget sharing, session spreading), `host/tmaze/tools/dlc_pick_frames.py`
  (`--strategy spatial`, `--from`/`--to`/`--animal`, maps and plan files)
- **Supersedes / Superseded by:** — (adds a second strategy beside
  [ADR-0231](0231-dlc-frames-to-label.md), which stays the default)

## Context

The new lighting went in on 2026-10-27 and stayed the same through December,
but the live DeepLabCut model's head-centre detection never recovered
([ADR-0231](0231-dlc-frames-to-label.md) has the first measurements). A
retraining (iteration 2) needs frames to label. ADR-0231's picker takes the N
lowest-[likelihood](../glossary.md#likelihood-pcutoff) frames per region per
session, so where the frames come from depends on which sessions you list, and
it says nothing about where in the maze each body part is weak.

A map of 67 sessions (2026-10-27 to 2026-12-16; rat 602 has none after 11-19),
the share of frames each part is found (likelihood >= 0.6) per 5 cm square of
the camera image, showed:

- The rats spend 58-72% of their time at the start well (HUB), where the head is
  found 92-95% of the time. In rat 600's return arms it is found 69-74%, in the
  choice arms and junction 86-95%.
- The nose is the weakest part everywhere (33-62% at the well).
- At the bottom image edge the head is out of view: head parts are missed and
  the tail is found. Rats 601 and 602 spend 16-23% of their time outside the
  maze zones, mostly there.
- A red outer rim (every part missed, tail included) for rats 601 and 602,
  against the outer walls. Not looked at yet.
- Five sessions whose live head file does not line up with the video sidecar
  (fewer than 90% of tracked frames find their row; e.g. `602_20261119_144414`
  27%, `600_20261208_153701` 21%).

## Decision

`python -m tmaze.tools.dlc_pick_frames --strategy spatial --from 2026-10-27 --out <dir>`:

- **Sessions**: every bundle in the date range (`--to`, `--animal` narrow it)
  whose animal is in `animals.json`, or the `--session` ids. A session where
  fewer than 90% (`--min-join`) of tracked frames match a row of the live head
  file is skipped and listed in `sessions.csv`.
- **Map**: per animal, per square of `--cell-cm` 5 cm (from the bundle's
  `rig_scale.json`) located by the blob centre, the share of frames each of the
  ten parts is found; also per maze zone. Written as `map_<animal>.png`,
  `cell_stats.csv` and `zone_stats.csv`. `--map-only` stops here (plus
  `plan.csv`) so the map can be reviewed before the videos are read.
- **Candidate frames**: unchanged from ADR-0231 - the head centre below 0.6
  while a body part (neck, spine, tail base) is at or above it.
- **Budget** (`--budget` 75 in total): split among animals by how often each
  one's head is missed inside the maze zones, at least a sixth of the total
  each. Per animal:
  - 10% (`--good-share`) from well-tracked squares (head found >= 95%, at least
    200 frames), one per square, busiest first, all parts found - so the
    retrained model is also shown places it already gets right;
  - 2 (`--edge-per-animal`) from outside every zone (the head out of view, to
    be labelled with the visible parts only);
  - the rest by each square's **head-miss rate x the square root of its frames**
    (squares under 50 frames left out), at most 3 (`--cap`) per square.
- **Spread**: within a square, sessions take turns (most candidates first),
  lowest head likelihood first within a session, at least 2 s apart in a session.
- The frames, `plan.csv` and `picks.csv` go to the folder given; nothing is
  written into the DLC project (as in ADR-0231).

## Alternatives considered

- **Share by the number of head-missed frames per square**: first plan; the
  busy well took 13-17 of each rat's 17-22 weak-spot frames although it tracks
  relatively well. With rate x sqrt(time) it is 10-11, and rat 600's return arms
  go from 3 to 8.
- **Share by miss rate alone**: a square visited a few hundred frames with a
  high rate would take as many frames as the well; the square root keeps time
  spent in the weighting without letting it dominate.
- **Also pick for a missed nose, or for the all-parts-missed rim**: decided
  against for this round (the head centre is what the task uses, ADR-0230);
  every saved frame gets all parts labelled anyway.
- **Zones instead of a grid**: too coarse - the weak places are inside zones
  (the well corners, the ends of the return arms).

## Consequences

- One run picks for the whole period instead of hand-chosen sessions: 75 frames
  over 10-14 sessions per rat, each weak-spot frame from a different square.
- The map is a by-product worth keeping for the next round: rerun it after
  retraining to see whether the weak squares turned green.
- The rim and the nose are left as they are; if they matter after retraining,
  they need their own candidate rule.
- Reading the videos for the picks takes about 3 minutes per 90k-frame session.

## Evidence / links

- Map and plan: `Z:\Ravi\dlc\iter2_frame_picks\` (`map_600/601/602.png`,
  `cell_stats.csv`, `zone_stats.csv`, `sessions.csv`, `plan.csv`).
- Earlier evaluation of the lighting change: `t-maze_recordings/_dlc_lighting_eval/`.
- Tests: `host/tests/test_dlc_frame_pick.py` (`TestSpatialCore`, `TestSpatialTool`).
