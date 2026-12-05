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

Flash `cue-guided-task` with `flash_due.ps1` (ADR-0247), from the repo root,
with the rig GUI and `rig_broker` closed (they hold the serial port):

```
.\firmware\flash_due.ps1 -CompileOnly                 # build only
.\firmware\flash_due.ps1 -Port COM3                   # build + upload
.\firmware\flash_due.ps1 -Port COM3 -InputFile <bin>  # re-flash a saved build
```

It stamps the git commit into the build (`-DFW_GIT_SHA`, reported by the
`VERSION` command; `-dirty` if `firmware/` has uncommitted edits) and keeps every
binary under `firmware/builds/<date>_<sha>/` (git-ignored). Only a build that
has passed a dummy `000` session is a trusted
[rollback binary](../docs/glossary.md#rollback-binary); keep that one outside
the checkout, since deleting a checkout deletes its builds. It uses the
`arduino-cli` bundled with the Arduino IDE, board
`arduino:sam:arduino_due_x_dbg` (**Arduino Due (Programming Port)**, ADR-0065).
After a flash, run a dummy `000` session and check its `VERSION` line.

The other sketches are still uploaded from the Arduino IDE: open the `.ino`,
pick **Arduino Due (Programming Port)** and its serial port, then upload.

## Tests on the PC

`task_core.h` (trial logic) and `line_format.h` (the exact serial lines and the
command reader) are pure, so they are compiled and tested on the PC without
hardware: see [`cue-guided-task/test/README.md`](cue-guided-task/test/README.md)
(`run_tests.bat`, needs `g++`; it uses MSYS2's `C:\msys64\ucrt64\bin` when present).
