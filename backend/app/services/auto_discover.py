"""Zero-config, resume-driven job discovery using free public job APIs & RSS feeds.

No user-configured job sources, logins, paid APIs, or scraping of gated sites required.
"""
from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.config import settings
from app.services.discovery import detect_work_mode, strip_html

USER_AGENT = "AI-Job-Agent-Local/1.0 (+personal local job tracker)"

ROLE_STOPWORDS = {
    "senior", "junior", "lead", "staff", "principal", "associate", "mid", "level",
    "remote", "india", "bangalore", "bengaluru", "hybrid", "onsite", "looking",
    "for", "and", "the", "with", "developer", "engineer", "specialist", "at",
}

SENTENCE_NOISE_WORDS = {
    "experience", "developing", "building", "passionate", "seeking", "looking",
    "skilled", "proficient", "years", "worked", "using", "across", "strong",
}


def _clean_query_phrase(raw: str) -> str:
    """Keep search queries short (1-3 words) so public API tag/search filters actually match."""
    cleaned = re.sub(r"[^a-zA-Z0-9+#.\s-]", " ", raw).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    words = cleaned.split()
    # Reject prose sentences like "experience developing Python-based AI pipelines and backend services."
    if len(words) > 4 or any(w.lower() in SENTENCE_NOISE_WORDS for w in words):
        return ""
    return cleaned[:32]


def build_search_queries(profile: dict[str, Any], max_queries: int = 5) -> list[str]:
    """Derive concise, API-friendly search terms directly from the user's extracted resume & profile."""
    queries: list[str] = []
    seen: set[str] = set()

    def push(term: str) -> None:
        cleaned = _clean_query_phrase(term)
        low = cleaned.lower()
        if cleaned and len(cleaned) >= 2 and low not in seen:
            seen.add(low)
            queries.append(cleaned)

    # 1. Clean short target roles (highest signal)
    for role in str(profile.get("target_roles") or "").split(","):
        if role.strip():
            push(role)
            if len(queries) >= 2:
                break

    # 2. Clean short headline fallback
    headline = str(profile.get("headline") or "").strip()
    if headline and len(queries) < 2:
        push(headline.split("|")[0])

    # 3. Core high-signal skills (always clean short keywords for tag APIs!)
    for skill in profile.get("skills") or []:
        s = str(skill).strip()
        if s and len(s) <= 24:
            push(s)
        if len(queries) >= max_queries:
            break

    # 4. Safe fallback if profile is almost empty
    if not queries:
        push("python")
        push("software engineer")
        push("backend")

    return queries[:max_queries]


def matches_resume_relevance(job: dict[str, Any], profile: dict[str, Any]) -> tuple[bool, list[str]]:
    """Keep only jobs that meaningfully overlap with the candidate's resume skills or target roles."""
    skills = [str(s).strip() for s in (profile.get("skills") or []) if str(s).strip()]
    roles = [_clean_query_phrase(r).lower() for r in str(profile.get("target_roles") or "").split(",")]
    roles = [r for r in roles if r]
    headline = _clean_query_phrase(str(profile.get("headline") or "")).lower()

    if not skills and not roles and not headline:
        return True, []

    haystack = f"{job.get('title', '')} {job.get('description', '')[:3000]}".lower()
    title_low = str(job.get("title") or "").lower()
    hits: list[str] = []

    for s in skills:
        if re.search(rf"(?<![a-zA-Z0-9]){re.escape(s.lower())}(?![a-zA-Z0-9])", haystack):
            hits.append(s)

    role_hit = False
    for r in roles + ([headline] if headline else []):
        tokens = [t for t in re.findall(r"[a-zA-Z0-9+#.]{3,}", r) if t not in ROLE_STOPWORDS]
        if r and r in title_low:
            role_hit = True
            break
        if tokens and all(t in title_low for t in tokens[:2]):
            role_hit = True
            break

    if role_hit or len(hits) >= 2:
        return True, hits[:8]
    if any(
        re.search(rf"(?<![a-zA-Z0-9]){re.escape(h.lower())}(?![a-zA-Z0-9])", title_low)
        for h in hits
    ):
        return True, hits[:8]
    return False, []


def _normalize_remotive(data: dict[str, Any], limit: int = 30) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data.get("jobs") or [])[:limit]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("description") or ""))
        loc = str(item.get("candidate_required_location") or "Remote - Worldwide").strip()
        if "remote" not in loc.lower():
            loc = f"Remote ({loc})"
        jobs.append(
            {
                "company": str(item.get("company_name") or "Unknown").strip(),
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": "remote",
                "source": "auto:remotive",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_jobicy(data: dict[str, Any], limit: int = 30) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data.get("jobs") or [])[:limit]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(
            str(item.get("jobDescription") or item.get("jobExcerpt") or "")
        )
        geo = str(item.get("jobGeo") or "Anywhere").strip()
        jobs.append(
            {
                "company": str(item.get("companyName") or "Unknown").strip(),
                "title": str(item.get("jobTitle") or "Untitled Role").strip(),
                "location": f"Remote - {geo}",
                "work_mode": "remote",
                "source": "auto:jobicy",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_arbeitnow(data: dict[str, Any], limit: int = 40) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data.get("data") or [])[:limit]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("description") or ""))
        loc = str(item.get("location") or "").strip()
        is_remote = bool(item.get("remote"))
        if is_remote and "remote" not in loc.lower():
            loc = f"Remote ({loc})" if loc else "Remote"
        tags = ", ".join(str(t) for t in (item.get("tags") or [])[:8])
        full_desc = f"{desc}\nSkills/Tags: {tags}".strip() if tags else desc
        jobs.append(
            {
                "company": str(item.get("company_name") or "Unknown").strip(),
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": "remote" if is_remote else detect_work_mode(full_desc, loc),
                "source": "auto:arbeitnow",
                "source_url": url,
                "description": full_desc[:15000],
            }
        )
    return jobs


def _normalize_remoteok(data: list[Any], limit: int = 40) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict) or not item.get("position"):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("description") or ""))
        loc = str(item.get("location") or "Remote - Worldwide").strip()
        if "remote" not in loc.lower():
            loc = f"Remote ({loc})"
        tags = ", ".join(str(t) for t in (item.get("tags") or [])[:10])
        full_desc = f"{desc}\nTags: {tags}".strip() if tags else desc
        jobs.append(
            {
                "company": str(item.get("company") or "Unknown").strip(),
                "title": str(item.get("position") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": "remote",
                "source": "auto:remoteok",
                "source_url": url,
                "description": full_desc[:15000],
            }
        )
        if len(jobs) >= limit:
            break
    return jobs


def _normalize_himalayas(data: dict[str, Any], limit: int = 35) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data.get("jobs") or [])[:limit]:
        url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("description") or item.get("excerpt") or ""))
        restrictions = item.get("locationRestrictions") or []
        if isinstance(restrictions, list) and restrictions:
            loc = f"Remote ({', '.join(str(r) for r in restrictions[:6])})"
        else:
            loc = "Remote - Worldwide"
        jobs.append(
            {
                "company": str(item.get("companyName") or "Unknown").strip(),
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": "remote",
                "source": "auto:himalayas",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_wwr_rss(xml_bytes: bytes, limit: int = 40) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    jobs: list[dict[str, Any]] = []
    for item in root.findall(".//item")[:limit]:
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        _, desc = strip_html(item.findtext("description") or "")
        if not link:
            continue
        if ":" in raw_title:
            company, title = [p.strip() for p in raw_title.split(":", 1)]
        else:
            company, title = "Unknown", raw_title or "Untitled Role"
        region = (item.findtext("region") or "").strip()
        loc = f"Remote ({region})" if region else "Remote - Worldwide"
        jobs.append(
            {
                "company": company,
                "title": title,
                "location": loc,
                "work_mode": "remote",
                "source": "auto:weworkremotely",
                "source_url": link,
                "description": desc[:15000],
            }
        )
    return jobs


async def _fetch_feed(
    client: httpx.AsyncClient,
    label: str,
    url: str,
    parser,
) -> tuple[str, list[dict[str, Any]], str]:
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        if parser is _normalize_wwr_rss:
            return label, parser(resp.content), ""
        return label, parser(resp.json()), ""
    except Exception as exc:
        return label, [], f"{label}: {str(exc)[:140]}"


async def discover_jobs_from_resume(
    profile: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str], list[str], dict[str, int]]:
    """Query free public job APIs using clean keywords derived from the candidate's resume."""
    queries = build_search_queries(profile, max_queries=5)
    primary = quote_plus(queries[0])
    # Jobicy expects a single clean lowercase tag word (no punctuation/sentences)
    tag1 = quote_plus(re.sub(r"[^a-z0-9-]", "", queries[0].split()[0].lower()) or "python")
    tag2_raw = queries[1].split()[0].lower() if len(queries) > 1 else "developer"
    tag2 = quote_plus(re.sub(r"[^a-z0-9-]", "", tag2_raw) or "developer")

    targets = [
        (
            f"remotive ({queries[0]})",
            f"https://remotive.com/api/remote-jobs?search={primary}&limit=30",
            _normalize_remotive,
        ),
        (
            f"jobicy ({tag1})",
            f"https://jobicy.com/api/v2/remote-jobs?count=30&tag={tag1}",
            _normalize_jobicy,
        ),
        (
            f"jobicy ({tag2})",
            f"https://jobicy.com/api/v2/remote-jobs?count=30&tag={tag2}",
            _normalize_jobicy,
        ),
        (
            "arbeitnow",
            "https://www.arbeitnow.com/api/job-board-api",
            _normalize_arbeitnow,
        ),
        (
            "remoteok",
            "https://remoteok.com/api",
            _normalize_remoteok,
        ),
        (
            "himalayas",
            "https://himalayas.app/jobs/api?limit=35",
            _normalize_himalayas,
        ),
        (
            "weworkremotely",
            "https://weworkremotely.com/remote-jobs.rss",
            _normalize_wwr_rss,
        ),
    ]

    if len(queries) > 1 and queries[1].lower() != queries[0].lower():
        targets.append(
            (
                f"remotive ({queries[1]})",
                f"https://remotive.com/api/remote-jobs?search={quote_plus(queries[1])}&limit=25",
                _normalize_remotive,
            )
        )

    async with httpx.AsyncClient(
        timeout=settings.discovery_timeout_seconds,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        results = await asyncio.gather(
            *[_fetch_feed(client, label, url, parser) for label, url, parser in targets]
        )

    all_jobs: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    errors: list[str] = []
    counts: dict[str, int] = {}

    for label, items, err in results:
        if err:
            errors.append(err)
            counts[label] = 0
            continue
        counts[label] = len(items)
        for job in items:
            url = job["source_url"]
            if url not in seen_urls:
                seen_urls.add(url)
                all_jobs.append(job)

    return all_jobs, queries, errors, counts
