# Trimmed real bundle fixture

`600_20261204_152407/` is a real Cohort 1 session (rat 600, 2026-12-04) cut down
to about 12 seconds around its first two trials, with no video. It exists so the
stand-alone loader example ([`examples/load_bundle_minimal.py`](../../../../examples/load_bundle_minimal.py))
is tested on real files, not only on the synthetic golden bundle; the tests are
in `host/tests/test_load_bundle_example.py`. See
[`docs/bundle-data-dictionary.md`](../../../../docs/bundle-data-dictionary.md).

What it keeps on purpose:

- the manifest exactly as recorded, with **absolute rig-PC paths** in
  `streams` (the loader must rebase them);
- `format.json` with `sensor_polarity: corrected`, the serial capture, the DLC
  head file (joined to frames on `cam_block_id`), the excursions file (`proto=1`);
- a clock fit (`sync/`) and its LED edges.

What it cannot show (no Cohort 1 bundle has them, so the tests write small files
with the rig's own writers instead): superseded or `UNCUED` trials, a
`cam_block_id` restart (65535 -> 1), old (`legacy_inverted`) polarity, and an
excursions `proto=2` file.

## How it was made (2026-12-06, WP-1F-b)

The source bundle had no clock fit, so one was made with `sync_fit`'s dry run,
which writes only to `--out` and leaves the bundle and its manifest untouched
(verdict `ok`, 892 pairs, residual MAD 9.9 ms). Then the trim tool copied the
window. From `host/` in the `drieu_t_maze` env:

```
python -m tmaze.tools.sync_fit C:\Users\Celine\Documents\t-maze_recordings\phase3_recordings\600_20261204_152407 --dry-run --out <scratch>\sync_dryrun_1fb
python -m tools.trim_real_bundle C:\Users\Celine\Documents\t-maze_recordings\phase3_recordings\600_20261204_152407 --sync-dir <scratch>\sync_dryrun_1fb
```

Defaults used: `--first-trial 1 --n-trials 2 --pad-s 2.0` (297 frames). The
clock fit is the dry-run output, not part of the recorded bundle.
