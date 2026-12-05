# ADR 0247: Drop serial lines that don't fit instead of cutting off their newline, read one command per pass, and flash with a script that stamps the commit

- **Status:** Accepted
- **Date:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `firmware/cue-guided-task/cue-guided-task.ino` (`writeLineOrDrop`,
  `printSL`, `printLog`, `logTTL`, `handleVersion`, `handleManualSolenoid`,
  `handleCueOff`, `drainSerial`, the well-clean `SOL` lines and the `TXDROP`
  line), new `firmware/cue-guided-task/line_format.h`, new
  `firmware/cue-guided-task/test/test_line_format.cpp`, new
  `firmware/flash_due.ps1`, `firmware/common/rig_config.h` (comment only),
  `firmware/PROTOCOL.md`, `.gitignore`
- **Supersedes / Superseded by:** — (refines the non-blocking write rule of ADR-0193 R2)

## Context

Every firmware serial line starts with the [session clock](../glossary.md#session-clock)
in milliseconds. It is a 32-bit `millis()` value, so it can reach 10 digits
(4,294,967,295 ms, about 49.7 days). Each line is first built into a fixed-size
text buffer with `snprintf`, then `writeLineOrDrop` sends it if it fits the
UART transmit buffer (ADR-0193).

Review finding `[A-03]`: `logTTL` used a 24-byte buffer. `"<ms>,TTL,TONE_OFF,1\n"`
needs 16 characters plus the digits, so only 7 digits fit: up to 9,999,999 ms,
2 h 46 min 40 s. Past that `snprintf` cut the line short, and `writeLineOrDrop`
deliberately wrote the shortened prefix. The prefix had no newline, so the next
line was glued onto it (`10093348,TTL,TONE_OFF,110093420,S,5,1`). The host can't
parse the glued line, so both the `TONE_OFF` twin and the next event (usually a
beam edge) were lost from `serial_<id>.csv`, the GUI and offline sync. The
session clock is never restarted between rats. A read-only scan on 2026-12-05
found this in five Cohort 1 bundles (all rat 600, the last rat of the day, 249
glued lines). The interim guard was pressing Free Roam before each rat.

An audit of every caller of `writeLineOrDrop` at a 10-digit clock found a second
too-small buffer: the `TXDROP` line (24 bytes; `"<ms>,TXDROP,<n>\n"` overflows
once the clock and the drop count are both large). Everything else fits; the
general `printLog` line is tightest, at 63 of 64 bytes for `SESSION_SUMMARY`
with three 11-character numbers.

Review finding `[A-22]` (firmware part) found two bugs in how the Due reads host
commands in `drainSerial()`:

- On a line longer than the 32-byte buffer it reset the buffer and kept
  reading, so the tail of the line was parsed as a fresh command.
- It drained every waiting byte and kept only the *last* core command. If two
  arrived in one loop pass (for example `MODE,FREE` and then the broker's
  `PING`), the first was silently lost.

Review finding `[A-19]` (firmware part): `FW_GIT_SHA` was `"unknown"` unless
someone pasted the commit into `rig_config.h` before flashing, so bundles did
not record which firmware ran. `[A-21]`: none of the `.ino` code was tested.

## Decision

1. **A line that doesn't fit its buffer is dropped whole and counted.** The new
   pure `lineBytesToWrite(n, cap)` returns `-1` when `snprintf` reports
   `n >= cap`, and `writeLineOrDrop` then adds 1 to `txDropped` (reported as
   `TXDROP`) instead of writing a prefix. A half line is never sent. This is the
   same rule ADR-0193 already applied to a full transmit buffer.
2. **Buffers sized for a 10-digit clock**, as named constants in
   `line_format.h`: `TTL_LINE_CAP` 24 -> 40 and `TXDROP_LINE_CAP` 24 -> 40.
   `VERSION_LINE_CAP` 64 -> 96, so a full 40-character SHA still fits; without
   this, rule 1 would drop the whole `VERSION` line if a long SHA were ever
   injected. The other buffers keep their sizes.
3. **The line builders move into `line_format.h`** (no Arduino dependency), so
   the exact bytes are tested on the PC with `g++` (`test_line_format.cpp`): every
   builder at `UINT32_MAX`, the `TONE_OFF` 7 -> 8 digit boundary, every core
   `Log` line, the drop rule, and a 40-character SHA. The `CUE,ON` lines stay in
   the `.ino` (their 72-byte buffer has a wide margin) and are out of scope.
4. **Command reader:** a `CmdLine` accumulator in `line_format.h` discards an
   over-long line up to its newline. `drainSerial()` returns as soon as it parses
   one core command; later bytes stay in the Due's receive buffer for the next
   loop pass, microseconds later. Shell-handled commands (`R…`, `CUE_ON`, …) are
   still handled as they arrive.
5. **`firmware/flash_due.ps1`** builds with `arduino-cli` (bundled with the
   Arduino IDE; board `arduino:sam:arduino_due_x_dbg`, ADR-0065):
   - It passes `-DFW_GIT_SHA="<7-char short SHA>"`, plus `-dirty` when
     `firmware/` has uncommitted edits, so no tracked file is edited.
   - It checks the id actually landed in the binary.
   - It keeps every build under git-ignored `firmware/builds/<date>_<sha>/` with
     a README holding its SHA-256 and the re-flash command; `-InputFile`
     re-flashes any saved build. A build becomes a trusted
     [rollback binary](../glossary.md#rollback-binary) only after a dummy `000`
     session has run on it, so the script names the most recent other build
     without calling it the rollback.
   - It refuses to upload while the rig GUI or `rig_broker` is running.

No message format changes, so `PROTO_VERSION` stays 11 and old and new host code
both work with this firmware.

## Alternatives considered

- **Only enlarge `logTTL`'s buffer.** Fixes today's line but leaves the "write a
  newline-less prefix" behaviour waiting for the next undersized buffer; the
  `TXDROP` line was already one.
- **On truncation, overwrite the last byte with `\n`.** Keeps a line, but a
  corrupt one (wrong last field) that the host might parse as valid. Dropping and
  counting is honest, and `TXDROP` already means "lines you didn't get".
- **A separate truncation counter / new serial line.** More precise, but a
  protocol change; this package was meant to be flashable under the current host.
- **A small command queue in `drainSerial()`.** Works, but more code than leaving
  the bytes in the receive buffer, which is already a queue.
- **Keep pasting the SHA into `rig_config.h`.** Edits a tracked file at every
  flash and is easy to forget, which is why most bundles say `unknown`.
- **Builds outside the repo.** Survives deleting a worktree, but is one more
  path to configure; `-OutDir` covers it (owner choice 2026-12-05).

## Consequences

- Sessions longer than 2 h 46 min keep every `TONE_OFF` twin and the event after
  it. The "press Free Roam before each rat" rule ends only once this is flashed
  and its dummy `000` session passes at Gate 1a, and applies again whenever the
  Due is rolled back to `8e7651b` (bug `#261205_ToneOffGluedLines` stays open
  until then).
- A line dropped for length now shows only as a rise in `TXDROP`, which the host
  sees only after a `STATUS` query and does not surface to the operator. Showing
  it is added to WP-3B2 (visible errors). With the buffers in rule 2 no current
  line can be dropped for length; the tests pin that down.
- A second core command in one pass is handled one loop pass later (microseconds).
- The five damaged Cohort 1 bundles are not changed; FW-0092 describes the
  offline repair.
- A bare Arduino IDE build still works and reports `unknown`.
- The firmware tests need MSYS2's `g++`; `run_tests.bat` puts
  `C:\msys64\ucrt64\bin` first on PATH, because after `host\dev_preflight.ps1`
  the conda env's DLLs make `cc1plus` fail without a message.

## Evidence / links

- Review findings `[A-03]`, `[A-19]`, `[A-21]`, `[A-22]`
  (`tmaze_handover_review/review_master.md`); handover plan WP-3A1 / Reflash A1.
- Bug `#261205_ToneOffGluedLines` (the five bundles and the 249 glued lines).
- Compile-only check through the new script on 2026-12-05: sketch 53,884 bytes
  (was 53,836), commit id found in the binary.
- Rollback binary from `8e7651b` built at Bench Gate 0
  (`_dev_scratch\firmware_builds\rollback_8e7651b_proto11`); trust test and the
  A1 flash happen at Switchover Gate 1a.
