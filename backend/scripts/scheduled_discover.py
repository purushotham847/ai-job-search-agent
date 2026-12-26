"""Lightweight standalone discovery script for Windows Task Scheduler / cron.

Runs without keeping the FastAPI server open: fetches enabled job sources,
deduplicates into SQLite, scores new postings, and takes a fresh DB backup.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.db import backup_sqlite, db_session, init_db, utc_now  # noqa: E402
from app.routers.jobs import run_discovery_job  # noqa: E402


async def main() -> None:
    init_db()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_runs (run_type, status, items_processed, summary, started_at)
            VALUES ('scheduled_discovery', 'running', 0, 'Running scheduled job scan...', ?)
            """,
            (utc_now(),),
        )
        run_id = cur.lastrowid
    await run_discovery_job(run_id)
    backup_path = backup_sqlite()
    print(f"Scheduled discovery complete (run_id={run_id}). Backup saved: {backup_path}")


if __name__ == "__main__":
    asyncio.run(main())
