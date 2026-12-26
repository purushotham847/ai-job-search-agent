from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.db import db_session, get_setting, loads_json, utc_now
from app.models.schemas import ProfileUpdate, QABankItemCreate, QABankItemUpdate
from app.services.resume_parser import (
    build_qa_seed_entries,
    merge_into_empty_profile,
    parse_resume_fields,
)
from app.services.storage import extract_text_from_file, save_bytes

router = APIRouter(prefix="/api", tags=["profile"])


def serialize_profile(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "phone": row["phone"],
        "location": row["location"],
        "headline": row["headline"],
        "summary": row["summary"],
        "linkedin_url": row["linkedin_url"],
        "github_url": row["github_url"],
        "portfolio_url": row["portfolio_url"],
        "target_roles": row["target_roles"],
        "target_locations": row["target_locations"],
        "skills": loads_json(row["skills_json"], []),
        "master_resume_text": row["master_resume_text"],
        "master_resume_path": row["master_resume_path"],
        "master_resume_filename": row["master_resume_filename"],
        "preferences": loads_json(row["preferences_json"], {}),
        "updated_at": row["updated_at"],
    }


def fetch_profile_dict(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
    return serialize_profile(row)


@router.get("/profile")
def get_profile() -> dict[str, Any]:
    with db_session() as conn:
        return fetch_profile_dict(conn)


@router.put("/profile")
def update_profile(payload: ProfileUpdate) -> dict[str, Any]:
    now = utc_now()
    cleaned_skills = [s.strip() for s in payload.skills if s.strip()]
    with db_session() as conn:
        conn.execute(
            """
            UPDATE profile
            SET full_name = ?, email = ?, phone = ?, location = ?,
                headline = ?, summary = ?, linkedin_url = ?, github_url = ?,
                portfolio_url = ?, target_roles = ?, target_locations = ?,
                skills_json = ?, master_resume_text = ?, preferences_json = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                payload.full_name.strip(),
                payload.email.strip(),
                payload.phone.strip(),
                payload.location.strip(),
                payload.headline.strip(),
                payload.summary.strip(),
                payload.linkedin_url.strip(),
                payload.github_url.strip(),
                payload.portfolio_url.strip(),
                payload.target_roles.strip(),
                payload.target_locations.strip(),
                json.dumps(cleaned_skills),
                payload.master_resume_text,
                json.dumps(payload.preferences),
                now,
            ),
        )
        return fetch_profile_dict(conn)


def _persist_merged_profile(conn: sqlite3.Connection, merged: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """
        UPDATE profile
        SET full_name = ?, email = ?, phone = ?, location = ?,
            headline = ?, summary = ?, linkedin_url = ?, github_url = ?,
            portfolio_url = ?, target_roles = ?, target_locations = ?,
            skills_json = ?, preferences_json = ?, updated_at = ?
        WHERE id = 1
        """,
        (
            merged["full_name"],
            merged["email"],
            merged["phone"],
            merged["location"],
            merged["headline"],
            merged["summary"],
            merged["linkedin_url"],
            merged["github_url"],
            merged["portfolio_url"],
            merged["target_roles"],
            merged.get("target_locations", ""),
            json.dumps(merged.get("skills", [])),
            json.dumps(merged.get("preferences") or {}),
            utc_now(),
        ),
    )
    return fetch_profile_dict(conn)


def _seed_qa_bank(conn: sqlite3.Connection, profile: dict[str, Any]) -> list[str]:
    now = utc_now()
    seeded_keys: list[str] = []
    for item in build_qa_seed_entries(profile):
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO qa_bank (question_key, question_text, answer_text, tags, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item["question_key"], item["question_text"], item["answer_text"], item["tags"], now),
        )
        if cur.rowcount > 0:
            seeded_keys.append(item["question_key"])
    return seeded_keys


def _llm_cfg(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        "base_url": get_setting(conn, "ollama_base_url"),
        "model": get_setting(conn, "ollama_model"),
        "llm_provider": get_setting(conn, "llm_provider", "ollama"),
        "llm_api_base_url": get_setting(conn, "llm_api_base_url", ""),
        "llm_api_key": get_setting(conn, "llm_api_key", ""),
    }


@router.post("/profile/resume")
async def upload_master_resume(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File exceeds 10 MB limit")
    rel_key, _ = save_bytes("master", file.filename, data)
    extracted = extract_text_from_file(file.filename, data)

    with db_session() as conn:
        conn.execute(
            """
            UPDATE profile
            SET master_resume_path = ?,
                master_resume_filename = ?,
                master_resume_text = CASE WHEN ? != '' THEN ? ELSE master_resume_text END,
                updated_at = ?
            WHERE id = 1
            """,
            (rel_key, file.filename, extracted, extracted, utc_now()),
        )
        current_profile = fetch_profile_dict(conn)
        llm = _llm_cfg(conn)

    text_to_parse = extracted or current_profile.get("master_resume_text", "")
    parsed, parse_mode = await parse_resume_fields(text_to_parse, **llm)
    merged, auto_filled = merge_into_empty_profile(current_profile, parsed)

    with db_session() as conn:
        profile = _persist_merged_profile(conn, merged) if auto_filled else fetch_profile_dict(conn)
        qa_seeded = _seed_qa_bank(conn, profile)

    return {
        "profile": profile,
        "extracted_chars": len(extracted),
        "stored_path": rel_key,
        "auto_filled_fields": auto_filled,
        "qa_seeded_keys": qa_seeded,
        "parse_mode": parse_mode,
    }


@router.post("/profile/parse-resume")
async def parse_existing_resume_text() -> dict[str, Any]:
    with db_session() as conn:
        current_profile = fetch_profile_dict(conn)
        llm = _llm_cfg(conn)

    resume_text = current_profile.get("master_resume_text", "").strip()
    if not resume_text:
        raise HTTPException(
            status_code=400,
            detail="Paste resume text or upload a resume file first.",
        )

    parsed, parse_mode = await parse_resume_fields(resume_text, **llm)
    merged, auto_filled = merge_into_empty_profile(current_profile, parsed)

    with db_session() as conn:
        profile = _persist_merged_profile(conn, merged) if auto_filled else current_profile
        qa_seeded = _seed_qa_bank(conn, profile)

    return {
        "profile": profile,
        "auto_filled_fields": auto_filled,
        "qa_seeded_keys": qa_seeded,
        "parse_mode": parse_mode,
    }


@router.get("/qa-bank")
def list_qa_bank() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM qa_bank ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/qa-bank", status_code=201)
def create_qa_item(payload: QABankItemCreate) -> dict[str, Any]:
    now = utc_now()
    key = payload.question_key.strip().lower().replace(" ", "_")
    with db_session() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO qa_bank (question_key, question_text, answer_text, tags, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (key, payload.question_text.strip(), payload.answer_text.strip(), payload.tags.strip(), now),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"question_key '{key}' already exists")
        row = conn.execute("SELECT * FROM qa_bank WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@router.put("/qa-bank/{item_id}")
def update_qa_item(item_id: int, payload: QABankItemUpdate) -> dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM qa_bank WHERE id = ?", (item_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Q&A entry not found")
        conn.execute(
            """
            UPDATE qa_bank
            SET question_text = ?, answer_text = ?, tags = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.question_text.strip() if payload.question_text is not None else existing["question_text"],
                payload.answer_text.strip() if payload.answer_text is not None else existing["answer_text"],
                payload.tags.strip() if payload.tags is not None else existing["tags"],
                utc_now(),
                item_id,
            ),
        )
        row = conn.execute("SELECT * FROM qa_bank WHERE id = ?", (item_id,)).fetchone()
        return dict(row)


@router.delete("/qa-bank/{item_id}")
def delete_qa_item(item_id: int) -> dict[str, bool]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM qa_bank WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Q&A entry not found")
    return {"deleted": True}
