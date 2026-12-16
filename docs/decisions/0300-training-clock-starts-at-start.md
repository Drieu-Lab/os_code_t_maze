# ADR 0300: The training clock starts at Start

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** Session clock and limit decisions (WP-DC07a); design §§3, 8, 11; DC07b scope
- **Supersedes / Superseded by:** Supersedes the "first reliable animal detection" default and the "Start training clock at" setting in design §3 and the companion plan's DC07a/07b. Builds on ADR-0190 and ADR-0264 (the limit arithmetic).

## Context

The design had two clock starts: at first reliable detection of the animal
(default, with a "Waiting for animal" state) or at Session Start. The detection
start needed a trustworthy detection signal, a preview setting, saved fields and
rules so that a hand or a prediction could not start training. The owner chose
to avoid that complexity for now.

## Decision

**Training time starts at Start and subtracts pauses only.** Placement time
counts toward the limit. There is no setting, no detection start and no
"Waiting for animal" state. The pure logic is `core/session/training_clock.py`.
It takes supplied times and counts and returns whether the limit has fired,
which one, and the elapsed, paused and training seconds. The count limit
and the time limit are checked together. The count wins a tie. A limit that
has fired stays fired: Resume, a pause that ends later or a lower count cannot
reopen it. The check needs only the current time, so it works with no new
camera frame. Task logic still supplies the eligible count.

## Alternatives considered

- **Keep the detection default.** Rejected for now (owner): needs a reliable
  detection signal and extra saved fields.
- **Keep the setting but default to Start.** Rejected: it keeps all the cost of
  the detection path with no user.

## Consequences

A rat placed slowly or sitting idle uses up training time. A detection-based
start can be added later by changing only when `start` is called; that would
need its own design change and ADR. DC07b saves start, limit and end times, not
a clock policy or detection time. No device, firmware, file format or
historical reader changes in DC07a.

## Evidence / links

- [System design §3](../system-design.md#when-the-training-clock-starts).
- `host/tests/test_training_clock.py`.
