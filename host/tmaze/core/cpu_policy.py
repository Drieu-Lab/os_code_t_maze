"""cpu_policy.py - which logical processors the rig's programs stay off.

The rig PC's CPU logs parity errors on one physical core, logical processors
10/11 (docs/notes/Bugs.md #261018_CpuParityErrors). Every rig program keeps off
them via ``tmaze.io.cpu_affinity``; this is the one place the list lives
(docs/decisions/0240). Another PC (or this one after a CPU replacement) sets
its own list as ``avoid_cpus`` in the git-ignored ``host/machine_local.json``
(docs/decisions/0258). Stdlib only, no hardware or window code; it reads that
small file through ``machine_config``, and tests point it at a temporary one.
"""

from __future__ import annotations

from typing import Iterable, List, Tuple

from tmaze.core import machine_config

# The default when machine_local.json has no list: a fresh checkout on the rig
# PC stays protected without anyone remembering a step (docs/decisions/0258).
AVOID_CPUS = (10, 11)


def avoid_cpus() -> Tuple[int, ...]:
    """This machine's list: ``avoid_cpus`` from ``machine_local.json`` when
    set (``[]`` = avoid none), else :data:`AVOID_CPUS`."""
    local = machine_config.load_local().get(machine_config.AVOID_CPUS)
    return AVOID_CPUS if local is None else tuple(local)


def allowed_cpus(n_cpus: int, avoid: Iterable[int] = AVOID_CPUS) -> List[int]:
    """Logical processors ``0..n_cpus-1`` minus ``avoid`` (callers pass
    :func:`avoid_cpus` for this machine's list).

    Returns every processor when avoiding would leave none, so a machine with
    fewer cores than the list assumes still runs (just unpinned).
    """
    every = list(range(max(1, int(n_cpus or 1))))
    skip = set(avoid)
    kept = [c for c in every if c not in skip]
    return kept or every
