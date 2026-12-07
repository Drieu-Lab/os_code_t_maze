"""
export_dlc_live.py - package a trained DeepLabCut model for the DLC-Live helper.

DLC-Live loads one file holding the model's settings (``pytorch_config.yaml``)
and its weights (the ``snapshot-*.pt`` from training). This writes that file
without touching the shared DeepLabCut project. Run it in the ``dlclivegui``
env (it needs torch + yaml), from host/:

  $env:PYTHONPATH = (Get-Location).Path
  <dlclivegui env>\\python.exe -m tmaze.tools.export_dlc_live

The default training folder is the one ``host/dlc_offline.json`` points at
(the DLC project in ``dlc_config``, its current iteration, the configured
shuffle), so the project location lives in one file (docs/decisions/0258).
The default snapshot is snapshot-best-140, written to host/head_models/dlc/
(git-ignored: ~115 MB). It refuses a config whose body-part links were
pruned: DeepLabCut's evaluate step keeps only some of them, and a pruned model
loses the head in live use. See docs/decisions/0224.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from typing import Optional, Sequence

from tmaze.paths import host_dir

OFFLINE_CONFIG = "dlc_offline.json"
DEFAULT_SNAPSHOT = "snapshot-best-140"


def default_train_dir(offline_config: Optional[str] = None) -> Optional[str]:
    """``<project>/dlc-models-pytorch/iteration-<N>/*shuffle<S>/train`` for the
    project, iteration and shuffle ``dlc_offline.json`` names; None when the
    files can't be read or exactly one folder doesn't match."""
    path = offline_config or str(host_dir() / OFFLINE_CONFIG)
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        dlc_config = raw["dlc_config"]
        shuffle = int(raw.get("shuffle", 1))
        with open(dlc_config, encoding="utf-8") as fh:
            m = re.search(r"^iteration:\s*(\d+)", fh.read(), re.MULTILINE)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not m:
        return None
    found = glob.glob(os.path.join(os.path.dirname(dlc_config), "dlc-models-pytorch",
                                   f"iteration-{m.group(1)}", f"*shuffle{shuffle}",
                                   "train"))
    return found[0] if len(found) == 1 else None


def default_out(train_dir: str, snapshot: str) -> str:
    parts = os.path.normpath(train_dir).split(os.sep)
    iteration = next((p for p in parts if p.startswith("iteration-")), "iteration-x")
    shuffle = next((p.split("shuffle")[-1] for p in parts if "shuffle" in p), "x")
    name = f"{iteration.replace('-', '')}_shuffle{shuffle}_{snapshot}_dlclive.pt"
    return str(host_dir() / "head_models" / "dlc" / name)


def check_edges(cfg: dict) -> None:
    pred = cfg["model"]["heads"]["bodypart"]["predictor"]
    graph, keep = pred.get("graph", []), pred.get("edges_to_keep")
    if keep is not None and len(keep) != len(graph):
        raise ValueError(
            f"the config keeps only {len(keep)} of {len(graph)} body-part links "
            "(DeepLabCut's evaluate step prunes them). Restore edges_to_keep to all "
            "links in pytorch_config.yaml before exporting.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    import torch
    import yaml

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--train-dir", default=None,
                    help="the model's train/ folder (default: the DLC project in "
                         "host/dlc_offline.json, at the project's CURRENT iteration "
                         "and the configured shuffle; pass this to export an older "
                         "iteration)")
    ap.add_argument("--snapshot", default=DEFAULT_SNAPSHOT, help="name without .pt")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    a.train_dir = a.train_dir or default_train_dir()
    if not a.train_dir:
        ap.error("could not find the train/ folder from host/dlc_offline.json "
                 "(is the Z: drive mapped?); pass --train-dir")

    with open(os.path.join(a.train_dir, "pytorch_config.yaml")) as fh:
        cfg = yaml.safe_load(fh)
    check_edges(cfg)
    snap = torch.load(os.path.join(a.train_dir, a.snapshot + ".pt"), map_location="cpu",
                      weights_only=True)
    out = a.out or default_out(a.train_dir, a.snapshot)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    torch.save({"config": cfg, "pose": snap["model"]}, out)
    print(f"wrote {out} ({os.path.getsize(out) / 1e6:.0f} MB; "
          f"{len(cfg['metadata']['bodyparts'])} body parts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
