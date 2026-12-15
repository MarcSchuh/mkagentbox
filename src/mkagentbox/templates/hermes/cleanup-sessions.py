"""Runs INSIDE the Hermes container (start script: cleanup-sessions).
Usage: python3 cleanup-sessions.py [--dry-run] [--older-than AGE]

Deletes sessions that were opened but never used: no title, no message of
yours, not pinned, no child sessions, and no activity for AGE (default 3h;
30m, 3h, 2d or a bare number of hours). They pile up when Hermes is restarted
and an older session is resumed. state.db is only read here; the deletion
goes through 'hermes sessions delete', which knows about running gateways.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import subprocess
import sys
import time

UNITS = {"m": 60, "h": 3600, "d": 86400}

QUERY = """
SELECT s.id,
       MAX(s.started_at, COALESCE(s.last_activity_at, 0), COALESCE(s.ended_at, 0)) AS last_active
  FROM sessions s
 WHERE COALESCE(TRIM(s.title), '') = ''
   AND COALESCE(s.pinned, 0) = 0
   AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.session_id = s.id AND m.role = 'user')
   AND NOT EXISTS (SELECT 1 FROM sessions c WHERE c.parent_session_id = s.id)
   AND MAX(s.started_at, COALESCE(s.last_activity_at, 0), COALESCE(s.ended_at, 0)) < ?
 ORDER BY last_active
"""


def seconds(age: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([mhd]?)\s*", age)
    if not m:
        raise argparse.ArgumentTypeError(f"not an age: {age!r} (examples: 30m, 3h, 2d)")
    return float(m.group(1)) * UNITS[m.group(2) or "h"]


def ago(epoch: float) -> str:
    hours = (time.time() - epoch) / 3600
    return f"{hours:.0f}h ago" if hours < 48 else f"{hours / 24:.0f}d ago"


def main() -> int:
    p = argparse.ArgumentParser(prog="cleanup-sessions")
    p.add_argument("--dry-run", action="store_true", help="only list what would be deleted")
    p.add_argument("--older-than", type=seconds, default=seconds("3h"), metavar="AGE",
                   help="minimum time since the last activity (default: 3h)")
    args = p.parse_args()

    db = os.path.join(os.environ.get("HERMES_HOME") or "/opt/data", "state.db")
    if not os.path.isfile(db):
        print("No sessions yet.")
        return 0
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
    try:
        rows = con.execute(QUERY, (time.time() - args.older_than,)).fetchall()
    finally:
        con.close()

    if not rows:
        print("No unused sessions without a title.")
        return 0
    print(f"{len(rows)} unused session(s) without a title:")
    for sid, last in rows:
        print(f"  {sid}  (last active {ago(last)})")
    if args.dry_run:
        print("Dry run - nothing deleted.")
        return 0

    failed = 0
    for sid, _ in rows:
        r = subprocess.run(["hermes", "sessions", "delete", sid, "--yes"],  # noqa: S603, S607 - hermes CLI, no shell
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
        if r.returncode != 0:
            failed += 1
            lines = (r.stdout + r.stderr).strip().splitlines()
            print(f"! {sid}: {lines[-1] if lines else 'delete failed'}", file=sys.stderr)
    print(f"Deleted {len(rows) - failed} session(s)." + (f" {failed} failed." if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
