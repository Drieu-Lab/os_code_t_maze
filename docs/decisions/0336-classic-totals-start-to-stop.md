# ADR 0336: Count the classic reward and lick totals from Start to Stop

- **Status:** Accepted
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; decision by the owner
- **Affects:** `host/tmaze/ui/experiment_control.py` (`SessionTallyGate`,
  `build_reward_panel`, `build_lick_panel`), `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** — (follows 0333 and 0330)

## Context

The classic Rig view's **Reward dispensed** and **Lick counts** panels said
"this session" but reset only on a firmware mode switch or with their Reset
buttons. Since ADR-0333, a **Flush line** of up to 5000 ms between sessions
was added to the reward total. The camera layout's counters (ADR-0330)
already count only from Start to Stop, so the same morning showed two
different totals depending on the layout, and the classic one overstated
the water. Neither total is saved; operators read them. Found by the
integration review of the GUI package.

## Decision

The owner chose to count the classic totals from Start to Stop only:

- They reset when Start opens a recording (detected by the Session panel's
  `start_count()`, as the Solenoid width reset in ADR-0333 is), and count
  pulses and licks only while a session runs.
- After Stop the last session's totals stay until the next Start. A firmware
  mode switch and the panels' Reset buttons still reset them.
- The panel titles say "this session, Start to Stop".

## Alternatives considered

- **Keep counting, and retitle the panel as "since mode switch, includes
  flushes and tests".** Rejected by the owner: the two layouts would still
  disagree.
- **Leave it.** Rejected: a flush could be read as water the rat drank.

## Consequences

- A Solenoid test pulse or a flush between sessions no longer shows in the
  classic totals. Session records are unchanged: deliveries were and are
  recorded by the Session panel (ADR-0084, 0307), not by these panels.
- Both layouts now show the same session totals.

## Evidence / links

- Tests: `tests/test_camera_layout_wiring.py` (`SessionTallyGateTest`).
- Runbook step 3.3; [ADR-0333](0333-setup-line-flush.md).
