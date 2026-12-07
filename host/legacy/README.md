# host/legacy/

Old scripts kept for the record. They are **not maintained, not tested, and not
part of the `tmaze` package** (see
[ADR-0256](../../docs/decisions/0256-reward-echoes-and-legacy-folder.md)). Don't
copy their patterns into new code, and don't run them during a session.

| Script | What it was | Replaced by |
|--------|-------------|-------------|
| `led_sync_prototype.py` | Exploratory probe that showed the board LEDs can sync video to the Arduino clock. | `python -m tmaze.tools.sync_fit` (except its camera tick-rate fit, ADR-0181, which has no maintained replacement) |
| `test_sensors_licks.py` | First bring-up monitor; opens COM3 directly, so it can't run alongside the broker. | `python -m tmaze.ui.maze_gui` or the Experiment Control Rig view |

Run them from `host/` with the `drieu_t_maze` env, for example
`python legacy/led_sync_prototype.py <bundle_dir> --out <folder>`. They import
`tmaze`, so the package must be installed (`pip install -e .`).
