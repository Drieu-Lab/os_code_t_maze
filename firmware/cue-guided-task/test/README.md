# Firmware host tests

`task_core.h` (trial logic) and `line_format.h` (serial line builders and the
command reader) have no Arduino dependency, so they compile and run on a PC.
`test_task_core.cpp` exercises the trial state machine and
`test_line_format.cpp` the exact serial lines, without any hardware.

## Run

Linux / macOS:

```
./run_tests.sh
```

Windows (needs g++, e.g. MSYS2; `run_tests.bat` puts `C:\msys64\ucrt64\bin`
first on PATH when it exists, because the conda env's DLLs make g++ fail
silently):

```
run_tests.bat
```

Or directly:

```
g++ -std=c++11 -I.. test_task_core.cpp -o test_task_core
./test_task_core
g++ -std=c++11 -I.. test_line_format.cpp -o test_line_format
./test_line_format
```

Each test prints `ALL TESTS PASSED` and exits 0; a failed `assert` aborts.

## What is covered

- `cueFor()` high/low-tone mapping for both `highToneIsLeft` values.
- Balanced (10L/10R) per-block sequence generation.
- A full correct trial: entry -> cue -> exit -> choice -> reward -> return -> advance.
- Incorrect choice yields no reward.
- Simultaneous left+right choice beams resolve to exactly one choice (double-eval regression).
- `ABORT` ends the session, after which `step()` is a no-op.
- Session timeout and max-trials both end the session.
- Exhaustive check that no `(phase x inputs x command)` combination overflows `FX_CAP`.

`test_line_format.cpp` (ADR-0247):

- Every serial line builder fits its firmware buffer and ends in a newline at the
  largest session clock (`UINT32_MAX` ms), including every core `Log` line.
- The `TONE_OFF` twin at 9,999,999 and 10,000,000 ms (the old 2 h 46 min 40 s bug).
- A line too long for its buffer is dropped whole, never written without its newline.
- `VERSION` still fits with a full 40-character git SHA.
- The command reader discards an over-long line up to its newline, so its tail
  is never run as a command, and the next line still parses.
