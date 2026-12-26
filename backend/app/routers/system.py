from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from app.agent.playwright_assist import playwright_status
from app.config import settings
from app.db import backup_sqlite, db_session, get_setting, set_setting
from app.models.schemas import SettingsUpdate
from app.services.exporter import build_applications_csv, build_xlsx, list_backups
from app.services.ollama import check_ollama
from app.services.storage import resolve_doc_path

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
async def health() -> dict[str, Any]:
    with db_session() as conn:
        ollama_url = get_setting(conn, "ollama_base_url", settings.ollama_base_url)
        ollama_model = get_setting(conn, "ollama_model", settings.ollama_model)
        job_count = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        app_count = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    ollama = await check_ollama(ollama_url)
    return {
        "status": "ok",
        "database": {
            "engine": "sqlite",
            "path": str(settings.db_path),
            "jobs": job_count,
            "applications": app_count,
        },
        "ollama": {**ollama, "configured_model": ollama_model},
        "playwright": playwright_status(),
        "auth_enabled": bool(settings.api_auth_token),
    }


@router.get("/stats")
def get_stats() -> dict[str, Any]:
    with db_session() as conn:
        job_counts = {
            r["status"]: r["cnt"]
            for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall()
        }
        app_counts = {
            r["status"]: r["cnt"]
            for r in conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM applications GROUP BY status"
            ).fetchall()
        }
        total_jobs = sum(job_counts.values())
        total_apps = sum(app_counts.values())
        avg_score_row = conn.execute(
            "SELECT ROUND(AVG(match_score), 1) AS avg_score FROM jobs WHERE match_score IS NOT NULL"
        ).fetchone()
        recent_runs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM agent_runs ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
        recent_apps = [
            dict(r)
            for r in conn.execute(
                """
                SELECT a.id, j.company, j.title, a.status, j.match_score, a.updated_at
                FROM applications a
                JOIN jobs j ON j.id = a.job_id
                ORDER BY a.updated_at DESC
                LIMIT 6
                """
            ).fetchall()
        ]
    backups = list_backups()
    return {
        "total_jobs": total_jobs,
        "total_applications": total_apps,
        "avg_match_score": avg_score_row["avg_score"] or 0,
        "jobs_by_status": job_counts,
        "applications_by_status": app_counts,
        "backup_count": len(backups),
        "last_backup_at": backups[0]["created_at"] if backups else None,
        "recent_runs": recent_runs,
        "recent_applications": recent_apps,
    }


@router.get("/runs")
def list_runs() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 50").fetchall()
        return [dict(r) for r in rows]


@router.get("/settings")
async def get_settings() -> dict[str, Any]:
    with db_session() as conn:
        ollama_url = get_setting(conn, "ollama_base_url", settings.ollama_base_url)
        ollama_model = get_setting(conn, "ollama_model", settings.ollama_model)
        auto_score = get_setting(conn, "auto_score_on_discover", "true").lower() == "true"
        llm_provider = get_setting(conn, "llm_provider", "ollama")
        llm_api_base_url = get_setting(conn, "llm_api_base_url", "")
        has_api_key = bool(get_setting(conn, "llm_api_key", ""))
    ollama = await check_ollama(ollama_url)
    return {
        "ollama_base_url": ollama_url,
        "ollama_model": ollama_model,
        "auto_score_on_discover": auto_score,
        "llm_provider": llm_provider,
        "llm_api_base_url": llm_api_base_url,
        "llm_api_key_set": has_api_key,
        "ollama_status": ollama,
        "playwright": playwright_status(),
        "data_dir": str(settings.resolved_data_dir),
        "auth_enabled": bool(settings.api_auth_token),
        "cors_origins": settings.cors_origin_list,
    }


@router.put("/settings")
async def update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    with db_session() as conn:
        if payload.ollama_base_url is not None:
            set_setting(conn, "ollama_base_url", payload.ollama_base_url.strip())
        if payload.ollama_model is not None:
            set_setting(conn, "ollama_model", payload.ollama_model.strip())
        if payload.auto_score_on_discover is not None:
            set_setting(conn, "auto_score_on_discover", "true" if payload.auto_score_on_discover else "false")
        if payload.llm_provider is not None:
            set_setting(conn, "llm_provider", payload.llm_provider)
        if payload.llm_api_base_url is not None:
            set_setting(conn, "llm_api_base_url", payload.llm_api_base_url.strip())
        if payload.llm_api_key is not None and payload.llm_api_key.strip() != "":
            set_setting(conn, "llm_api_key", payload.llm_api_key.strip())
    return await get_settings()


@router.get("/documents/{category}/{filename}")
def download_document(category: str, filename: str):
    try:
        path = resolve_doc_path(category, filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid document path")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")
    return FileResponse(path=str(path), filename=path.name)


@router.get("/exports/csv")
def export_csv():
    with db_session() as conn:
        data = build_applications_csv(conn)
    return Response(
        content=data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=job_applications.csv"},
    )


@router.get("/exports/xlsx")
def export_xlsx():
    with db_session() as conn:
        data = build_xlsx(conn)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=job_applications.xlsx"},
    )


@router.get("/backups")
def get_backups() -> list[dict[str, Any]]:
    return list_backups()


@router.post("/backups/run", status_code=201)
def run_backup() -> dict[str, Any]:
    path = backup_sqlite()
    return {
        "filename": path.name,
        "path": str(path),
        "size_bytes": path.stat().st_size,
    }
