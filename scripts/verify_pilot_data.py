#!/usr/bin/env python3
"""Offline QA validator for Attune pilot study SQLite databases.

Verifies SQLite integrity, psychometric scale bounds, timestamp monotonicity,
foreign-key / orphan cleanliness, and Slide-7 Stage-1 pilot readiness gates.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from attune.analytics import compute_pilot_readiness  # noqa: E402
from attune.config import DEFAULT_DB_PATH  # noqa: E402
from attune.db import AttuneDB  # noqa: E402


def validate_database(db_path: Path | str, include_demo: bool = True) -> dict:
    db = AttuneDB(db_path)
    errors: list[str] = []
    warnings: list[str] = []
    try:
        diag = db.get_diagnostics()
        if diag["sqlite_integrity"] != "ok":
            errors.append(f"SQLite integrity_check failed: {diag['sqlite_integrity']}")

        sessions = db.list_sessions(include_demo=include_demo, limit=100000)
        session_ids = {s["session_id"] for s in sessions}
        checkins = db.list_checkins(include_demo=include_demo, limit=200000)

        for c in checkins:
            cid = c["checkin_id"]
            if c["session_id"] not in session_ids:
                errors.append(f"Check-in {cid} references unknown session {c['session_id']}")
            if c["attention_raw"] is not None and not (1 <= int(c["attention_raw"]) <= 6):
                errors.append(f"Check-in {cid} has out-of-bounds attention_raw={c['attention_raw']}")
            if c["mental_fatigue_vas"] is not None and not (0.0 <= float(c["mental_fatigue_vas"]) <= 100.0):
                errors.append(f"Check-in {cid} has out-of-bounds mental_fatigue_vas={c['mental_fatigue_vas']}")
            if c["task_difficulty"] is not None and not (1 <= int(c["task_difficulty"]) <= 7):
                errors.append(f"Check-in {cid} has out-of-bounds task_difficulty={c['task_difficulty']}")
            if c["answer_started_ms"] is not None and c["answer_started_ms"] < c["prompt_ms"]:
                errors.append(f"Check-in {cid} answer_started_ms precedes prompt_ms")
            if c["answered_ms"] is not None and c["answer_started_ms"] is not None and c["answered_ms"] < c["answer_started_ms"]:
                errors.append(f"Check-in {cid} answered_ms precedes answer_started_ms")
            if c["status"] == "answering":
                warnings.append(f"Check-in {cid} is still in 'answering' status")

        readiness = compute_pilot_readiness(db, include_demo=include_demo)
        return {
            "ok": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "diagnostics": diag,
            "pilot_readiness": readiness,
        }
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate an Attune pilot study SQLite database.")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to Attune SQLite database")
    parser.add_argument("--exclude-demo", action="store_true", help="Validate real rows only")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    report = validate_database(args.db, include_demo=not args.exclude_demo)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Attune DB QA: {'PASS' if report['ok'] else 'FAIL'} ({args.db})")
        print(f"  SQLite integrity: {report['diagnostics']['sqlite_integrity']} ({report['diagnostics']['db_size_kb']} KB)")
        print(f"  Table counts:     {report['diagnostics']['table_counts']}")
        pr = report["pilot_readiness"]
        print(f"  Readiness gates:  {pr['passed_gates']}/{pr['total_gates']} ({pr['overall_status']})")
        for g in pr["gates"]:
            print(f"    [{g['status'].upper():7s}] {g['title_en']} — {g['detail']}")
        if report["warnings"]:
            print("  Warnings:", report["warnings"])
        if report["errors"]:
            print("  Errors:", report["errors"])
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
