# Python environments on the rig PC (exact versions)

Exported from the rig PC (`PBS-CD-GPU1`) on 2026-12-07, so the rig can be rebuilt
on a repaired or new PC (docs/decisions/0258; how to use them:
[`../docs/day0-setup.md`](../docs/day0-setup.md)).

| File | Environment | What runs in it |
| --- | --- | --- |
| `drieu_t_maze.lock.yml` | conda env `drieu_t_maze` | Everything in `PROGRAMS.md` except the two below |
| `dlclivegui.lock.yml` | conda env `dlclivegui` | The live head-tracking helper (`dlc_head.json`) and `export_dlc_live` |
| `DEEPLABCUT.lock.yml` | conda env `DEEPLABCUT` | Offline DeepLabCut (`dlc_offline.json`) |
| `dlc_gpu_venv.freeze.txt` | venv `C:\Users\Celine\venvs\dlc_gpu` | The GPU (CUDA 13.0) torch build `dlc_offline` puts first on the `DEEPLABCUT` env's path (`extra_site_packages`) |

Made with `conda env export -n <env> --no-builds` and, for the venv,
`pip freeze --local`. Then edited by hand in three ways:

- The `prefix:` lines were removed (they named this PC's folders).
- The editable installs `tmaze` and `tmaze-analysis` were removed from
  `drieu_t_maze`. Install `tmaze` with `pip install -e .` from the repo root instead.
- PyTorch's CUDA 13.0 download index was added where a `+cu130` torch build is
  listed.

`../environment.yml` stays the short recipe with minimum versions. These files
are the exact versions that ran. Re-export them after installing or upgrading
a package in any of these environments.
