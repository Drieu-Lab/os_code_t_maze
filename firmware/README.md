# firmware - Arduino sketches

Sketches that run on the Arduino Due. Each sketch lives in its own folder named
to match the `.ino` file, as the Arduino IDE requires. The serial line contract
shared with the host (currently protocol v11) is in [`PROTOCOL.md`](PROTOCOL.md).

- `cue-guided-task/` - the behavioral task firmware (auditory-cue T-maze).
  `sound.h` plays the cues from the DAC: a constant tone, or amplitude-modulated
  (AM) noise (`CUE_ON,<kind>,<rate>,<gain>,AM`). It emits trial, sensor and
  reward events over Serial and TTL pulses to Open Ephys. Real sessions run in
  **Free Roam** with the task owned by the host (vision-driven Phase 3,
  ADR-0046); the firmware's own **Full-task** FSM (`MODE,FULL`) is
  **deprecated** and scheduled for removal at the next reflash (see
  `PROTOCOL.md` and future-work FW-0068). `task_core.h` holds the pure trial
  logic.
- `tests/tmaze_test/` - hardware bring-up / diagnostic sketch. Reports body- and
  lick-sensor edges over Serial and accepts simple `R<port><sol>` commands to
  pulse solenoids.
- `tests/sound_test/` - cue-engine bench tests. `due_am_noise_test/` loops a
  tone and AM noise through the real `sound.h` and prints its CPU load per cue
  (ADR-0221); `due_sound_test/` (440 Hz sine from the Due DAC) and
  `uno_sound_test.ino` (an Uno `tone()` check) are early speaker/amplifier
  checks.

## Pin map and the `rig_config.h` links

The pin map and tunables live in one file, `common/rig_config.h`; the host reads
it too (ADR-0021). Each sketch folder holds a `rig_config.h` that is a
**symbolic link** (a file that points to another file) to
`common/rig_config.h`, because the Arduino IDE only compiles files inside the
sketch folder.

On a fresh clone the links only work if git creates them as real links. On
Windows, turn on Developer Mode (or run git as administrator) and clone with
`git clone -c core.symlinks=true <url>`; otherwise each link arrives as a
one-line text file and the sketch fails to compile. Check with
`Get-Item firmware\cue-guided-task\rig_config.h | Select LinkType`, which should
print `SymbolicLink`.

## Upload

Open the desired `.ino` in the Arduino IDE, select the board entry **Arduino Due
(Programming Port)** and its serial port, then upload (ADR-0065).

## Tests on the PC

`task_core.h` is pure, so its trial logic is compiled and tested on the PC
without hardware: see
[`cue-guided-task/test/README.md`](cue-guided-task/test/README.md)
(`run_tests.bat`, needs `g++` on PATH).
