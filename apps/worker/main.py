"""Genesis worker entrypoint — runs the same factory loop outside the API process.

Usage: python -m worker.main --project <id>  (requires GENESIS_DB / DATABASE_URL)
For MVP the worker reuses genesis_api.factory via the API database.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description="Genesis factory worker")
    ap.add_argument("--project", required=True, help="project id to run the factory loop for")
    ap.add_argument("--user", default="worker", help="actor id for audit rows")
    args = ap.parse_args()

    from genesis_api import db as dbmod
    from genesis_api import factory as factorymod

    dbmod.init_db()
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (args.project,)).fetchone()
        if row is None:
            print(f"unknown project {args.project}", file=sys.stderr)
            return 2
        project = dbmod.row_to_dict(row)
        summary = factorymod.run_factory(conn, project, str(project["org_id"]), args.user)
    print(f"worker done: {summary}")
    return 0 if summary.get("gates_pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
