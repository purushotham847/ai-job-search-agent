"""Self-contained smoke test for core SQLite, storage, export, discovery & scoring modules."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import types
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

# Allow running core checks even before optional FastAPI/httpx dependencies are installed.
if "pydantic_settings" not in sys.modules:
    try:
        import pydantic_settings  # noqa: F401
    except ImportError:
        m = types.ModuleType("pydantic_settings")

        class SettingsConfigDict(dict):
            pass

        class BaseSettings:
            def __init__(self, **kw):
                for k, v in kw.items():
                    setattr(self, k, v)

        m.BaseSettings = BaseSettings
        m.SettingsConfigDict = SettingsConfigDict
        sys.modules["pydantic_settings"] = m

if "httpx" not in sys.modules:
    try:
        import httpx  # noqa: F401
    except ImportError:
        sys.modules["httpx"] = types.ModuleType("httpx")


def main() -> None:
    import app.config as cfg

    with tempfile.TemporaryDirectory() as tmp:
        cfg.settings.data_dir = tmp

        from app.db import backup_sqlite, db_session, init_db, utc_now
        from app.agent.playwright_assist import _match_qa_answer
        from app.services.auto_discover import (
            CURATED_PUBLIC_ATS_BOARDS,
            _normalize_arbeitnow,
            _normalize_ashby_board,
            _normalize_greenhouse_board,
            _normalize_himalayas,
            _normalize_hn_algolia,
            _normalize_jobicy,
            _normalize_lever_board,
            _normalize_remoteok,
            _normalize_remotive,
            _normalize_rss,
            _normalize_workingnomads,
            build_search_queries,
            matches_resume_relevance,
        )
        from app.services.discovery import detect_work_mode, strip_html
        from app.services.exporter import build_applications_csv, build_xlsx
        from app.services.location_filter import DEFAULT_LOCATION_POLICY, evaluate_location_match
        from app.services.ollama import heuristic_score, verify_grounded_tailoring
        from app.services.resume_parser import (
            build_qa_seed_entries,
            merge_into_empty_profile,
            parse_resume_deterministic,
        )
        from app.services.storage import resolve_doc_path, save_bytes

        init_db()
        with db_session() as conn:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert mode.lower() == "wal", f"Expected WAL mode, got {mode}"

            now = utc_now()
            skills = ["Python", "FastAPI", "SQL", "React"]
            conn.execute(
                "UPDATE profile SET full_name=?, skills_json=?, target_roles=? WHERE id=1",
                ("Alex Dev", json.dumps(skills), "Backend Engineer"),
            )
            cur = conn.execute(
                """
                INSERT INTO jobs (company, title, location, work_mode, source, source_url,
                                  description, status, discovered_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "Acme",
                    "Python Backend Engineer",
                    "Remote",
                    "remote",
                    "manual",
                    "https://example.com/job/1",
                    "Looking for Python, FastAPI, Docker, and SQL experience.",
                    "new",
                    now,
                    now,
                ),
            )
            job_id = cur.lastrowid

            score = heuristic_score(
                {"skills": skills, "target_roles": "Backend Engineer", "master_resume_text": ""},
                {
                    "title": "Python Backend Engineer",
                    "location": "Remote",
                    "description": "Looking for Python, FastAPI, Docker, and SQL experience.",
                },
            )
            assert 50 <= score["match_score"] <= 100, score
            assert "Python" in score["matched_skills"] and "docker" in score["missing_skills"], score

            cur2 = conn.execute(
                "INSERT INTO applications (job_id, status, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (job_id, "submitted", now, now),
            )
            app_id = cur2.lastrowid
            conn.execute(
                """
                INSERT INTO application_answers
                (application_id, question_text, answer_text, source, created_at, updated_at)
                VALUES (?,?,?,?,?,?)
                """,
                (app_id, "Notice period?", "30 days", "bank", now, now),
            )
            csv_bytes = build_applications_csv(conn)
            xlsx_bytes = build_xlsx(conn)
            assert b"Acme" in csv_bytes and len(xlsx_bytes) > 1500

        # Path traversal guard
        rel, fname = save_bytes("resumes", "../../evil test.pdf", b"%PDF-1.4 test")
        assert ".." not in rel and resolve_doc_path("resumes", fname).is_file()
        try:
            resolve_doc_path("resumes", "../applications.db")
            raise AssertionError("Traversal should have raised ValueError")
        except ValueError:
            pass

        # Safe online backup API
        bk = backup_sqlite()
        chk = sqlite3.connect(str(bk))
        try:
            assert chk.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1
        finally:
            chk.close()

        # HTML stripping & work-mode detection
        title, text = strip_html(
            "<html><title>Eng Role</title><script>bad()</script>"
            "<body><h1>Role</h1><p>Remote Python job</p></body></html>"
        )
        assert title == "Eng Role" and "bad()" not in text and detect_work_mode(text) == "remote"

        # Deterministic resume parser, structured sections & Q&A seeding
        sample_resume = (
            "Purushotham BM\n"
            "Full-Stack Python Developer\n"
            "Bengaluru, India | puru.dev@example.com | +91 98765 43210\n"
            "linkedin.com/in/puru-dev | github.com/puru-dev | https://puru.dev\n"
            "Summary\n"
            "Software engineer with 3+ years of experience building web apps.\n"
            "Experience\n"
            "Backend Engineer at ExampleCorp (2022-2025)\n"
            "Education\n"
            "B.E. Computer Science, VTU\n"
            "Projects\n"
            "AI Job Agent - FastAPI, Next.js, SQLite\n"
            "Skills: Python, FastAPI, React, Next.js, SQLite, Docker, Playwright\n"
        )
        parsed = parse_resume_deterministic(sample_resume)
        assert parsed["full_name"] == "Purushotham BM", parsed
        assert parsed["email"] == "puru.dev@example.com", parsed
        assert parsed["location"] == "Bengaluru, India", parsed
        assert parsed["headline"] == "Full-Stack Python Developer", parsed
        assert parsed["linkedin_url"] == "https://linkedin.com/in/puru-dev", parsed
        assert parsed["github_url"] == "https://github.com/puru-dev", parsed
        assert parsed["portfolio_url"] == "https://puru.dev", parsed
        assert "Python" in parsed["skills"] and "FastAPI" in parsed["skills"], parsed
        assert parsed["structured_resume"]["years_experience"] == "3+ years", parsed
        assert len(parsed["structured_resume"]["education"]) == 1, parsed
        assert len(parsed["structured_resume"]["projects"]) >= 1, parsed

        merged, filled = merge_into_empty_profile(
            {
                "full_name": "Existing Name",
                "email": "",
                "phone": "",
                "location": "",
                "headline": "",
                "summary": "",
                "linkedin_url": "",
                "github_url": "",
                "portfolio_url": "",
                "target_roles": "",
                "target_locations": "Bangalore, India (onsite/hybrid); Remote anywhere",
                "skills": ["SQL"],
                "preferences": {"location_policy": DEFAULT_LOCATION_POLICY},
            },
            parsed,
        )
        assert merged["full_name"] == "Existing Name"
        assert merged["email"] == "puru.dev@example.com"
        assert "SQL" in merged["skills"] and "Python" in merged["skills"]
        assert "full_name" not in filled and "email" in filled and "skills" in filled and "structured_resume" in filled

        seeds = build_qa_seed_entries(merged)
        seed_keys = {s["question_key"] for s in seeds}
        assert {"preferred_work_location", "years_of_experience", "education_background", "key_skills"} <= seed_keys, seed_keys

        # 3-Tier Location Priority: P1 Bengaluru -> P2 Remote (Global/India) -> P3 Other India
        p1_onsite = evaluate_location_match({"location": "Bangalore, India", "work_mode": "onsite", "title": "SDE"}, DEFAULT_LOCATION_POLICY)
        assert p1_onsite["matches"] is True and p1_onsite["priority_tier"] == 1, p1_onsite
        p1_hybrid = evaluate_location_match({"location": "Bengaluru", "work_mode": "hybrid", "title": "Backend Eng"}, DEFAULT_LOCATION_POLICY)
        assert p1_hybrid["matches"] is True and p1_hybrid["priority_tier"] == 1, p1_hybrid
        p2_ww = evaluate_location_match({"location": "Remote - Worldwide", "work_mode": "unknown", "title": "Developer"}, DEFAULT_LOCATION_POLICY)
        assert p2_ww["matches"] is True and p2_ww["priority_tier"] == 2, p2_ww
        p2_any = evaluate_location_match({"location": "Remote (Anywhere in the World)", "work_mode": "remote", "title": "Dev"}, DEFAULT_LOCATION_POLICY)
        assert p2_any["matches"] is True and p2_any["priority_tier"] == 2, p2_any
        p2_asia = evaluate_location_match({"location": "Remote (Asia)", "work_mode": "remote", "title": "AI Eng"}, DEFAULT_LOCATION_POLICY)
        assert p2_asia["matches"] is True and p2_asia["priority_tier"] == 2, p2_asia
        p2_apac = evaluate_location_match({"location": "Remote - APAC, EMEA, LATAM, Canada, USA", "work_mode": "remote", "title": "Eng"}, DEFAULT_LOCATION_POLICY)
        assert p2_apac["matches"] is True and p2_apac["priority_tier"] == 2, p2_apac
        p3_hyd = evaluate_location_match({"location": "Hyderabad, India", "work_mode": "hybrid", "title": "Engineer"}, DEFAULT_LOCATION_POLICY)
        assert p3_hyd["matches"] is True and p3_hyd["priority_tier"] == 3, p3_hyd
        p3_mum = evaluate_location_match({"location": "Mumbai, India", "work_mode": "hybrid", "title": "Engineer"}, DEFAULT_LOCATION_POLICY)
        assert p3_mum["matches"] is True and p3_mum["priority_tier"] == 3, p3_mum
        # Disabling P3 excludes Mumbai/Hyderabad while keeping P1 & P2
        assert evaluate_location_match({"location": "Mumbai, India", "work_mode": "hybrid", "title": "Engineer"}, {**DEFAULT_LOCATION_POLICY, "allow_other_india_cities": False})["matches"] is False
        # Foreign onsite & region-locked remote rejected
        assert evaluate_location_match({"location": "San Francisco, CA", "work_mode": "onsite", "title": "Engineer"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote (USA, Canada, USA timezones)", "work_mode": "remote", "title": "Rails"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote - Bulgaria, Czechia, Hungary, Ireland, Poland, UK, Ukraine", "work_mode": "remote", "title": "Backend"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote - France, Spain, UK", "work_mode": "remote", "title": "Data"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote - EMEA, LATAM, Canada, USA", "work_mode": "remote", "title": "SRE"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote - UK", "work_mode": "remote", "title": "Actuarial"}, DEFAULT_LOCATION_POLICY)["matches"] is False
        assert evaluate_location_match({"location": "Remote (US Only)", "work_mode": "remote", "title": "PM"}, DEFAULT_LOCATION_POLICY)["matches"] is False

        # Ensure full prose sentences never leak into search queries
        bad_queries = build_search_queries({
            "target_roles": "experience developing Python-based AI pipelines and backend services.",
            "headline": "",
            "skills": ["Python", "JavaScript", "TypeScript", "FastAPI"],
        })
        assert all(len(q.split()) <= 3 for q in bad_queries), bad_queries
        assert "Python" in bad_queries, bad_queries

        # Zero-config resume-driven discovery queries, relevance filter & ALL normalizers
        assert len(CURATED_PUBLIC_ATS_BOARDS) >= 25
        queries = build_search_queries(merged)
        assert len(queries) >= 2, queries
        rel_ok, rel_hits = matches_resume_relevance(
            {"title": "Python Backend Developer", "description": "FastAPI, SQL, Docker"},
            merged,
        )
        assert rel_ok is True and "Python" in rel_hits, (rel_ok, rel_hits)
        rel_no, _ = matches_resume_relevance(
            {"title": "Registered Nurse", "description": "Hospital shift care and patient triage"},
            merged,
        )
        assert rel_no is False
        assert len(_normalize_remotive({"jobs": [{"url": "https://r.test/1", "title": "Py Dev", "company_name": "Co", "candidate_required_location": "Worldwide", "description": "<p>Python</p>"}]})) == 1
        assert len(_normalize_jobicy({"jobs": [{"url": "https://j.test/1", "jobTitle": "Py Dev", "companyName": "Co", "jobGeo": "Anywhere", "jobDescription": "<p>FastAPI</p>"}]})) == 1
        assert len(_normalize_arbeitnow({"data": [{"url": "https://a.test/1", "title": "Py Dev", "company_name": "Co", "location": "Bengaluru", "remote": False, "description": "Python", "tags": ["python"]}]})) == 1
        assert len(_normalize_remoteok([{"legal": "meta"}, {"url": "https://ok.test/1", "position": "Py Dev", "company": "Co", "description": "React Python", "tags": ["python"]}])) == 1
        assert len(_normalize_himalayas({"jobs": [{"applicationLink": "https://h.test/1", "title": "Py Dev", "companyName": "Co", "locationRestrictions": [], "description": "<p>Python</p>"}]})) == 1
        assert len(_normalize_workingnomads([{"url": "https://wn.test/1", "title": "Py Dev", "company_name": "Co", "location": "Anywhere", "description": "Python", "tags": "python"}])) == 1
        assert len(_normalize_rss(b"<rss><channel><item><title>Co: Python Dev</title><link>https://w.test/1</link><description>FastAPI</description></item></channel></rss>", "weworkremotely")) == 1
        assert len(_normalize_rss(b"<rss><channel><item><title>Python Dev</title><link>https://n.test/1</link><description>Remote</description></item></channel></rss>", "nodesk")) == 1
        assert len(_normalize_hn_algolia({"hits": [{"objectID": "1", "story_title": "Ask HN: Who is hiring? (December 2026)", "comment_text": "Acme | Backend Engineer | Bangalore | Python https://acme.test/jobs"}]})) == 1
        assert len(_normalize_greenhouse_board({"jobs": [{"absolute_url": "https://gh.test/1", "title": "SDE", "location": {"name": "Bengaluru"}, "content": "<p>Python</p>"}]}, "Acme", "acme")) == 1
        assert len(_normalize_lever_board([{"hostedUrl": "https://lv.test/1", "text": "Backend", "categories": {"location": "Bengaluru"}, "workplaceType": "hybrid", "descriptionPlain": "Python"}], "Acme", "acme")) == 1
        assert len(_normalize_ashby_board({"jobs": [{"jobUrl": "https://ab.test/1", "title": "AI Eng", "location": "Bengaluru", "isRemote": False, "descriptionPlain": "Python"}]}, "Acme", "acme")) == 1

        # Grounding Critic & Playwright Q&A Matcher
        clean_warn = verify_grounded_tailoring(
            {"skills": ["Python", "FastAPI"], "master_resume_text": "Built APIs with Python and FastAPI for 3 years."},
            {"tailored_summary": "Python and FastAPI developer.", "tailored_bullets": ["3 years building APIs."], "cover_letter_text": ""},
        )
        assert clean_warn == [], clean_warn
        bad_warn = verify_grounded_tailoring(
            {"skills": ["Python"], "master_resume_text": "Built web apps with Python."},
            {"tailored_summary": "Expert in Kubernetes.", "tailored_bullets": ["Improved latency by 45%."], "cover_letter_text": ""},
        )
        assert any("Kubernetes" in w for w in bad_warn) and any("45%" in w for w in bad_warn), bad_warn
        qa_hit = _match_qa_answer(
            "What is your current notice period?",
            [{"question_key": "notice_period", "question_text": "Notice period", "answer_text": "30 days"}],
        )
        assert qa_hit == "30 days", qa_hit

        print("ALL CORE SMOKE TESTS PASSED!")
        print(f"Sample heuristic score: {score}")
        print(f"Parsed resume fields: {filled}")
        print(f"Seeded Q&A keys: {sorted(seed_keys)}")
        print(f"Auto search queries: {queries}")
        print(f"Sanitized queries (from sentence): {bad_queries}")
        print(f"Curated ATS boards verified: {len(CURATED_PUBLIC_ATS_BOARDS)}")
        print(f"Grounding warnings test: {bad_warn}")


if __name__ == "__main__":
    main()
