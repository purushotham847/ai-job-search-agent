from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app.agent.playwright_assist import launch_assist_queue, launch_assist_session
from app.db import db_session, get_setting, loads_json, utc_now
from app.models.schemas import (
    ApplicationAnswerUpsert,
    ApplicationCreate,
    ApplicationUpdate,
    AssistQueueRequest,
    BatchPrepareRequest,
    DraftAnswersRequest,
)
from app.routers.profile import _llm_cfg, fetch_profile_dict
from app.services.ollama import (
    draft_answers,
    tailor_application_content,
    verify_grounded_tailoring,
)
from app.services.pdf import render_cover_letter_pdf, render_resume_pdf
from app.services.storage import sanitize_slug, save_bytes

router = APIRouter(prefix="/api", tags=["applications"])


def _serialize_app_row(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "job_id": row["job_id"],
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
        "location_tier": row["location_tier"] if "location_tier" in keys else 2,
        "location_reason": row["location_reason"] if "location_reason" in keys else "",
        "status": row["status"],
        "resume_version": row["resume_version"],
        "resume_path": row["resume_path"],
        "cover_letter_path": row["cover_letter_path"],
        "tailored_summary": row["tailored_summary"],
        "tailored_bullets": loads_json(row["tailored_bullets_json"], []),
        "cover_letter_text": row["cover_letter_text"],
        "grounding_warnings": loads_json(row["grounding_warnings_json"], []) if "grounding_warnings_json" in keys else [],
        "confirmation_ref": row["confirmation_ref"],
        "evidence_path": row["evidence_path"],
        "applied_at": row["applied_at"],
        "notes": row["notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_app_full(conn: sqlite3.Connection, app_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT a.*, j.company, j.title, j.location, j.work_mode, j.source,
               j.source_url, j.description, j.match_score, j.match_summary,
               j.matched_skills_json, j.missing_skills_json,
               j.location_tier, j.location_reason
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        WHERE a.id = ?
        """,
        (app_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Application not found")
    data = _serialize_app_row(row)
    data["answers"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM application_answers WHERE application_id = ? ORDER BY id ASC",
            (app_id,),
        ).fetchall()
    ]
    data["history"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM status_history WHERE application_id = ? ORDER BY changed_at DESC, id DESC",
            (app_id,),
        ).fetchall()
    ]
    return data


@router.get("/applications")
def list_applications(status: str = Query(default="")) -> list[dict[str, Any]]:
    where = "WHERE a.status = ?" if status else ""
    params = (status,) if status else ()
    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT a.*, j.company, j.title, j.location, j.work_mode, j.source,
                   j.source_url, j.description, j.match_score, j.match_summary,
                   j.matched_skills_json, j.missing_skills_json,
                   j.location_tier, j.location_reason
            FROM applications a
            JOIN jobs j ON j.id = a.job_id
            {where}
            ORDER BY CASE WHEN j.location_tier = 0 THEN 9 ELSE COALESCE(j.location_tier, 2) END ASC,
                     a.updated_at DESC
            """,
            params,
        ).fetchall()
        return [_serialize_app_row(r) for r in rows]


@router.post("/applications", status_code=201)
def create_application(payload: ApplicationCreate) -> dict[str, Any]:
    now = utc_now()
    with db_session() as conn:
        job = conn.execute("SELECT id FROM jobs WHERE id = ?", (payload.job_id,)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        existing = conn.execute(
            "SELECT id FROM applications WHERE job_id = ?", (payload.job_id,)
        ).fetchone()
        if existing:
            return _fetch_app_full(conn, existing["id"])
        cur = conn.execute(
            """
            INSERT INTO applications (job_id, status, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (payload.job_id, payload.status, payload.notes, now, now),
        )
        app_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO status_history (application_id, old_status, new_status, note, changed_at)
            VALUES (?, '', ?, 'Application created from job queue', ?)
            """,
            (app_id, payload.status, now),
        )
        conn.execute(
            "UPDATE jobs SET status = 'approved', updated_at = ? WHERE id = ? AND status = 'new'",
            (now, payload.job_id),
        )
        return _fetch_app_full(conn, app_id)


@router.get("/applications/{app_id}")
def get_application(app_id: int) -> dict[str, Any]:
    with db_session() as conn:
        return _fetch_app_full(conn, app_id)


@router.patch("/applications/{app_id}")
def update_application(app_id: int, payload: ApplicationUpdate) -> dict[str, Any]:
    now = utc_now()
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Application not found")
        new_status = payload.status if payload.status is not None else existing["status"]
        applied_at = payload.applied_at if payload.applied_at is not None else existing["applied_at"]
        if new_status == "submitted" and not applied_at:
            applied_at = now
        conn.execute(
            """
            UPDATE applications
            SET status = ?, confirmation_ref = ?, notes = ?, applied_at = ?,
                cover_letter_text = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                payload.confirmation_ref if payload.confirmation_ref is not None else existing["confirmation_ref"],
                payload.notes if payload.notes is not None else existing["notes"],
                applied_at,
                payload.cover_letter_text if payload.cover_letter_text is not None else existing["cover_letter_text"],
                now,
                app_id,
            ),
        )
        if new_status != existing["status"]:
            conn.execute(
                """
                INSERT INTO status_history (application_id, old_status, new_status, note, changed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (app_id, existing["status"], new_status, payload.notes or "", now),
            )
            if new_status == "submitted":
                conn.execute(
                    "UPDATE jobs SET status = 'applied', updated_at = ? WHERE id = ?",
                    (now, existing["job_id"]),
                )
        return _fetch_app_full(conn, app_id)


@router.delete("/applications/{app_id}")
def delete_application(app_id: int) -> dict[str, bool]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Application not found")
    return {"deleted": True}


async def _tailor_single_app(app_id: int) -> tuple[dict[str, Any], str, list[str]]:
    with db_session() as conn:
        app_full = _fetch_app_full(conn, app_id)
        profile = fetch_profile_dict(conn)
        qa_bank = [dict(r) for r in conn.execute("SELECT * FROM qa_bank").fetchall()]
        llm = _llm_cfg(conn)

    tailored = await tailor_application_content(profile, app_full, **llm)
    warnings = verify_grounded_tailoring(profile, tailored)

    contact_parts = [
        p
        for p in [
            profile.get("email"),
            profile.get("phone"),
            profile.get("location"),
            profile.get("linkedin_url"),
            profile.get("github_url"),
        ]
        if p
    ]
    contact_line = " | ".join(contact_parts)

    next_ver = int(app_full["resume_version"] or 0) + 1
    slug = sanitize_slug(f"{app_full['company']}_{app_full['title']}_v{next_ver}", 48)

    resume_pdf = render_resume_pdf(
        full_name=profile.get("full_name", ""),
        headline=profile.get("headline", ""),
        contact_line=contact_line,
        summary=tailored["tailored_summary"],
        skills=profile.get("skills", []),
        tailored_bullets=tailored["tailored_bullets"],
        master_resume_excerpt=profile.get("master_resume_text", "")[:6000],
        target_role=app_full["title"],
        company=app_full["company"],
    )
    cover_pdf = render_cover_letter_pdf(
        full_name=profile.get("full_name", ""),
        contact_line=contact_line,
        company=app_full["company"],
        title=app_full["title"],
        letter_text=tailored["cover_letter_text"],
    )

    resume_key, _ = save_bytes("resumes", f"resume_{slug}.pdf", resume_pdf)
    cover_key, _ = save_bytes("cover_letters", f"cover_{slug}.pdf", cover_pdf)
    now = utc_now()

    with db_session() as conn:
        old_status = app_full["status"]
        new_status = "ready_for_review" if old_status in {"saved", "tailoring"} else old_status
        conn.execute(
            """
            UPDATE applications
            SET resume_version = ?, resume_path = ?, cover_letter_path = ?,
                tailored_summary = ?, tailored_bullets_json = ?, cover_letter_text = ?,
                grounding_warnings_json = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                next_ver,
                resume_key,
                cover_key,
                tailored["tailored_summary"],
                json.dumps(tailored["tailored_bullets"]),
                tailored["cover_letter_text"],
                json.dumps(warnings),
                new_status,
                now,
                app_id,
            ),
        )
        # Seed reusable Q&A Bank answers into this application if none are saved yet
        existing_ans_cnt = conn.execute(
            "SELECT COUNT(*) FROM application_answers WHERE application_id = ?", (app_id,)
        ).fetchone()[0]
        if existing_ans_cnt == 0 and qa_bank:
            for qa in qa_bank[:10]:
                conn.execute(
                    """
                    INSERT INTO application_answers
                    (application_id, question_text, answer_text, source, created_at, updated_at)
                    VALUES (?, ?, ?, 'bank', ?, ?)
                    """,
                    (app_id, qa["question_text"], qa["answer_text"], now, now),
                )
        if new_status != old_status:
            warn_note = f" ({len(warnings)} grounding warning(s))" if warnings else " (grounded ✓)"
            conn.execute(
                """
                INSERT INTO status_history (application_id, old_status, new_status, note, changed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    app_id,
                    old_status,
                    new_status,
                    f"Prepared v{next_ver} documents ({tailored['mode']}){warn_note}",
                    now,
                ),
            )
        return _fetch_app_full(conn, app_id), tailored["mode"], warnings


@router.post("/applications/batch-prepare")
async def batch_prepare_applications(payload: BatchPrepareRequest) -> dict[str, Any]:
    """Automatically create, tailor, fact-check, and queue top matching jobs for review/apply."""
    now = utc_now()
    with db_session() as conn:
        if payload.job_ids:
            placeholders = ",".join("?" for _ in payload.job_ids)
            jobs = conn.execute(
                f"SELECT * FROM jobs WHERE id IN ({placeholders})",
                tuple(payload.job_ids),
            ).fetchall()
        else:
            clauses = ["status = 'new'"]
            params: list[Any] = []
            if payload.min_score > 0:
                clauses.append("COALESCE(match_score, 0) >= ?")
                params.append(payload.min_score)
            if payload.tier_filter > 0:
                clauses.append("location_tier = ?")
                params.append(payload.tier_filter)
            jobs = conn.execute(
                f"""
                SELECT * FROM jobs
                WHERE {' AND '.join(clauses)}
                ORDER BY CASE WHEN location_tier = 0 THEN 9 ELSE COALESCE(location_tier, 2) END ASC,
                         COALESCE(match_score, -1) DESC,
                         discovered_at DESC
                LIMIT ?
                """,
                (*params, payload.top_n),
            ).fetchall()

        if not jobs:
            raise HTTPException(status_code=400, detail="No matching jobs found to prepare.")

        app_ids: list[int] = []
        for j in jobs:
            existing = conn.execute("SELECT id FROM applications WHERE job_id = ?", (j["id"],)).fetchone()
            if existing:
                app_ids.append(existing["id"])
                continue
            cur = conn.execute(
                "INSERT INTO applications (job_id, status, notes, created_at, updated_at) VALUES (?, 'saved', 'Auto-prepared batch', ?, ?)",
                (j["id"], now, now),
            )
            aid = cur.lastrowid
            conn.execute(
                "INSERT INTO status_history (application_id, old_status, new_status, note, changed_at) VALUES (?, '', 'saved', 'Queued via Batch Auto-Prepare', ?)",
                (aid, now),
            )
            conn.execute("UPDATE jobs SET status = 'approved', updated_at = ? WHERE id = ?", (now, j["id"]))
            app_ids.append(aid)

    prepared: list[dict[str, Any]] = []
    total_warnings = 0
    for aid in app_ids:
        app_full, mode, warnings = await _tailor_single_app(aid)
        total_warnings += len(warnings)
        prepared.append(
            {
                "id": app_full["id"],
                "company": app_full["company"],
                "title": app_full["title"],
                "location_tier": app_full.get("location_tier", 2),
                "mode": mode,
                "warnings": len(warnings),
            }
        )

    return {
        "prepared_count": len(prepared),
        "total_warnings": total_warnings,
        "applications": prepared,
    }


@router.post("/applications/assist-queue")
def start_assist_queue(payload: AssistQueueRequest) -> dict[str, Any]:
    """Open ready_for_review applications sequentially in Chromium with Smart Auto-Fill."""
    with db_session() as conn:
        profile = fetch_profile_dict(conn)
        qa_bank = [dict(r) for r in conn.execute("SELECT question_key, question_text, answer_text FROM qa_bank").fetchall()]
        if payload.application_ids:
            placeholders = ",".join("?" for _ in payload.application_ids)
            rows = conn.execute(
                f"SELECT id FROM applications WHERE id IN ({placeholders}) ORDER BY id ASC",
                tuple(payload.application_ids),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT a.id FROM applications a
                JOIN jobs j ON j.id = a.job_id
                WHERE a.status IN ('ready_for_review', 'saved')
                ORDER BY CASE WHEN j.location_tier = 0 THEN 9 ELSE COALESCE(j.location_tier, 2) END ASC,
                         COALESCE(j.match_score, -1) DESC
                LIMIT ?
                """,
                (payload.limit,),
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            app_full = _fetch_app_full(conn, r["id"])
            combined_qa = [
                {"question_key": "", "question_text": a["question_text"], "answer_text": a["answer_text"]}
                for a in app_full.get("answers", [])
            ] + qa_bank
            items.append(
                {
                    "app_id": app_full["id"],
                    "url": app_full["source_url"],
                    "profile": profile,
                    "cover_letter_text": app_full.get("cover_letter_text", ""),
                    "resume_rel": app_full.get("resume_path", ""),
                    "cover_rel": app_full.get("cover_letter_path", ""),
                    "qa_entries": combined_qa,
                }
            )
    try:
        return launch_assist_queue(items)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/applications/{app_id}/tailor")
async def tailor_application(app_id: int) -> dict[str, Any]:
    app_full, mode, warnings = await _tailor_single_app(app_id)
    return {
        "application": app_full,
        "generation_mode": mode,
        "grounding_warnings": warnings,
    }


@router.post("/applications/{app_id}/answers", status_code=201)
def add_answer(app_id: int, payload: ApplicationAnswerUpsert) -> dict[str, Any]:
    now = utc_now()
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM applications WHERE id = ?", (app_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Application not found")
        cur = conn.execute(
            """
            INSERT INTO application_answers (application_id, question_text, answer_text, source, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (app_id, payload.question_text.strip(), payload.answer_text.strip(), payload.source, now, now),
        )
        row = conn.execute("SELECT * FROM application_answers WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.delete("/applications/{app_id}/answers/{answer_id}")
def delete_answer(app_id: int, answer_id: int) -> dict[str, bool]:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM application_answers WHERE id = ? AND application_id = ?",
            (answer_id, app_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Answer not found")
    return {"deleted": True}


@router.post("/applications/{app_id}/draft-answers")
async def generate_draft_answers(app_id: int, payload: DraftAnswersRequest) -> list[dict[str, Any]]:
    with db_session() as conn:
        app_full = _fetch_app_full(conn, app_id)
        profile = fetch_profile_dict(conn)
        qa_bank = [dict(r) for r in conn.execute("SELECT * FROM qa_bank").fetchall()]
        llm = _llm_cfg(conn)

    drafts = await draft_answers(profile, app_full, qa_bank, payload.questions, **llm)
    now = utc_now()
    saved: list[dict[str, Any]] = []
    with db_session() as conn:
        for item in drafts:
            cur = conn.execute(
                """
                INSERT INTO application_answers (application_id, question_text, answer_text, source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (app_id, item["question_text"], item["answer_text"], item["source"], now, now),
            )
            saved.append(
                dict(conn.execute("SELECT * FROM application_answers WHERE id = ?", (cur.lastrowid,)).fetchone())
            )
    return saved


@router.post("/applications/{app_id}/evidence")
async def upload_evidence(app_id: int, file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Evidence file exceeds 15 MB limit")
    rel_key, _ = save_bytes("evidence", f"app_{app_id}_{file.filename}", data)
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM applications WHERE id = ?", (app_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Application not found")
        conn.execute(
            "UPDATE applications SET evidence_path = ?, updated_at = ? WHERE id = ?",
            (rel_key, utc_now(), app_id),
        )
        return _fetch_app_full(conn, app_id)


@router.post("/applications/{app_id}/assist")
def start_playwright_assist(app_id: int) -> dict[str, Any]:
    with db_session() as conn:
        app_full = _fetch_app_full(conn, app_id)
        profile = fetch_profile_dict(conn)
        qa_bank = [dict(r) for r in conn.execute("SELECT question_key, question_text, answer_text FROM qa_bank").fetchall()]
    combined_qa = [
        {"question_key": "", "question_text": a["question_text"], "answer_text": a["answer_text"]}
        for a in app_full.get("answers", [])
    ] + qa_bank
    try:
        return launch_assist_session(
            app_id=app_id,
            url=app_full["source_url"],
            profile=profile,
            cover_letter_text=app_full.get("cover_letter_text", ""),
            resume_rel=app_full.get("resume_path", ""),
            cover_rel=app_full.get("cover_letter_path", ""),
            qa_entries=combined_qa,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
