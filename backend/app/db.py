from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    full_name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    headline TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    linkedin_url TEXT NOT NULL DEFAULT '',
    github_url TEXT NOT NULL DEFAULT '',
    portfolio_url TEXT NOT NULL DEFAULT '',
    target_roles TEXT NOT NULL DEFAULT '',
    target_locations TEXT NOT NULL DEFAULT '',
    skills_json TEXT NOT NULL DEFAULT '[]',
    master_resume_text TEXT NOT NULL DEFAULT '',
    master_resume_path TEXT NOT NULL DEFAULT '',
    master_resume_filename TEXT NOT NULL DEFAULT '',
    preferences_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_bank (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_key TEXT NOT NULL UNIQUE,
    question_text TEXT NOT NULL,
    answer_text TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    identifier TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fetched_at TEXT,
    last_status TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(source_type, identifier)
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    work_mode TEXT NOT NULL DEFAULT 'unknown',
    source TEXT NOT NULL DEFAULT 'manual',
    source_url TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    match_score INTEGER,
    match_summary TEXT NOT NULL DEFAULT '',
    matched_skills_json TEXT NOT NULL DEFAULT '[]',
    missing_skills_json TEXT NOT NULL DEFAULT '[]',
    scoring_mode TEXT NOT NULL DEFAULT '',
    location_tier INTEGER NOT NULL DEFAULT 2,
    location_reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(match_score DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_tier ON jobs(location_tier ASC, match_score DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_discovered ON jobs(discovered_at DESC);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'saved',
    resume_version INTEGER NOT NULL DEFAULT 0,
    resume_path TEXT NOT NULL DEFAULT '',
    cover_letter_path TEXT NOT NULL DEFAULT '',
    tailored_summary TEXT NOT NULL DEFAULT '',
    tailored_bullets_json TEXT NOT NULL DEFAULT '[]',
    cover_letter_text TEXT NOT NULL DEFAULT '',
    grounding_warnings_json TEXT NOT NULL DEFAULT '[]',
    confirmation_ref TEXT NOT NULL DEFAULT '',
    evidence_path TEXT NOT NULL DEFAULT '',
    applied_at TEXT,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_updated ON applications(updated_at DESC);

CREATE TABLE IF NOT EXISTS application_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    answer_text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_answers_app ON application_answers(application_id);

CREATE TABLE IF NOT EXISTS status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    old_status TEXT NOT NULL DEFAULT '',
    new_status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    changed_at TEXT NOT NULL,
    FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_history_app ON status_history(application_id, changed_at DESC);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_type TEXT NOT NULL,
    status TEXT NOT NULL,
    items_processed INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    error_log TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    settings.ensure_dirs()
    from app.services.location_filter import DEFAULT_LOCATION_POLICY, DEFAULT_TARGET_LOCATIONS

    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Safe additive migrations for existing SQLite databases created by earlier versions.
        job_cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "location_tier" not in job_cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN location_tier INTEGER NOT NULL DEFAULT 2")
        if "location_reason" not in job_cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN location_reason TEXT NOT NULL DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_tier ON jobs(location_tier ASC, match_score DESC)")

        app_cols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)").fetchall()}
        if "grounding_warnings_json" not in app_cols:
            conn.execute("ALTER TABLE applications ADD COLUMN grounding_warnings_json TEXT NOT NULL DEFAULT '[]'")

        now = utc_now()
        default_prefs = json.dumps({"location_policy": DEFAULT_LOCATION_POLICY})
        conn.execute(
            """
            INSERT OR IGNORE INTO profile (id, target_locations, preferences_json, updated_at)
            VALUES (1, ?, ?, ?)
            """,
            (DEFAULT_TARGET_LOCATIONS, default_prefs, now),
        )
        # Upgrade existing profile rows smoothly if location_policy lacks allow_other_india_cities.
        row = conn.execute("SELECT target_locations, preferences_json FROM profile WHERE id = 1").fetchone()
        if row:
            prefs = loads_json(row["preferences_json"], {})
            changed = False
            new_locs = row["target_locations"]
            if not (new_locs or "").strip() or new_locs == "Bangalore, India (onsite/hybrid); Remote anywhere":
                new_locs = DEFAULT_TARGET_LOCATIONS
                changed = True
            lp = prefs.get("location_policy")
            if not isinstance(lp, dict):
                prefs["location_policy"] = DEFAULT_LOCATION_POLICY
                changed = True
            elif "allow_other_india_cities" not in lp:
                lp["allow_other_india_cities"] = True
                prefs["location_policy"] = lp
                changed = True
            if changed:
                conn.execute(
                    "UPDATE profile SET target_locations = ?, preferences_json = ?, updated_at = ? WHERE id = 1",
                    (new_locs, json.dumps(prefs), now),
                )
        default_settings = {
            "ollama_base_url": settings.ollama_base_url,
            "ollama_model": settings.ollama_model,
            "auto_score_on_discover": "true",
            "llm_provider": "ollama",
            "llm_api_base_url": "",
            "llm_api_key": "",
        }
        for key, value in default_settings.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
            )


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, utc_now()),
    )


def loads_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def backup_sqlite(target_path: Path | None = None) -> Path:
    settings.ensure_dirs()
    if target_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target_path = settings.backups_dir / f"applications_{stamp}.db"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    src = get_connection()
    dst = sqlite3.connect(str(target_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target_path


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)
