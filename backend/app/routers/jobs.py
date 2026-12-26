from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from app.db import db_session, get_setting, loads_json, utc_now
from app.models.schemas import (
    JobCreateManual,
    JobImportUrl,
    JobSourceCreate,
    JobSourceUpdate,
    JobUpdate,
)
from app.routers.profile import _llm_cfg, fetch_profile_dict
from app.services.auto_discover import (
    build_search_queries,
    discover_jobs_from_resume,
    matches_resume_relevance,
)
from app.services.discovery import fetch_source, fetch_url_job
from app.services.location_filter import evaluate_location_match, normalize_location_policy
from app.services.ollama import score_job

router = APIRouter(prefix="/api", tags=["jobs"])


def serialize_job(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "company": row["company"],
        "title": row["title"],
        "location": row["location"],
        "work_mode": row["work_mode"],
        "source": row["source"],
        "source_url": row["source_url"],
        "description": row["description"],
        "match_score": row["match_score"],
        "match_summary": row["match_summary"],
        "matched_skills": loads_json(row["matched_skills_json"], []),
        "missing_skills": loads_json(row["missing_skills_json"], []),
        "scoring_mode": row["scoring_mode"],
        "status": row["status"],
        "discovered_at": row["discovered_at"],
        "updated_at": row["updated_at"],
    }


async def _score_and_persist(job_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        job = serialize_job(row)
        profile = fetch_profile_dict(conn)
        llm = _llm_cfg(conn)

    result = await score_job(profile, job, **llm)
    with db_session() as conn:
        conn.execute(
            """
            UPDATE jobs
            SET match_score = ?, match_summary = ?, matched_skills_json = ?,
                missing_skills_json = ?, scoring_mode = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                result["match_score"],
                result["match_summary"],
                json.dumps(result["matched_skills"]),
                json.dumps(result["missing_skills"]),
                result["scoring_mode"],
                utc_now(),
                job_id,
            ),
        )
        updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return serialize_job(updated)


@router.get("/jobs")
def list_jobs(
    status: str = Query(default=""),
    min_score: int = Query(default=0, ge=0, le=100),
    search: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=500),
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if min_score > 0:
        clauses.append("COALESCE(match_score, 0) >= ?")
        params.append(min_score)
    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(company LIKE ? OR title LIKE ? OR location LIKE ? OR description LIKE ?)")
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM jobs
            {where}
            ORDER BY COALESCE(match_score, -1) DESC, discovered_at DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [serialize_job(r) for r in rows]


@router.post("/jobs", status_code=201)
async def create_job_manual(payload: JobCreateManual) -> dict[str, Any]:
    now = utc_now()
    with db_session() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO jobs (company, title, location, work_mode, source, source_url,
                                  description, status, discovered_at, updated_at)
                VALUES (?, ?, ?, ?, 'manual', ?, ?, 'new', ?, ?)
                """,
                (
                    payload.company.strip(),
                    payload.title.strip(),
                    payload.location.strip(),
                    payload.work_mode.strip() or "unknown",
                    payload.source_url.strip(),
                    payload.description.strip(),
                    now,
                    now,
                ),
            )
            job_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="A job with this source URL already exists")
    if payload.auto_score:
        return await _score_and_persist(job_id)
    with db_session() as conn:
        return serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


@router.post("/jobs/import-url", status_code=201)
async def import_job_url(payload: JobImportUrl) -> dict[str, Any]:
    try:
        fetched = await fetch_url_job(payload.url, payload.company, payload.title)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not fetch URL: {exc}")

    now = utc_now()
    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM jobs WHERE source_url = ?", (fetched["source_url"],)
        ).fetchone()
        if existing:
            return serialize_job(existing)
        cur = conn.execute(
            """
            INSERT INTO jobs (company, title, location, work_mode, source, source_url,
                              description, status, discovered_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
            """,
            (
                fetched["company"],
                fetched["title"],
                fetched["location"],
                fetched["work_mode"],
                fetched["source"],
                fetched["source_url"],
                fetched["description"],
                now,
                now,
            ),
        )
        job_id = cur.lastrowid

    if payload.auto_score:
        return await _score_and_persist(job_id)
    with db_session() as conn:
        return serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


@router.get("/jobs/{job_id}")
def get_job(job_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        return serialize_job(row)


@router.patch("/jobs/{job_id}")
def update_job(job_id: int, payload: JobUpdate) -> dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Job not found")
        conn.execute(
            """
            UPDATE jobs
            SET status = ?, company = ?, title = ?, location = ?,
                work_mode = ?, description = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.status if payload.status is not None else existing["status"],
                payload.company.strip() if payload.company is not None else existing["company"],
                payload.title.strip() if payload.title is not None else existing["title"],
                payload.location.strip() if payload.location is not None else existing["location"],
                payload.work_mode.strip() if payload.work_mode is not None else existing["work_mode"],
                payload.description if payload.description is not None else existing["description"],
                utc_now(),
                job_id,
            ),
        )
        return serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


@router.delete("/jobs/{job_id}")
def delete_job(job_id: int) -> dict[str, bool]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
    return {"deleted": True}


@router.post("/jobs/{job_id}/score")
async def rescore_job(job_id: int) -> dict[str, Any]:
    return await _score_and_persist(job_id)


@router.get("/sources")
def list_sources() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM job_sources ORDER BY id DESC").fetchall()
        return [{**dict(r), "enabled": bool(r["enabled"])} for r in rows]


@router.post("/sources", status_code=201)
def create_source(payload: JobSourceCreate) -> dict[str, Any]:
    with db_session() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO job_sources (name, source_type, identifier, enabled, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    payload.name.strip(),
                    payload.source_type,
                    payload.identifier.strip(),
                    1 if payload.enabled else 0,
                    utc_now(),
                ),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="This source already exists")
        row = conn.execute("SELECT * FROM job_sources WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {**dict(row), "enabled": bool(row["enabled"])}


@router.patch("/sources/{source_id}")
def update_source(source_id: int, payload: JobSourceUpdate) -> dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM job_sources WHERE id = ?", (source_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Source not found")
        conn.execute(
            """
            UPDATE job_sources
            SET name = ?, identifier = ?, enabled = ?
            WHERE id = ?
            """,
            (
                payload.name.strip() if payload.name is not None else existing["name"],
                payload.identifier.strip() if payload.identifier is not None else existing["identifier"],
                (1 if payload.enabled else 0) if payload.enabled is not None else existing["enabled"],
                source_id,
            ),
        )
        row = conn.execute("SELECT * FROM job_sources WHERE id = ?", (source_id,)).fetchone()
        return {**dict(row), "enabled": bool(row["enabled"])}


@router.delete("/sources/{source_id}")
def delete_source(source_id: int) -> dict[str, bool]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM job_sources WHERE id = ?", (source_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Source not found")
    return {"deleted": True}


@router.get("/jobs/search-preview")
def search_preview() -> dict[str, Any]:
    with db_session() as conn:
        profile = fetch_profile_dict(conn)
        custom_sources = conn.execute(
            "SELECT COUNT(*) FROM job_sources WHERE enabled = 1"
        ).fetchone()[0]
    policy = normalize_location_policy((profile.get("preferences") or {}).get("location_policy"))
    return {
        "queries": build_search_queries(profile),
        "target_locations": profile.get("target_locations", ""),
        "location_policy": policy,
        "has_resume": bool(profile.get("master_resume_text", "").strip() or profile.get("skills")),
        "auto_sources": [
            "Remotive",
            "Jobicy",
            "Arbeitnow",
            "RemoteOK",
            "The Muse (Bangalore & Remote)",
            "We Work Remotely RSS",
        ],
        "custom_sources": custom_sources,
    }


async def run_discovery_job(run_id: int) -> None:
    new_job_ids: list[int] = []
    errors: list[str] = []
    total_fetched = 0
    filtered_location = 0
    filtered_relevance = 0

    with db_session() as conn:
        sources = [
            dict(r)
            for r in conn.execute("SELECT * FROM job_sources WHERE enabled = 1").fetchall()
        ]
        auto_score = get_setting(conn, "auto_score_on_discover", "true").lower() == "true"
        profile = fetch_profile_dict(conn)
        llm = _llm_cfg(conn)

    policy = normalize_location_policy((profile.get("preferences") or {}).get("location_policy"))
    enforce_loc = policy["enforce_filter_on_discover"]

    def _ingest_items(items: list[dict[str, Any]]) -> tuple[int, int, int]:
        nonlocal filtered_location, filtered_relevance
        inserted_here = 0
        skipped_loc = 0
        skipped_rel = 0
        now = utc_now()
        with db_session() as conn:
            for item in items:
                loc_check = evaluate_location_match(item, policy)
                if enforce_loc and not loc_check["matches"]:
                    filtered_location += 1
                    skipped_loc += 1
                    continue
                relevant, _ = matches_resume_relevance(item, profile)
                if not relevant:
                    filtered_relevance += 1
                    skipped_rel += 1
                    continue
                work_mode = (
                    loc_check["detected_mode"]
                    if loc_check["detected_mode"] != "unknown"
                    else item["work_mode"]
                )
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO jobs
                    (company, title, location, work_mode, source, source_url,
                     description, status, discovered_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
                    """,
                    (
                        item["company"],
                        item["title"],
                        item["location"],
                        work_mode,
                        item["source"],
                        item["source_url"],
                        item["description"],
                        now,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    new_job_ids.append(cur.lastrowid)
                    inserted_here += 1
        return inserted_here, skipped_loc, skipped_rel

    # 1. Always run zero-config resume-driven discovery across free public job APIs.
    auto_items, queries, auto_errors, _ = await discover_jobs_from_resume(profile)
    total_fetched += len(auto_items)
    errors.extend(auto_errors)
    _ingest_items(auto_items)

    # 2. Also include any optional custom ATS/RSS boards configured in Settings.
    for src in sources:
        try:
            items = await fetch_source(src)
            total_fetched += len(items)
            ins, sk_loc, sk_rel = _ingest_items(items)
            with db_session() as conn:
                conn.execute(
                    "UPDATE job_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?",
                    (
                        utc_now(),
                        f"ok ({ins} new / {sk_loc + sk_rel} filtered / {len(items)} fetched)",
                        src["id"],
                    ),
                )
        except Exception as exc:
            msg = f"{src['name']} ({src['source_type']}): {exc}"
            errors.append(msg)
            with db_session() as conn:
                conn.execute(
                    "UPDATE job_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?",
                    (utc_now(), f"error: {str(exc)[:120]}", src["id"]),
                )

    if auto_score and new_job_ids:
        for job_id in new_job_ids[:60]:
            with db_session() as conn:
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if not row:
                    continue
                job_dict = serialize_job(row)
            result = await score_job(profile, job_dict, **llm)
            with db_session() as conn:
                conn.execute(
                    """
                    UPDATE jobs
                    SET match_score = ?, match_summary = ?, matched_skills_json = ?,
                        missing_skills_json = ?, scoring_mode = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        result["match_score"],
                        result["match_summary"],
                        json.dumps(result["matched_skills"]),
                        json.dumps(result["missing_skills"]),
                        result["scoring_mode"],
                        utc_now(),
                        job_id,
                    ),
                )

    status = "completed" if not errors else ("completed_with_errors" if total_fetched > 0 else "failed")
    summary = (
        f"Queries [{', '.join(queries)}]: {len(new_job_ids)} new matching job(s) "
        f"({filtered_location} outside location, {filtered_relevance} low relevance, {total_fetched} scanned)."
    )
    with db_session() as conn:
        conn.execute(
            """
            UPDATE agent_runs
            SET status = ?, items_processed = ?, summary = ?, error_log = ?, finished_at = ?
            WHERE id = ?
            """,
            (status, len(new_job_ids), summary, "\n".join(errors), utc_now(), run_id),
        )


@router.post("/jobs/discover", status_code=202)
def trigger_discovery(background_tasks: BackgroundTasks) -> dict[str, Any]:
    with db_session() as conn:
        profile = fetch_profile_dict(conn)
        queries = build_search_queries(profile)
        custom_count = conn.execute(
            "SELECT COUNT(*) FROM job_sources WHERE enabled = 1"
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO agent_runs (run_type, status, items_processed, summary, started_at)
            VALUES ('discovery', 'running', 0, ?, ?)
            """,
            (f"Searching public job feeds using resume queries: {', '.join(queries)}...", utc_now()),
        )
        run_id = cur.lastrowid

    background_tasks.add_task(run_discovery_job, run_id)
    return {
        "run_id": run_id,
        "status": "running",
        "queries": queries,
        "sources": custom_count + 6,
    }
