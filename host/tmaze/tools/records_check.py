"""
records_check.py - read-only integrity report for the coordinated records (thin shell).

Prints the cross-reference problems the pure ``records_audit`` core detects across
the coordinated records, without changing anything (bug ``#260810_RecordsIntegrity``;
ADR-0097). The fixes are the operator's - this just makes the drift visible:

- animal ids on real sessions that aren't in ``animals.json`` (a typo, or an
  un-listed test session that belongs in ``host/session_ignore.json``);
- sessions whose ``(animal, date)`` has no ``daily_log.csv`` husbandry row;
- ``daily_log.csv`` water-on/off cells holding a volume or free-text note instead
  of a clock time (so the machine-readable ``bottle_water_ml`` never captured it);
- ``bottle_water_ml`` cells that look like the rig's task water typed in by hand
  (counted twice in the daily total; ADR-0208);
- near-zero-duration bundles that look like start/stop churn;
- same-animal sessions starting within a few minutes of each other (a restart),
  sessions whose bundle has no behavioural summary, a bundle's frozen weight
  disagreeing with the daily table, and annotations for sessions with no bundle
  on any recordings root (docs/decisions/0159).

Sessions listed in ``host/session_ignore.json`` are excluded throughout, the same
as the registry build. Findings acknowledged in ``host/records_audit_ack.json``
(via the Records Manager's integrity panel) are dismissed from the active count
and hidden by default (ADR-0105); ``--show-acknowledged`` lists them.

Run (conda env drieu_t_maze; from anywhere):
    python -m tmaze.tools.records_check
    python -m tmaze.tools.records_check --registry PATH   # a custom session_registry.csv
    python -m tmaze.tools.records_check --show-acknowledged  # include dismissed findings
"""

from __future__ import annotations

import argparse
import os
from typing import Dict, List, Optional, Set

from tmaze.core.records import (
    animals,
    daily_log,
    read_commented_csv,
    records_audit,
    records_audit_ack,
    session_annotations,
    session_ignore,
)
from tmaze.core.session import session_registry
from tmaze import paths
from tmaze.paths import phase3_recordings_roots
from tmaze.tools import build_session_registry


def on_disk_session_ids() -> "Optional[Set[str]]":
    """Bundle folder names under the configured recordings roots (ADR-0156),
    for the ghost-annotation check. None when NO bundle was found anywhere -
    that means the roots are unreachable, not that every session vanished, so
    the check is skipped rather than flagging every annotation."""
    roots = [str(p) for p in phase3_recordings_roots()]
    found = {os.path.basename(os.path.normpath(b))
             for b in session_registry.scan_roots(roots)}
    return found or None


def _read_csv_skip_comments(path: str) -> List[Dict[str, str]]:
    """Rows of a ``# schema_version``-prefixed CSV as dicts; [] if absent.

    Shared records reader: only the LEADING ``#`` lines are comments (ADR-0155)."""
    try:
        return read_commented_csv(path).rows
    except (OSError, ValueError):
        return []


def _print_section(section: records_audit.AuditSection,
                   show_acknowledged: bool = False) -> int:
    """Print one report block; return its ACTIVE flagged-item count (0 -> 'none'
    or, when the check was skipped, the skip note). Acknowledged findings are
    dismissed from the active list; their count is noted (and listed under
    ``--show-acknowledged``)."""
    print(f"== {section.title} ==")
    if section.skipped:
        print(f"  ({section.note})")
        return 0
    if not section.items:
        print("  none")
    else:
        for line in section.items:
            print(f"  {line}")
        if section.fix:
            print(f"  Fix: {section.fix}")
    if section.acknowledged_count:
        print(f"  ({section.acknowledged_count} acknowledged, hidden)")
        if show_acknowledged:
            for f in section.acknowledged:
                print(f"    - {f.text}")
    return section.count


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--registry", default=None,
                    help="path to session_registry.csv (default: "
                         "host/data/phase3_recordings[/<experimenter profile>]"
                         "/session_registry.csv)")
    ap.add_argument("--show-acknowledged", action="store_true",
                    help="also list the individual acknowledged (dismissed) "
                         "findings under each section")
    args = ap.parse_args(argv)

    reg_path = args.registry or os.path.join(
        str(paths.registry_output_dir()),
        build_session_registry.REGISTRY_FILENAME)

    registry_rows = _read_csv_skip_comments(reg_path)
    annot_rows = session_annotations.load_rows()
    daily_rows = daily_log.load_rows()
    daily = daily_log.DailyLog(daily_rows)
    registry = animals.load_registry()
    ignore = session_ignore.load_ignored()
    acknowledged = records_audit_ack.load_acked_keys()

    triples = records_audit.session_triples(registry_rows, annot_rows, ignore)
    kept_registry = [r for r in registry_rows
                     if (r.get("session_id") or "").strip() not in ignore]

    print(f"Records integrity check ({len(triples)} sessions, "
          f"registry={reg_path})")
    if not registry_rows:
        print("  (no session_registry.csv - run "
              "`python -m tmaze.tools.build_session_registry` first for the "
              "duration/animal columns; annotation-only checks still run)")

    sections = records_audit.build_report(
        triples, daily_rows, kept_registry, daily, registry, acknowledged,
        annot_rows=annot_rows, on_disk_ids=on_disk_session_ids(),
        ignore=ignore)
    problems = sum(_print_section(s, args.show_acknowledged) for s in sections)
    acked = records_audit.total_acknowledged(sections)

    tail = f" ({acked} acknowledged and hidden)" if acked else ""
    print(f"\n{problems} item(s) flagged{tail}. Nothing was changed "
          "(this is a read-only report).")
    if acked and not args.show_acknowledged:
        print("Re-run with --show-acknowledged to see the dismissed findings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
