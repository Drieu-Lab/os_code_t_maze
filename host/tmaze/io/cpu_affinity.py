"""cpu_affinity.py - keep a process off the rig PC's faulty logical processors.

Each rig program calls ``pin_off_avoided()`` as it starts, so it is pinned
however it was launched (``start_rig.bat`` or by hand); the threads it starts,
including the video encoder's, inherit the setting. The list comes from
``tmaze.core.cpu_policy`` (docs/decisions/0240, 0258). Pinning is a
precaution: it never raises and never stops a program from starting.
"""

from __future__ import annotations

import sys
from typing import Iterable, List, Optional

from tmaze.core.cpu_policy import allowed_cpus, avoid_cpus


def pin_off_avoided(pid: Optional[int] = None,
                    avoid: Optional[Iterable[int]] = None,
                    label: str = "",
                    psutil_module=None) -> Optional[List[int]]:
    """Restrict process ``pid`` (default: this one) to every CPU except ``avoid``
    (default: this machine's list, :func:`~tmaze.core.cpu_policy.avoid_cpus`).

    Returns the CPU list applied, or None if pinning was not possible.
    ``psutil_module`` is for tests.
    """
    try:
        if avoid is None:
            avoid = avoid_cpus()
        psutil = psutil_module
        if psutil is None:
            import psutil  # type: ignore
        proc = psutil.Process(pid)
        cpus = allowed_cpus(psutil.cpu_count() or 1, avoid)
        proc.cpu_affinity(cpus)
        return cpus
    except Exception as e:
        print(f"[cpu_affinity] {label or 'process'} not pinned: "
              f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None
