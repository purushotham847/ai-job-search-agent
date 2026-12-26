from __future__ import annotations

import importlib.util
import threading
from pathlib import Path
from typing import Any

from app.db import db_session, utc_now
from app.services.storage import resolve_relative_key, save_bytes


def playwright_status() -> dict[str, Any]:
    installed = importlib.util.find_spec("playwright") is not None
    return {
        "installed": installed,
        "setup_hint": (
            ""
            if installed
            else "Run: pip install playwright && playwright install chromium"
        ),
    }


def _fill_common_fields(page, profile: dict[str, Any], cover_letter_text: str, resume_path: Path | None, cover_path: Path | None) -> int:
    """Best-effort pre-fill of standard inputs; never submits automatically."""
    filled = 0
    full_name = profile.get("full_name", "")
    first_name = full_name.split(" ")[0] if full_name else ""
    last_name = " ".join(full_name.split(" ")[1:]) if " " in full_name else ""

    field_rules = [
        (["input[name*='first' i]", "input[id*='first' i]", "input[autocomplete='given-name']"], first_name),
        (["input[name*='last' i]", "input[id*='last' i]", "input[autocomplete='family-name']"], last_name),
        (["input[name='name' i]", "input[id*='full_name' i]", "input[autocomplete='name']"], full_name),
        (["input[type='email']", "input[name*='email' i]"], profile.get("email", "")),
        (["input[type='tel']", "input[name*='phone' i]"], profile.get("phone", "")),
        (["input[name*='linkedin' i]", "input[id*='linkedin' i]"], profile.get("linkedin_url", "")),
        (["input[name*='github' i]", "input[id*='github' i]"], profile.get("github_url", "")),
        (["input[name*='portfolio' i]", "input[name*='website' i]"], profile.get("portfolio_url", "")),
        (["input[name*='location' i]", "input[name*='city' i]"], profile.get("location", "")),
        (["textarea[name*='cover' i]", "textarea[id*='cover' i]"], cover_letter_text),
    ]

    for selectors, value in field_rules:
        if not value:
            continue
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible(timeout=500):
                    if not (loc.input_value(timeout=500) or "").strip():
                        loc.fill(value, timeout=1500)
                        filled += 1
                        break
            except Exception:
                continue

    if resume_path and resume_path.is_file():
        for sel in ["input[type='file'][name*='resume' i]", "input[type='file'][id*='resume' i]", "input[type='file']"]:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0:
                    loc.set_input_files(str(resume_path), timeout=2000)
                    filled += 1
                    break
            except Exception:
                continue

    if cover_path and cover_path.is_file():
        for sel in ["input[type='file'][name*='cover' i]", "input[type='file'][id*='cover' i]"]:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0:
                    loc.set_input_files(str(cover_path), timeout=2000)
                    filled += 1
                    break
            except Exception:
                continue

    return filled


def _run_assist_worker(app_id: int, url: str, profile: dict[str, Any], cover_letter_text: str, resume_rel: str, cover_rel: str) -> None:
    started = utc_now()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_runs (run_type, status, items_processed, summary, started_at)
            VALUES (?, 'running', 0, ?, ?)
            """,
            ("playwright_assist", f"Opening browser for application #{app_id}", started),
        )
        run_id = cur.lastrowid

    try:
        from playwright.sync_api import sync_playwright

        resume_path = resolve_relative_key(resume_rel)
        cover_path = resolve_relative_key(cover_rel)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)

            filled = _fill_common_fields(page, profile, cover_letter_text, resume_path, cover_path)

            # Wait for the user to review, solve any CAPTCHA/login, submit manually,
            # and close the browser window when done. Capture lightweight viewport
            # snapshots gently so CPU stays near zero while the user interacts.
            screenshot_bytes: bytes | None = None
            last_url = ""
            try:
                while not page.is_closed():
                    current_url = page.url
                    if current_url != last_url:
                        last_url = current_url
                        try:
                            screenshot_bytes = page.screenshot(full_page=False)
                        except Exception:
                            pass
                    page.wait_for_timeout(2000)
            except Exception:
                pass
            finally:
                try:
                    browser.close()
                except Exception:
                    pass

        evidence_key = ""
        if screenshot_bytes:
            evidence_key, _ = save_bytes("evidence", f"app_{app_id}_session.png", screenshot_bytes)
            with db_session() as conn:
                conn.execute(
                    """
                    UPDATE applications
                    SET evidence_path = CASE WHEN evidence_path = '' THEN ? ELSE evidence_path END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (evidence_key, utc_now(), app_id),
                )

        with db_session() as conn:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = 'completed', items_processed = ?, summary = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    filled,
                    f"Pre-filled {filled} field(s) for app #{app_id}. "
                    + (f"Saved screenshot: {evidence_key}" if evidence_key else "Session closed."),
                    utc_now(),
                    run_id,
                ),
            )
    except Exception as exc:
        with db_session() as conn:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = 'failed', error_log = ?, summary = ?, finished_at = ?
                WHERE id = ?
                """,
                (str(exc), f"Playwright assist failed for app #{app_id}", utc_now(), run_id),
            )


def launch_assist_session(
    app_id: int,
    url: str,
    profile: dict[str, Any],
    cover_letter_text: str,
    resume_rel: str,
    cover_rel: str,
) -> dict[str, Any]:
    status = playwright_status()
    if not status["installed"]:
        raise RuntimeError(status["setup_hint"])
    thread = threading.Thread(
        target=_run_assist_worker,
        args=(app_id, url, profile, cover_letter_text, resume_rel, cover_rel),
        daemon=True,
    )
    thread.start()
    return {
        "started": True,
        "message": "Chromium opened for assisted application. Review all fields, handle any login/CAPTCHA, submit manually, and close the window to save the latest screenshot.",
    }
