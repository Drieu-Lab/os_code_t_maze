# ADR 0251: Record where each firmware-clock segment runs in the clock fit, and apply a saved fit from an event's two stamps

- **Status:** Accepted
- **Date:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/sync/spans.py` (`_segmented`, `SegmentBound`,
  `segment_bounds`), `host/tmaze/core/sync/clockfit.py`
  (`segment_bounds_record`, `segment_of_event`, `apply_clock_fit`,
  `invert_clock_fit`), `host/tmaze/tools/sync_fit.py` (`_read_serial`,
  `SyncRun.segment_bounds`, `clock_fit_dict`, `TOOL_VERSION` 4 -> 5, report),
  `host/tmaze/core/phase3/bundle_format.py` (`clock_fit_fields`),
  `examples/load_bundle_minimal.py` / `.m`, `docs/bundle-data-dictionary.md`
  (Trap 6)
- **Supersedes / Superseded by:** — (extends ADR-0154 and ADR-0209)

## Context

The Arduino's millisecond clock starts again from 0 when the board reboots
(ADR-0184) or switches mode (ADR-0064). `sync_fit` already handles this: the
serial parser counts a new firmware-clock **segment** whenever the ms value
runs backwards, and the clock fit gives each segment its own offset
(`cam_ticks = offsets[segment] + rate * fw_ms`). But `sync/clock_fit_<id>.json`
listed only the offsets by number. A reader holding a trial row's
`choice_cue_on_fw_ms` could not tell which segment it belongs to, because the
same ms value occurs in every segment. There was also no code in this repo
that applies a saved fit. Analysis did that in `drieu_lab_analysis`, which is
disconnected at handover (handover review `[A-17]`).

None of the 786 manifests on the rig PC and the `Z:` archive (checked
2026-12-06) has a `firmware_resets` entry, so every existing fit has one
segment. Cohort 2 and the ephys sessions can still reboot.

## Decision

- `clock_fit_<id>.json` gets a top-level **`segment_bounds`** list, one entry
  per segment in the serial capture: `segment`, the first and last serial line
  number and `n_lines`, the first and last firmware ms, the first and last
  host time (the ISO text as written and as POSIX seconds), `fitted` (the fit
  has an offset for it) and, when fitted, `cam_ticks_first` / `cam_ticks_last`.
  The list is written even when the fit failed. `sync_fit`'s `TOOL_VERSION`
  goes from 4 to 5.
- Segments are counted in **one place**, `spans._segmented`, which both
  `serial_spans` and `segment_bounds` use, so the bounds and the offsets always
  use the same numbering.
- **The segment of an event is found from both of its stamps,** its firmware
  ms and its PC time (the trial file's `*_iso` twins, the serial line's host
  stamp, the sidecar's `host_unix_s`; the PC clock does not restart). A
  segment fits when:
  - the firmware ms is within its first..last firmware ms, widened by 1 s
    each side (`SEGMENT_FW_MARGIN_MS`), and
  - the event's "PC time minus firmware time" is within 5 s
    (`SEGMENT_HOST_TOL_S`) of the segment's own, taken as the smaller of that
    difference at its first and at its last line.

  The closest fit wins. When no segment fits, the answer is `None` (NaN in
  MATLAB), never a guess. Each reboot moves "PC time minus firmware time" by
  the whole length of the segment before it, so two segments only compete
  when the earlier one lasted under about 10 s. The PC side of that
  difference is when a line arrived, which runs from a fraction of a second to
  a few seconds behind the firmware when lines are flushed late; taking the
  smaller of the two ends uses the least-delayed one, and 5 s covers the rest.
  A trial's `*_iso` is when the PC decided, which can come *before* the
  echoed line arrives; the rule does not depend on that order.
- Pure helpers in `clockfit.py` work on the parsed JSON, which is what an
  analysis script holds: `apply_clock_fit(doc, fw_ms, segment=, host_unix_s=)`
  gives camera ticks, and `invert_clock_fit(doc, cam_ticks, ...)` gives
  (firmware ms, segment).   `segment_of_event` gives the segment alone. An old
  fit (no `segment_bounds`) with one offset needs neither argument. A fit with
  several segments and no bounds raises an error that asks for a `--refit`. A
  failed fit raises "no clock fit in this file" with its verdict. A segment
  without an offset gives `None`.
- Both example readers carry twins of these helpers (they must not import
  `tmaze`), with a test that they give the same answers as the rig.
- `config/format.json` describes the new key in `sync.clock_fit_fields`. Its
  `FORMAT_VERSION` stays at 7 (owner, 2026-12-06): the key is optional and
  lives in a file `sync_fit` writes, and WP-3C4 reworks `format.json` next.

## Alternatives considered

- **Pick the segment by host time alone:** the last segment whose first line
  arrived at or before the event's PC time. The first version of this change
  did that; review rejected it. A trial's `*_iso` is the PC's decision time,
  about 60 ms (and after a flush, seconds) before the echoed line arrives, so
  the first trial event after a reboot would get the old segment and a wrong
  frame, silently.
- **Pick the segment by firmware ms range alone.** Does not work: every
  segment starts near 0, so ranges overlap. It is kept as the first check.
- **Pick the segment by camera tick range.** Works only for fitted segments.
  A segment without an offset has no tick range, so a frame in it would be
  given to the previous segment and get a wrong answer. The tick ranges are
  still written, for checking.
- **Use the manifest's `firmware_resets` list.** It records only reboots the
  host noticed (not mode switches), and only their host time. The serial
  capture is what the fit's numbering actually comes from.
- **Refit every Cohort 1 bundle to add the bounds.** Not needed: they all have
  one segment, and the helpers accept a one-segment fit without bounds.
- **Raise `FORMAT_VERSION` to 8.** Deferred to WP-3C4 (owner).

## Consequences

- From `sync_fit` v5, a reader can place any firmware-clock event of any
  segment on the video, from the host stamp the same row already carries.
- A segment with no matched LED blinks (for example a short stretch after a
  late reboot) still cannot be placed. A coarse fallback is FW-0094.
- An event that fits no segment (outside every firmware ms range, or with a PC
  time more than 5 s off) is not placed. That is the case for a Windows clock
  step of more than 5 s (`host_clock_step` verdict) inside the segment, for
  events in a segment lasting under about 10 s right after another, and for
  stamps from another session. Readers get `None`/NaN and must skip the event.
- Existing fits are unchanged. `sync_fit --all` still skips already-fit
  bundles, so their files keep `tool_version` 4 and no bounds.

## Evidence / links

- Handover review `[A-17]`; handover plan WP-3C3.
- Read-only scan of 786 manifests (rig PC + `Z:\Ravi\phase3_recordings`) for
  `firmware_resets`: none.
- Both examples, on a two-segment bundle written by the rig's writers and on
  the real fixture `600_20261204_152407`: identical output (Python; MATLAB
  R2026a).
- Tests: `host/tests/test_sync_core.py` (`TestSegmentBounds`,
  `TestApplyClockFit`, including a decision stamped before the new segment's
  first line arrived), `test_sync_fit.py` (`TestSegmentBoundsInClockFit`,
  including the report's segment lines), `test_load_bundle_example.py`
  (`TestMultiSegmentClockFit`, including the summary's mismatch warning, and
  the old-fit case in `TestClockFit`).
