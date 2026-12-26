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
    AUTO_SOURCE_LABELS,
    CURATED_PUBLIC_ATS_BOARDS,
    build_search_queries,
    discover_jobs_from_resume,
    matches_resume_relevance,
)
from app.services.discovery import fetch_source, fetch_url_job
from app.services.location_filter import evaluate_location_match, normalize_location_policy
from app.services.ollama import score_job

router = APIRouter(prefix="/api", tags=["jobs"])


def _dedup_key(company: str, title: str) -> str:
    import re
    norm = lambda s: re.sub(r"[^a-z0-9]+", "", s.lower())
    return f"{norm(company)}::{norm(title)}"


def serialize_job(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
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
        "location_tier": row["location_tier"] if "location_tier" in keys else 2,
        "location_reason": row["location_reason"] if "location_reason" in keys else "",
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

    policy = normalize_location_policy((profile.get("preferences") or {}).get("location_policy"))
    loc_check = evaluate_location_match(job, policy)
    result = await score_job(profile, job, **llm)
    with db_session() as conn:
        conn.execute(
            """
            UPDATE jobs
            SET match_score = ?, match_summary = ?, matched_skills_json = ?,
                missing_skills_json = ?, scoring_mode = ?,
                location_tier = ?, location_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                result["match_score"],
                result["match_summary"],
                json.dumps(result["matched_skills"]),
                json.dumps(result["missing_skills"]),
                result["scoring_mode"],
                result.get("location_tier", loc_check.get("priority_tier", 2)),
                result.get("location_reason", loc_check.get("reason", "")),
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
    tier: int = Query(default=0, ge=0, le=3),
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
    if tier > 0:
        clauses.append("location_tier = ?")
        params.append(tier)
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
            ORDER BY CASE WHEN location_tier = 0 THEN 9 ELSE COALESCE(location_tier, 2) END ASC,
                     COALESCE(match_score, -1) DESC,
                     discovered_at DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [serialize_job(r) for r in rows]


@router.post("/jobs/refilter")
def refilter_existing_jobs(remove_ineligible: bool = Query(default=True)) -> dict[str, Any]:
    """Re-apply the 3-tier Bengaluru / Remote / India location policy to all saved jobs."""
    updated = 0
    removed = 0
    kept = 0
    tier_counts = {1: 0, 2: 0, 3: 0, 0: 0}
    now = utc_now()

    with db_session() as conn:
        profile = fetch_profile_dict(conn)
        policy = normalize_location_policy((profile.get("preferences") or {}).get("location_policy"))
        rows = conn.execute(
            """
            SELECT j.*, (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS app_count
            FROM jobs j
            """
        ).fetchall()
        for row in rows:
            job = serialize_job(row)
            loc_check = evaluate_location_match(job, policy)
            tier = loc_check.get("priority_tier", 0)
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
            if not loc_check["matches"] and remove_ineligible and row["status"] == "new" and row["app_count"] == 0:
                conn.execute("DELETE FROM jobs WHERE id = ?", (row["id"],))
                removed += 1
                continue
            work_mode = (
                loc_check["detected_mode"]
                if loc_check["detected_mode"] != "unknown"
                else row["work_mode"]
            )
            conn.execute(
                """
                UPDATE jobs
                SET location_tier = ?, location_reason = ?, work_mode = ?, updated_at = ?
                WHERE id = ?
                """,
                (tier, loc_check["reason"], work_mode, now, row["id"]),
            )
            updated += 1
            kept += 1

    return {
        "kept": kept,
        "updated": updated,
        "removed": removed,
        "tier_counts": {
            "p1_bengaluru": tier_counts.get(1, 0),
            "p2_remote": tier_counts.get(2, 0),
            "p3_india": tier_counts.get(3, 0),
            "ineligible_retained": tier_counts.get(0, 0) - removed,
        },
    }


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
        "auto_sources": AUTO_SOURCE_LABELS,
        "total_auto_sources": 9 + len(CURATED_PUBLIC_ATS_BOARDS),
        "custom_sources": custom_sources,
    }


async def run_discovery_job(run_id: int) -> None:
    new_job_ids: list[int] = []
    errors: list[str] = []
    total_fetched = 0
    filtered_location = 0
    filtered_relevance = 0
    filtered_dup = 0
    tier_counts = {1: 0, 2: 0, 3: 0}

    with db_session() as conn:
        sources = [
            dict(r)
            for r in conn.execute("SELECT * FROM job_sources WHERE enabled = 1").fetchall()
        ]
        existing_keys = {
            _dedup_key(r["company"], r["title"])
            for r in conn.execute("SELECT company, title FROM jobs").fetchall()
        }
        auto_score = get_setting(conn, "auto_score_on_discover", "true").lower() == "true"
        profile = fetch_profile_dict(conn)
        llm = _llm_cfg(conn)

    policy = normalize_location_policy((profile.get("preferences") or {}).get("location_policy"))
    enforce_loc = policy["enforce_filter_on_discover"]

    def _ingest_items(items: list[dict[str, Any]]) -> tuple[int, int, int]:
        nonlocal filtered_location, filtered_relevance, filtered_dup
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
                dkey = _dedup_key(item["company"], item["title"])
                if dkey in existing_keys:
                    filtered_dup += 1
                    continue
                work_mode = (
                    loc_check["detected_mode"]
                    if loc_check["detected_mode"] != "unknown"
                    else item["work_mode"]
                )
                tier = int(loc_check.get("priority_tier") or 2)
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO jobs
                    (company, title, location, work_mode, source, source_url,
                     description, location_tier, location_reason, status, discovered_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
                    """,
                    (
                        item["company"],
                        item["title"],
                        item["location"],
                        work_mode,
                        item["source"],
                        item["source_url"],
                        item["description"],
                        tier,
                        loc_check.get("reason", ""),
                        now,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    existing_keys.add(dkey)
                    new_job_ids.append(cur.lastrowid)
                    tier_counts[tier] = tier_counts.get(tier, 0) + 1
                    inserted_here += 1
        return inserted_here, skipped_loc, skipped_rel

    # 1. Zero-config resume-driven discovery across 9 feeds + 29 verified public ATS boards.
    auto_items, queries, auto_errors, _ = await discover_jobs_from_resume(profile)
    total_fetched += len(auto_items)
    errors.extend(auto_errors)
    _ingest_items(auto_items)

    # 2. Plus any optional custom ATS/RSS boards configured in Settings.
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
        for job_id in new_job_ids[:100]:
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
        f"Found {len(new_job_ids)} new job(s) "
        f"[P1 BLR: {tier_counts.get(1, 0)}, P2 Remote: {tier_counts.get(2, 0)}, P3 India: {tier_counts.get(3, 0)}] "
        f"from {total_fetched} scanned ({filtered_location} location, {filtered_relevance} relevance, {filtered_dup} dup). "
        f"Queries: [{', '.join(queries)}]."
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
        total_sources = custom_count + 9 + len(CURATED_PUBLIC_ATS_BOARDS)
        cur = conn.execute(
            """
            INSERT INTO agent_runs (run_type, status, items_processed, summary, started_at)
            VALUES ('discovery', 'running', 0, ?, ?)
            """,
            (f"Scanning {total_sources} free sources using resume queries: {', '.join(queries)}...", utc_now()),
        )
        run_id = cur.lastrowid

    background_tasks.add_task(run_discovery_job, run_id)
    return {
        "run_id": run_id,
        "status": "running",
        "queries": queries,
        "sources": total_sources,
    }
