# ADR 0348: Stabilize the Rig window and distinguish an empty recording folder

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** Experiment Control (camera layout), Records Manager (folder scan, Sessions)
- **Supersedes / Superseded by:** —

## Context

In rehearsal on `04060f2`, restoring a maximized window by dragging its
title bar, then switching Compact and Wide, could make the camera and
window resize one another repeatedly (B15). A fixed test geometry hid the
problem. The cue mapping was hard to find and the probe draw hard to see.

Records Manager treated a successful scan with no sessions as a failed
scan (D1). The supplement from one daily record also looked like a separate
amount on every session. Ravi requested these five corrections outside Task.

## Decision

- Give the camera layout an initial restored size of 90% of the screen
  in each direction before maximizing. This leaves room for the window
  frame and taskbar. The operator can resize it. Fit the preview to the
  available height and reserve the existing side panel and margins
  (720 + 40 pixels) against the current window width, not the monitor.
- Show the mapping from the ribbon's preview or running snapshot. Keep the
  exact frequencies or rates in the key without revealing hidden trial
  assignments. Use bold, dark probe text; keep Draw, Start, numbering,
  question marks and dashed bands distinct.
- Return an empty set when a recording folder can be listed but contains
  no sessions. Reserve `None` for no successful listing. Keep missing and
  inaccessible folders distinct, retain date-specific unreadable session
  warnings, and flag an empty scan against a nonempty session list. Do not
  infer orphan annotations from an incomplete scan.
- Label the daily supplement separately from task and manual rewards on
  the Sessions water line. Reporting still counts the daily record once.

## Alternatives considered

- Delay redraws or force maximization: the feedback path would remain
  or the operator would lose a usable restored window.
- Suppress the warning for every empty result: a missing archive or
  unreadable session would look like a successful check.

## Consequences

The mapping takes one line of preview space. It describes the plan, not
proof of playback. A partial inventory can identify new sessions but
cannot prove one is missing. No change to Task, Classic's image limit,
recording, trial generation, reward commands, file formats or launch flags.
Repeat the restore and width switches on the rig and over Remote Desktop
after integration. This decision does not approve deployment.

## Evidence / links

- [Operator runbook](../operator-runbook.md), [camera layout](0330-camera-led-rig-view.md)
- `host/tests/test_camera_layout_wiring.py`, `test_records_manager_roster.py`,
  `test_session_detail.py`. Test restored geometry before any manual resize.
