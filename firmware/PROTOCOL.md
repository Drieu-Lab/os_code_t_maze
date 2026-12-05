# Rig serial protocol v11

Both firmware sketches (`cue-guided-task`, `tmaze_test`) and the host tools
(`maze_gui.py`, `lick_tuner.py`, `rig_logger.py`) speak this protocol.

v11 lets the amplitude-modulated noise cue's modulation rate carry up to three
decimals, `CUE_ON,<kind>,2.5,<gain>,AM`, so Phase 3 can use fractional rates from
`phase3.json`. The rate is held in milli-Hz and the echo prints it with trailing
zeros trimmed (`32`, `2.5`, `2.125`), so a whole-Hz echo is identical to v10.
Tones still take whole Hz and are unchanged. see docs/decisions/0222

v10 adds a second cue **stimulus**: white noise whose loudness rises and falls
sinusoidally (sinusoidal amplitude modulation, SAM), as an alternative to a pure
tone. It is **append-only** (`cue-guided-task` only): `CUE_ON,<kind>,<hz>,<gain>,AM`
plays the noise cue, with `<hz>` now meaning the MODULATION rate (the two planned
cues are 2 Hz and 32 Hz; clamped to `[CUE_AM_HZ_MIN, CUE_AM_HZ_MAX]`). The cue
starts silent (the trough of the envelope) and is 100 % modulated. Its echo
appends the stimulus and the noise seed, `CUE,ON,<type>,<hz>,<gain>,AM,<seed>`, so
the exact waveform can be rebuilt offline (see "Notes for analysis"). Every tone
command and tone echo is byte-identical to v9, and a parser that reads only the
first three `CUE` fields sees `ON,<type>,<hz>` either way. Same `TONE_ON` /
`TONE_OFF` TTLs and `CUE,OFF` line as a tone. see docs/decisions/0221

v9 (Reflash A) hardens the serial link and adds firmware-clock provenance, all
**append-only / behavioural** (no existing field changes meaning), so a
type-dispatching parser is unaffected:

- **Non-blocking console writes.** A stalled host TCP client can back-pressure the
  broker's serial reader, fill the Due UART TX ring (128 B), and make a plain
  `CONSOLE.print` BLOCK inside the firmware loop - delaying valves/TTLs. v9 writes
  each hot-path log line only if it fits the TX ring right now, else DROPS the
  whole line (never a half-line) and counts it. A `STATUS` query now also yields a
  trailing `<ms>,TXDROP,<n>` line (the cumulative dropped-line count). Actuation
  (`updateValves`/`updateTTLPulse`) also runs at the top of the loop. Consequence:
  under a saturated link some `S`/`L`/event lines may be absent from the log by
  design; `TXDROP` tells you how many, and physical timing is preserved.
  Since Reflash A1 (ADR-0247, still v11) a line too long for its firmware buffer
  is also dropped whole and counted in `TXDROP`. Before it, such a line was sent
  without its newline and the next line was glued onto it (the `TONE_OFF` twin
  after the session clock passed 2 h 46 min 40 s).
- **TTL serial twins.** Every Open Ephys TTL mark now has a firmware-clock twin
  line `<ms>,TTL,<CHOICE|RETURN|TONE_ON|TONE_OFF>,1`, emitted on the pulse RISING
  edge using the same `millis()` that started the pulse. Offline alignment becomes
  "match `TTL` lines to TTL pulses" instead of inferring onset through beams.
- **`VERSION` command.** `VERSION` -> `<ms>,VERSION,<proto>,<fw_git_sha>,<build>`
  so a bundle records exactly which firmware produced it (`<build>` is the compile
  timestamp; `<fw_git_sha>` is the short commit id `firmware/flash_due.ps1`
  injects at build time, with `-dirty` for uncommitted firmware edits, else
  `unknown`). see docs/decisions/0193, 0247

v8 CORRECTS the body-beam (`S`) and lick (`L`) state polarity. The firmware's
Due-pin read was inverted relative to the physical event - the beams reach the
Due through a NOYIYO opto marked "Normal Low / Actuated High" and the lick pins
idle HIGH and are pulled LOW on contact - so pre-v8 firmware reported `S,<i>,1`
/ `L,<i>,1` for the RESTING state (and pulsed the FSM / Open Ephys TTLs on beam
CLEAR). v8 flips the firmware read so `S,<i>,1` = beam broken and `L,<i>,1` =
tongue contact again, which also fixes the choice/return TTL edge and the boot
state. This is a SEMANTIC change (the field grammar is unchanged), hence the
version bump: a recorded log's `0,PROTO,<n>` line, and the bundle's
`sensor_polarity` flag, tell pre-v8 (inverted) from v8 (corrected) data. Old
logs keep their inverted meaning; the analysis layer branches on the flag. see
docs/decisions/0164

v7 adds a
per-cue playback volume: `CUE_ON,<CHOICE|RETURN>,<hz>` gains an optional trailing
percent, `CUE_ON,<CHOICE|RETURN>,<hz>,<gain>` (0-100 % of full DAC amplitude,
clamped to `[CUE_GAIN_PCT_MIN, CUE_GAIN_PCT_MAX]`; absent == 100 == the v6 level,
so it is append-only and backward compatible). The firmware scales the tone in
its wavetable ISR and echoes the applied gain on the `CUE,ON` line. This lets the
host equalize the HIGH and LOW cues on a speaker whose response is not flat -
attenuating the louder cue - without touching tone identity or timing (see
docs/decisions/0125).

v6 lets
the HOST own the cue tone identity: `CUE_ON,<CHOICE|RETURN>` gains an optional
trailing frequency, `CUE_ON,<CHOICE|RETURN>,<hz>`. Without `<hz>` the firmware
resolves identity as in v5; with it the host supplies the tone directly (clamped
to `[CUE_HZ_MIN, CUE_HZ_MAX]`). This is used by the host-owned Phase 3, where the
firmware trial FSM is off (Free Roam) so `correctArm` is unset and the host is
the sole task authority. v6 also fires the choice / return-arm TTLs autonomously
on their beam edges **in Free Roam**, so those Open Ephys event marks are
preserved while the FSM (which fires them in Full task) is inactive (see
docs/decisions/0046).

v5 adds the host-driven positional audio cue: the commands `CUE_ON,<CHOICE|RETURN>`,
`CUE_OFF`, and the cue-source flag `CUE,VISION` / `CUE,BEAM`, plus a firmware
`CUE` log line (`CUE,ON,<type>,<freq>` / `CUE,OFF`). The HOST decides tone
ON/OFF from the rat's tracked position; the firmware synthesizes the tone and
fires the `TONE_ON`/`TONE_OFF` TTLs. Under `CUE,VISION` the firmware suppresses
its beam-driven `CueRunning` auto-tone so only one thing drives the DAC; `BEAM`
(the default) keeps the v4 behavior (see docs/decisions/0044).

v4 adds a trailing pulse-duration field (`<dur_ms>`) to the `cue-guided-task`
reward/solenoid lines (`REWARD,CENTER,<dur_ms>`, `REWARD,<port>,MANUAL,<dur_ms>`,
`SOL,<port>,<sol>,<dur_ms>`) so the host can map each pulse to a calibrated
dispensed volume (see docs/decisions/0019). The field is appended, so a
type-dispatching parser that ignores trailing fields it does not need is
unaffected; only consumers that want the volume read it.

v3 added training modes (the `MODE` command and the `0,MODE,<name>` line),
manual-reward logging (`REWARD,<port>,MANUAL`), and the end-of-session
`SESSION_SUMMARY` line (see docs/decisions/0009); plus full manual solenoid
control in `cue-guided-task` (`R<port><sol>[,<ms>]` -> `SOL` ack) and an
automatic central-well rinse/drain at trial start (docs/decisions/0010).

## Line format

Every line emitted by the firmware is newline-terminated ASCII:

```
<ms>,<TYPE>,<payload...>
```

- `<ms>` is an unsigned integer: milliseconds since the session clock started
  (startup/handshake lines use `0`).
- `<TYPE>` is an uppercase token matching `[A-Z_]+`.
- `<payload...>` is zero or more comma-separated fields whose meaning depends on
  `<TYPE>` (see tables below).

Every line validates against this regex:

```
^(\d+),([A-Z_]+)(,.*)?$
```

A parser dispatches on `<TYPE>` (field 1) and then applies the per-type field
layout. The format is intentionally not a single fixed-width table, but the
`ms,TYPE` prefix is uniform across all lines.

## Startup handshake (cue-guided-task)

Emitted at boot, in order, before the session begins:

| Line | Meaning |
|------|---------|
| `0,PROTO,11` | protocol version (assert this on the client) |
| `0,ANIMAL,<id>` | configured animal id |

The firmware then starts in its default **training mode** (Free Roam unless
`DEFAULT_MODE` is changed) and emits the per-mode session block below. The same
block is re-emitted whenever the mode is switched at runtime via `MODE,...`, so a
log can contain several of them.

**Free Roam** (no trials): just a mode marker.

| Line | Meaning |
|------|---------|
| `0,MODE,FREEROAM` | session is in Free Roam (no cues/trials; reward is manual) |

**Full task** _(DEPRECATED — scheduled for removal at the next reflash, see
[`docs/future-work.md` FW-0068](../docs/future-work.md#fw-0068-remove-the-deprecated-firmware-full-task))_:
the firmware's own trial FSM. **Unused since the vision-driven, host-owned Phase 3
(ADR-0046)**, which runs the task over Free Roam and only actuates via the
firmware; the Full-task FSM is not maintained and its beam-driven trial edges are
polarity-sensitive (they depend on the S/L convention corrected in ADR-0164). Do
not build new work on it. The trial sequence is generated, dumped, then the mode
marker.

| Line | Meaning |
|------|---------|
| `0,SEED,<v>` | PRNG seed used to build the trial sequence (session is reproducible from it) |
| `0,SEQ_START,<total>` | trial-sequence dump begins; `<total>` trials follow |
| `0,SEQ,<n>,LEFT\|RIGHT` | planned correct side for trial `<n>` (1-based) |
| `0,SEQ_END` | trial-sequence dump ends |
| `0,MODE,FULLTASK` | session is in the Full cued task |

## Events emitted by cue-guided-task

| TYPE | Payload | Meaning |
|------|---------|---------|
| `TRIAL` | `<index>,LEFT\|RIGHT` | trial `<index>` (1-based) started; correct side |
| `S` | `<i>,<state>` | body-beam `i` edge. **v8 (this firmware): `state` 1 = beam broken (rat crossing), 0 = beam clear (resting).** PRE-v8 firmware (`0,PROTO,7` and earlier) emitted the INVERTED meaning (`1` = resting, `0` = the 50–400 ms crossing, confirmed on recorded logs 2026-09-08 and by a rig hand check 2026-09-14; `docs/design/cross-stream-sync-design.md` §3.7). Read the log's `0,PROTO,<n>` line / the bundle `sensor_polarity` flag to pick the convention. Corrected under `docs/decisions/0164` (was `docs/future-work.md` FW-0058). |
| `L` | `<i>,<state>` | lick `i` edge. **v8: `state` 1 = tongue contact (lick), 0 = idle.** PRE-v8 firmware emitted the INVERTED meaning (`1` = idle, `0` = the brief ≤0.3 s contact, median 92 ms). Same polarity story and provenance as `S`; see `docs/decisions/0164`. |
| `MODE` | `FREEROAM\|FULLTASK` | training mode entered (at boot or on a `MODE` command) |
| `CHOICE` | `LEFT\|RIGHT` | arm chosen |
| `OUTCOME` | `CORRECT\|INCORRECT` | choice correctness |
| `REWARD` | `CENTER,<dur_ms>` | automatic reward valve pulsed on a correct choice (central port; see ADR-0007). `<dur_ms>` is the valve-open time (`REWARD_PULSE_MS`); the host maps it to a calibrated dispensed volume (see ADR-0019). |
| `REWARD` | `<port>,MANUAL,<dur_ms>` | manual reward-spout fire (`R<port>` / `R<port>1`): the experimenter delivered reward at `port` (0=left,1=right,2=center) for `<dur_ms>` ms. The Free Roam reward path; emitted alongside the `SOL` ack. |
| `SOL` | `<port>,<sol>,<dur_ms>` | a solenoid was pulsed for `<dur_ms>` ms: a manual `R<port><sol>` fire, or the automatic well-clean (`SOL,2,4,<rinse_ms>` rinse then `SOL,2,3,<drain_ms>` drain) at trial start. Drives the Rig-view marker flash. |
| `RETURN_ARM` | `ENTRY` | return-arm beam entered; trial advances |
| `CUE` | `ON,<CHOICE\|RETURN>,<freq_hz>[,<gain_pct>]` | a host-driven cue tone started (v5): `<type>` is the cue, `<freq_hz>` the tone actually played (CHOICE = the trial's `correctArm` mapping; RETURN = a random hi/lo). v7 appends `<gain_pct>`, the volume applied (0-100 % of full amplitude; 100 when none was sent). Emitted only on a real onset, not a no-op. The `TONE_ON` TTL marks the acoustic onset. A parser that only reads the first three fields is unaffected by the appended gain. see docs/decisions/0044, docs/decisions/0125 |
| `CUE` | `ON,<CHOICE\|RETURN>,<rate_hz>,<gain_pct>,AM,<seed>` | (v10) a host-driven amplitude-modulated white-noise cue started: `<rate_hz>` is the modulation rate actually played (after clamping; from v11 it may carry up to 3 decimals, trailing zeros trimmed, e.g. `2.5`), `<gain_pct>` the volume, `<seed>` the unsigned 32-bit noise-generator seed for this presentation (fresh each time). The first three fields read as for a tone. see docs/decisions/0221 |
| `CUE` | `OFF` | a host-driven cue tone stopped (v5). Emitted only when a tone was actually playing. The `TONE_OFF` TTL marks the acoustic offset. |
| `SESSION_SUMMARY` | `<trials>,<correct>,<incorrect>` | emitted before `SESSION_COMPLETE` for a Full task session |
| `STATUS` | `<count>,<index>,<active>` | reply to `STATUS` command |
| `TXDROP` | `<n>` | (v9) emitted right after a `STATUS` reply: cumulative count of hot-path log lines DROPPED because the UART TX ring was full (non-blocking-write guard). A rising `<n>` means the host link is not draining fast enough and some `S`/`L`/event lines were skipped to keep actuation on time. Since Reflash A1 it also counts lines too long for their firmware buffer (dropped whole, never sent without a newline). see docs/decisions/0193, 0247 |
| `TTL` | `<CHOICE\|RETURN\|TONE_ON\|TONE_OFF>,1` | (v9) firmware-clock TWIN of an Open Ephys TTL mark, emitted on the pulse RISING edge (the `1` is the rising edge; there is no falling-edge line). Shares the `millis()` used to start the pulse, so the line's `<ms>` equals the TTL onset. `CHOICE`/`RETURN` fire on the choice / return-arm beam edges (FSM in Full task, autonomously in Free Roam); `TONE_ON`/`TONE_OFF` fire with the tone TTLs on cue start/stop. see docs/decisions/0193 |
| `VERSION` | `<proto>,<fw_git_sha>,<build>` | (v9) reply to the `VERSION` command: firmware serial protocol version, the git short SHA injected by `firmware/flash_due.ps1` (`unknown` for an IDE build; ADR-0247), and the compile timestamp (`__DATE__ __TIME__`, contains spaces but no commas). Recorded in the bundle provenance. see docs/decisions/0193 |
| `PONG` | (none) | reply to `PING` |
| `SESSION_COMPLETE` | (none) | session ended (max trials, timeout, or abort) |
| `FX_OVERFLOW` | (none) | diagnostic: per-tick effect buffer saturated (should never occur) |

When `AUTO_DRAIN_ON_TRIAL` is set, every `TRIAL` after the first is immediately
followed by `SOL,2,4,<rinse_ms>` (rinse) and `SOL,2,3,<drain_ms>` (drain) on the
central well; the drain energizes after the rinse finishes (non-blocking).
see docs/decisions/0010

TTL pulses to Open Ephys (choice, return-arm, tone on/off) are hardware
signals; as of v9 each also has a serial `TTL` twin line (above) sharing the
pulse's `millis()`. In Full task the choice / return-arm TTLs fire from the
trial FSM; in Free Roam (v6) they fire autonomously on the choice / return beam
edges so the host-owned Phase 3 keeps those event marks while the FSM is off
(see docs/decisions/0046). The `TONE_ON`/`TONE_OFF` TTLs fire whenever the tone
starts/stops - via `CUE_ON`/`CUE_OFF` under `CUE,VISION`, but ALSO from the
firmware's own beam-driven auto-tone under `CUE,BEAM` (so they do NOT "always
follow `CUE_ON`/`CUE_OFF`"; that earlier claim was wrong).

**Debounce lag on `S`/`L`.** A beam/lick edge is reported only after the raw
level holds for `SENSOR_DEBOUNCE_MS` (5 ms), and the check runs once per loop
pass, so the `<ms>` on an `S`/`L` line trails the true physical edge by ~5 ms
plus up to one loop iteration. The `TTL` twins (choice/return) are driven from
the same debounced beam edge, so they carry the same offset; correct for it
offline if sub-5-ms alignment matters.

## Events emitted by tmaze_test

| TYPE | Payload | Meaning |
|------|---------|---------|
| `PROTO` | `2` | protocol version |
| `READY` | (none) | setup finished |
| `S` | `<i>,<state>` | body-sensor edge |
| `L` | `<i>,<state>` | lick edge |
| `SOL` | `<port>,<sol>` | solenoid pulsed (ack of an `R` command) |

## Commands accepted (host -> firmware)

Commands are newline-terminated and are NOT part of the `ms,TYPE` line schema.

| Command | Target | Meaning |
|---------|--------|---------|
| `ABORT` / `STOP` | cue-guided-task | end the session now |
| `MODE,FREE` / `MODE,FULL` | cue-guided-task | switch training mode and (re)start the session (Free Roam / Full task). **`MODE,FULL` is DEPRECATED** (the Full-task FSM is unused since host-owned Phase 3, ADR-0046; scheduled for removal, FW-0068). Real sessions run in Free Roam with the host driving Phase 3. |
| `R<port><sol>[,<ms>]` | cue-guided-task, tmaze_test | pulse solenoid `[port][sol]` (port 0=left,1=right,2=center; sol 0-2 reward, 3 drain, 4 rinse); optional `<ms>` overrides `REWARD_PULSE_MS` (clamped <=5000). Both sketches ack with `SOL,<port>,<sol>` (`cue-guided-task` appends the pulse `<dur_ms>`: `SOL,<port>,<sol>,<dur_ms>`; `tmaze_test` does not). In `cue-guided-task` the pulse is non-blocking, works in any mode (independent of an active session), and a reward-spout fire (`<sol>` omitted or `=1`) also logs `REWARD,<port>,MANUAL,<dur_ms>`. A bare `R<port>` fires that port's reward spout. |
| `PING` | cue-guided-task | -> `PONG`. Answered in ANY session state, including after a session has completed, so the broker's liveness probe keeps working post-session (see docs/decisions/0123). |
| `STATUS` | cue-guided-task | -> `STATUS,<count>,<index>,<active>` followed by `<ms>,TXDROP,<n>` (v9, the dropped-line count). Answered in any session state; after completion `<active>` reports `0` (see docs/decisions/0123). |
| `VERSION` | cue-guided-task | (v9) -> `<ms>,VERSION,<proto>,<fw_git_sha>,<build>`. Firmware build identity for the bundle provenance; answered in any session state. The host sends it at session start (right after `PING`). see docs/decisions/0193 |
| `CUE_ON,CHOICE[,<hz>[,<gain>]]` / `CUE_ON,RETURN[,<hz>[,<gain>]]` | cue-guided-task | start the host-driven cue tone. Without `<hz>` (v5) the frequency is chosen in firmware: `CHOICE` from the current trial's `correctArm` (`cueFor`), `RETURN` a random hi/lo from the session PRNG. With an explicit `<hz>` (v6) the host supplies identity directly, clamped to `[CUE_HZ_MIN, CUE_HZ_MAX]` - used by the host-owned Phase 3 (Free Roam, no firmware trial), see docs/decisions/0046. A trailing `<gain>` (v7) sets the playback volume as a percent 0-100 of full amplitude (clamped to `[CUE_GAIN_PCT_MIN, CUE_GAIN_PCT_MAX]`; absent == 100), applied by scaling the wavetable in the ISR - used to equalize HIGH/LOW on a non-flat speaker, see docs/decisions/0125. Session-independent (works in any mode; in Free Roam `CHOICE` without `<hz>` falls back to the low tone). Fires the `TONE_ON` TTL and emits `CUE,ON,<type>,<freq>,<gain>` (the tone actually played). No-op if a tone is already playing. see docs/decisions/0044 |
| `CUE_ON,CHOICE,<hz>,<gain>,AM` / `CUE_ON,RETURN,<hz>,<gain>,AM` | cue-guided-task | (v10) start an amplitude-modulated white-noise cue instead of a tone. `<hz>` is the modulation rate, clamped to `[CUE_AM_HZ_MIN, CUE_AM_HZ_MAX]` (1-128), whole Hz or (v11) up to 3 decimals such as `2.5`; `<hz>` and `<gain>` are both required (a bare `CUE_ON,<kind>,,,AM` is ignored). Starts silent, 100 % modulated, fresh noise each time. Fires the `TONE_ON` TTL and emits `CUE,ON,<type>,<hz>,<gain>,AM,<seed>`; stop it with `CUE_OFF`. No-op if a cue is already playing. see docs/decisions/0221 |
| `CUE_OFF` | cue-guided-task | stop the host-driven cue tone (v5). Fires the `TONE_OFF` TTL and emits `CUE,OFF`. No-op if no tone is playing. |
| `CUE,VISION` / `CUE,BEAM` | cue-guided-task | select the cue source (v5). `VISION`: the host drives the tone via `CUE_ON`/`CUE_OFF` and the firmware suppresses its `CueRunning` beam auto-tone (single DAC authority). `BEAM` (default): the v4 beam-driven auto-tone. All other trial FSM / scoring / reward / TTL behavior is unchanged. |

## Notes for analysis

- The `SEED` line plus the threaded PRNG make a Full task session's trial
  sequence reconstructable offline.
- `MODE` lines segment a recording into sessions; the firmware `ms` clock resets
  at each one. `rig_logger.py` prepends a host wall-clock column to every line,
  which is what anchors events on an absolute timeline across mode switches.
- `read_csv` will not work directly (rows are ragged); parse line-by-line,
  dispatch on the `TYPE` token, then apply the per-type layout above.
- An amplitude-modulated noise cue (v10) is rebuilt sample by sample from its
  `CUE,ON,...,AM,<seed>` echo, at `DAC_SAMPLE_RATE` (80 kHz) from the `TONE_ON`
  onset, all arithmetic 32-bit with arithmetic right shifts:
  `inc = floor(rate_mHz * 2^32 / (1000 * 80000))` (`rate_mHz` = the echoed rate
  x 1000), `acc = 0`, `x = seed`; then per sample
  `acc += inc`; `x ^= x << 13; x ^= x >> 17; x ^= x << 5` (xorshift32);
  `noise = ((x >> 20) - 2048) * 2000 >> 11`;
  `env = round(256 * (1 - cos(2*pi*(acc >> 24) / 256)) / 2)`;
  `dac = 2048 + ((noise * env >> 8) * gainQ8 >> 8)` with
  `gainQ8 = (gain_pct * 256 + 50) // 100`. The cue ends at the `TONE_OFF` TTL.
