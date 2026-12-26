from __future__ import annotations

import importlib.util
import re
import threading
from pathlib import Path
from typing import Any

from app.db import db_session, utc_now
from app.services.storage import resolve_relative_key, save_bytes

CONFIRM_TEXT_RE = re.compile(
    r"(thank you for applying|application (?:has been )?(?:received|submitted)|"
    r"successfully submitted|we(?:'ve| have) received your application)",
    re.IGNORECASE,
)

SKIP_FIELD_RE = re.compile(
    r"(password|captcha|recaptcha|turnstile|card|cvv|ssn|aadhaar|pan number|otp)",
    re.IGNORECASE,
)


def playwright_status() -> dict[str, Any]:
    installed = importlib.util.find_spec("playwright") is not None
    return {
        "installed": installed,
        "setup_hint": (
            ""
            if installed
            else "Run: .\\.venv\\Scripts\\python.exe -m pip install -r requirements-optional.txt && .\\.venv\\Scripts\\python.exe -m playwright install chromium"
        ),
    }


def _norm_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", text.lower()) if t not in {"your", "what", "the", "with", "for", "are", "you", "this"}}


def _match_qa_answer(label: str, answers: list[dict[str, str]]) -> str:
    low = label.lower()
    label_tokens = _norm_tokens(label)
    if not label_tokens:
        return ""
    best = ""
    best_score = 0
    for item in answers:
        q = str(item.get("question_text") or "")
        a = str(item.get("answer_text") or "").strip()
        if not a or a.startswith("[PLEASE FILL"):
            continue
        q_low = q.lower()
        if q_low in low or low in q_low:
            return a
        q_tokens = _norm_tokens(f"{item.get('question_key', '')} {q}")
        overlap = len(label_tokens & q_tokens)
        if overlap >= 2 and overlap > best_score:
            best_score = overlap
            best = a
    return best


def _fill_qa_fields_by_label(page, qa_entries: list[dict[str, str]]) -> list[tuple[str, str]]:
    """Best-effort label-based Q&A filling on Greenhouse/Lever/Ashby/generic forms."""
    filled_pairs: list[tuple[str, str]] = []
    if not qa_entries:
        return filled_pairs
    try:
        candidates = page.locator("input[type='text'], input[type='url'], input[type='number'], textarea")
        count = min(candidates.count(), 40)
    except Exception:
        return filled_pairs

    for idx in range(count):
        try:
            el = candidates.nth(idx)
            if not el.is_visible(timeout=200):
                continue
            current = (el.input_value(timeout=200) or "").strip()
            if current:
                continue
            meta = el.evaluate(
                """(node) => {
                    const id = node.id;
                    let label = node.getAttribute('aria-label') || node.getAttribute('placeholder') || '';
                    if (id) {
                        const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                        if (lbl && lbl.innerText) label = lbl.innerText + ' ' + label;
                    }
                    const wrapper = node.closest('label, .field, .application-question, [data-field]');
                    if (!label && wrapper && wrapper.innerText) label = wrapper.innerText.slice(0, 180);
                    return (label + ' ' + (node.name || '')).trim();
                }"""
            )
            if not meta or SKIP_FIELD_RE.search(meta):
                continue
            answer = _match_qa_answer(meta, qa_entries)
            if answer:
                el.fill(answer, timeout=1200)
                filled_pairs.append((meta[:120], answer))
        except Exception:
            continue
    return filled_pairs


def _highlight_submit_button(page) -> None:
    """Visually outline the Submit button so the user spots it immediately after reviewing."""
    try:
        page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button, input[type="submit"]'));
                for (const b of btns) {
                    const txt = (b.innerText || b.value || '').toLowerCase();
                    if (txt.includes('submit application') || txt === 'submit' || txt.includes('apply now')) {
                        b.style.outline = '3px solid #22c55e';
                        b.style.outlineOffset = '3px';
                        break;
                    }
                }
            }"""
        )
    except Exception:
        pass


def _fill_common_fields(
    page,
    profile: dict[str, Any],
    cover_letter_text: str,
    resume_path: Path | None,
    cover_path: Path | None,
    qa_entries: list[dict[str, str]],
) -> tuple[int, list[tuple[str, str]]]:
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
        (["input[name*='linkedin' i]", "input[id*='linkedin' i]", "input[aria-label*='linkedin' i]"], profile.get("linkedin_url", "")),
        (["input[name*='github' i]", "input[id*='github' i]", "input[aria-label*='github' i]"], profile.get("github_url", "")),
        (["input[name*='portfolio' i]", "input[name*='website' i]", "input[aria-label*='portfolio' i]"], profile.get("portfolio_url", "")),
        (["input[name*='location' i]", "input[name*='city' i]", "input[aria-label*='location' i]"], profile.get("location", "")),
        (["textarea[name*='cover' i]", "textarea[id*='cover' i]", "textarea[name*='comments' i]"], cover_letter_text),
    ]

    for selectors, value in field_rules:
        if not value:
            continue
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible(timeout=400):
                    if not (loc.input_value(timeout=400) or "").strip():
                        loc.fill(value, timeout=1500)
                        filled += 1
                        break
            except Exception:
                continue

    if resume_path and resume_path.is_file():
        for sel in [
            "input[type='file'][name*='resume' i]",
            "input[type='file'][id*='resume' i]",
            "input[type='file'][data-testid*='resume' i]",
            "input[type='file']",
        ]:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0:
                    loc.set_input_files(str(resume_path), timeout=2000)
                    filled += 1
                    break
            except Exception:
                continue

    if cover_path and cover_path.is_file():
        for sel in [
            "input[type='file'][name*='cover' i]",
            "input[type='file'][id*='cover' i]",
        ]:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0:
                    loc.set_input_files(str(cover_path), timeout=2000)
                    filled += 1
                    break
            except Exception:
                continue

    qa_filled = _fill_qa_fields_by_label(page, qa_entries)
    filled += len(qa_filled)
    _highlight_submit_button(page)
    return filled, qa_filled


def _run_single_app(browser, item: dict[str, Any]) -> dict[str, Any]:
    app_id = item["app_id"]
    url = item["url"]
    resume_path = resolve_relative_key(item.get("resume_rel", ""))
    cover_path = resolve_relative_key(item.get("cover_rel", ""))

    context = browser.new_context(viewport={"width": 1280, "height": 880})
    page = context.new_page()
    submitted_detected = False
    screenshot_bytes: bytes | None = None
    filled = 0

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1800)

        filled, _ = _fill_common_fields(
            page,
            item["profile"],
            item.get("cover_letter_text", ""),
            resume_path,
            cover_path,
            item.get("qa_entries", []),
        )

        last_url = ""
        while not page.is_closed():
            cur_url = page.url
            if cur_url != last_url:
                last_url = cur_url
                try:
                    screenshot_bytes = page.screenshot(full_page=False)
                except Exception:
                    pass
            try:
                body_snippet = page.locator("body").inner_text(timeout=500)[:2000]
                if CONFIRM_TEXT_RE.search(body_snippet):
                    submitted_detected = True
                    try:
                        screenshot_bytes = page.screenshot(full_page=False)
                    except Exception:
                        pass
            except Exception:
                pass
            page.wait_for_timeout(2000)
    except Exception:
        pass
    finally:
        try:
            context.close()
        except Exception:
            pass

    evidence_key = ""
    if screenshot_bytes:
        evidence_key, _ = save_bytes("evidence", f"app_{app_id}_session.png", screenshot_bytes)

    now = utc_now()
    with db_session() as conn:
        if evidence_key:
            conn.execute(
                """
                UPDATE applications
                SET evidence_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (evidence_key, now, app_id),
            )
        if submitted_detected:
            old = conn.execute("SELECT status, job_id FROM applications WHERE id = ?", (app_id,)).fetchone()
            if old and old["status"] not in {"submitted", "interview", "offer"}:
                conn.execute(
                    "UPDATE applications SET status = 'submitted', applied_at = COALESCE(applied_at, ?), updated_at = ? WHERE id = ?",
                    (now, now, app_id),
                )
                conn.execute(
                    "UPDATE jobs SET status = 'applied', updated_at = ? WHERE id = ?",
                    (now, old["job_id"]),
                )
                conn.execute(
                    "INSERT INTO status_history (application_id, old_status, new_status, note, changed_at) VALUES (?, ?, 'submitted', ?, ?)",
                    (app_id, old["status"], "Auto-detected confirmation page after manual submit", now),
                )

    return {
        "app_id": app_id,
        "filled": filled,
        "evidence_key": evidence_key,
        "submitted_detected": submitted_detected,
    }


def _run_queue_worker(items: list[dict[str, Any]], run_label: str) -> None:
    started = utc_now()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_runs (run_type, status, items_processed, summary, started_at)
            VALUES (?, 'running', 0, ?, ?)
            """,
            (run_label, f"Launching Playwright Smart Auto-Fill for {len(items)} application(s)...", started),
        )
        run_id = cur.lastrowid

    try:
        from playwright.sync_api import sync_playwright

        total_filled = 0
        total_submitted = 0
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            try:
                for item in items:
                    res = _run_single_app(browser, item)
                    total_filled += res["filled"]
                    if res["submitted_detected"]:
                        total_submitted += 1
            finally:
                try:
                    browser.close()
                except Exception:
                    pass

        with db_session() as conn:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = 'completed', items_processed = ?, summary = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    len(items),
                    f"Assisted {len(items)} app(s): {total_filled} field(s) auto-filled, {total_submitted} confirmation(s) detected.",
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
                (str(exc), f"Playwright assist failed: {str(exc)[:120]}", utc_now(), run_id),
            )


def launch_assist_session(
    app_id: int,
    url: str,
    profile: dict[str, Any],
    cover_letter_text: str,
    resume_rel: str,
    cover_rel: str,
    qa_entries: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    status = playwright_status()
    if not status["installed"]:
        raise RuntimeError(status["setup_hint"])
    item = {
        "app_id": app_id,
        "url": url,
        "profile": profile,
        "cover_letter_text": cover_letter_text,
        "resume_rel": resume_rel,
        "cover_rel": cover_rel,
        "qa_entries": qa_entries or [],
    }
    thread = threading.Thread(target=_run_queue_worker, args=([item], "playwright_assist"), daemon=True)
    thread.start()
    return {
        "started": True,
        "message": (
            "Chromium opened with Smart Auto-Fill (contact info, PDFs, matching Q&A fields). "
            "The Submit button is outlined in green — review, handle any login/CAPTCHA, click Submit, "
            "and close the window to capture evidence."
        ),
    }


def launch_assist_queue(items: list[dict[str, Any]]) -> dict[str, Any]:
    status = playwright_status()
    if not status["installed"]:
        raise RuntimeError(status["setup_hint"])
    if not items:
        raise RuntimeError("No applications ready for assisted apply.")
    thread = threading.Thread(target=_run_queue_worker, args=(items, "playwright_queue"), daemon=True)
    thread.start()
    return {
        "started": True,
        "queued": len(items),
        "message": (
            f"Started Smart Auto-Fill queue for {len(items)} application(s). "
            "Each tab opens pre-filled — review & submit (or skip), close the window, and the next app opens automatically."
        ),
    }
