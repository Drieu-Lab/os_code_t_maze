"""cpu_policy.py - which logical processors the rig's programs stay off.

The rig PC's CPU logs parity errors on one physical core, logical processors
10/11 (docs/notes/Bugs.md #261018_CpuParityErrors). Every rig program keeps off
them via ``tmaze.io.cpu_affinity``; this is the one place the list lives
(docs/decisions/0240). Pure and stdlib-only so it can be tested headless.
"""

from __future__ import annotations

from typing import Iterable, List

AVOID_CPUS = (10, 11)


def allowed_cpus(n_cpus: int, avoid: Iterable[int] = AVOID_CPUS) -> List[int]:
    """Logical processors ``0..n_cpus-1`` minus ``avoid``.

    Returns every processor when avoiding would leave none, so a machine with
    fewer cores than the list assumes still runs (just unpinned).
    """
    every = list(range(max(1, int(n_cpus or 1))))
    skip = set(avoid)
    kept = [c for c in every if c not in skip]
    return kept or every
