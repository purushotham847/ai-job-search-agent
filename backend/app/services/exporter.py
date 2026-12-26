from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.config import settings


def _fetch_export_rows(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    jobs = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, company, title, location, work_mode, source, source_url,
                   match_score, scoring_mode, status, discovered_at
            FROM jobs
            ORDER BY discovered_at DESC
            """
        ).fetchall()
    ]
    apps = [
        dict(r)
        for r in conn.execute(
            """
            SELECT a.id, j.company, j.title, j.location, j.source_url, j.match_score,
                   a.status, a.applied_at, a.resume_version, a.resume_path,
                   a.cover_letter_path, a.confirmation_ref, a.evidence_path,
                   a.notes, a.updated_at
            FROM applications a
            JOIN jobs j ON j.id = a.job_id
            ORDER BY a.updated_at DESC
            """
        ).fetchall()
    ]
    answers = [
        dict(r)
        for r in conn.execute(
            """
            SELECT aa.application_id, j.company, j.title, aa.question_text,
                   aa.answer_text, aa.source, aa.updated_at
            FROM application_answers aa
            JOIN applications a ON a.id = aa.application_id
            JOIN jobs j ON j.id = a.job_id
            ORDER BY aa.application_id DESC, aa.id ASC
            """
        ).fetchall()
    ]
    return jobs, apps, answers


def build_applications_csv(conn: sqlite3.Connection) -> bytes:
    _, apps, _ = _fetch_export_rows(conn)
    out = io.StringIO()
    fields = [
        "id", "company", "title", "location", "source_url", "match_score",
        "status", "applied_at", "resume_version", "resume_path",
        "cover_letter_path", "confirmation_ref", "evidence_path", "notes", "updated_at",
    ]
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    for row in apps:
        writer.writerow({k: row.get(k, "") for k in fields})
    return out.getvalue().encode("utf-8-sig")


def _write_sheet(ws, title: str, rows: list[dict[str, Any]], headers: list[str]) -> None:
    ws.title = title
    ws.append(headers)
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for r in rows:
        ws.append([r.get(h, "") for h in headers])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for idx, col in enumerate(headers, start=1):
        max_len = max([len(col)] + [len(str(r.get(col, ""))) for r in rows[:200]])
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = min(max_len + 3, 48)


def build_xlsx(conn: sqlite3.Connection) -> bytes:
    jobs, apps, answers = _fetch_export_rows(conn)
    wb = Workbook()
    _write_sheet(
        wb.active,
        "Applications",
        apps,
        [
            "id", "company", "title", "location", "source_url", "match_score",
            "status", "applied_at", "resume_version", "resume_path",
            "cover_letter_path", "confirmation_ref", "evidence_path", "notes", "updated_at",
        ],
    )
    _write_sheet(
        wb.create_sheet(),
        "Submitted_Answers",
        answers,
        ["application_id", "company", "title", "question_text", "answer_text", "source", "updated_at"],
    )
    _write_sheet(
        wb.create_sheet(),
        "Jobs",
        jobs,
        [
            "id", "company", "title", "location", "work_mode", "source",
            "source_url", "match_score", "scoring_mode", "status", "discovered_at",
        ],
    )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def list_backups() -> list[dict[str, Any]]:
    settings.ensure_dirs()
    items = []
    for p in sorted(settings.backups_dir.glob("*.db"), reverse=True):
        stat = p.stat()
        items.append(
            {
                "filename": p.name,
                "size_bytes": stat.st_size,
                "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
            }
        )
    return items
