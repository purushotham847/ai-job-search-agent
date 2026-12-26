"""Zero-config, resume-driven job discovery across 35+ verified FREE public sources.

Includes:
- 9 global / remote / India public JSON APIs & RSS feeds (Remotive, Jobicy, Arbeitnow,
  RemoteOK, Himalayas, Working Nomads, We Work Remotely RSS, NoDesk RSS, HN Who is Hiring)
- 29 live public Greenhouse / Lever / Ashby ATS boards verified returning 200 OK with
  active Bengaluru, India, and worldwide-remote openings.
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

# Verified live public ATS boards actively returning 200 OK with Bengaluru / India / global-remote roles.
# Tuple format: (ats_kind, slug, display_name)
CURATED_PUBLIC_ATS_BOARDS: list[tuple[str, str, str]] = [
    # Greenhouse — India / Bengaluru heavy + global remote
    ("greenhouse", "okta", "Okta"),
    ("greenhouse", "zscaler", "Zscaler"),
    ("greenhouse", "databricks", "Databricks"),
    ("greenhouse", "stripe", "Stripe"),
    ("greenhouse", "rubrik", "Rubrik"),
    ("greenhouse", "inmobi", "InMobi"),
    ("greenhouse", "mongodb", "MongoDB"),
    ("greenhouse", "gitlab", "GitLab"),
    ("greenhouse", "twilio", "Twilio"),
    ("greenhouse", "elastic", "Elastic"),
    ("greenhouse", "groww", "Groww"),
    ("greenhouse", "datadog", "Datadog"),
    ("greenhouse", "coinbase", "Coinbase"),
    ("greenhouse", "druva", "Druva"),
    ("greenhouse", "airbnb", "Airbnb"),
    ("greenhouse", "figma", "Figma"),
    ("greenhouse", "canonical", "Canonical"),
    # Lever — Bengaluru / India startups & fintechs
    ("lever", "meesho", "Meesho"),
    ("lever", "paytm", "Paytm"),
    ("lever", "zeta", "Zeta"),
    ("lever", "cred", "CRED"),
    # Ashby — India AI + remote-first engineering companies
    ("ashby", "sarvam", "Sarvam AI"),
    ("ashby", "openai", "OpenAI"),
    ("ashby", "atlan", "Atlan"),
    ("ashby", "notion", "Notion"),
    ("ashby", "elevenlabs", "ElevenLabs"),
    ("ashby", "supabase", "Supabase"),
    ("ashby", "posthog", "PostHog"),
    ("ashby", "linear", "Linear"),
]

AUTO_SOURCE_LABELS: list[str] = [
    "Remotive",
    "Jobicy",
    "Arbeitnow",
    "RemoteOK",
    "Himalayas",
    "Working Nomads",
    "We Work Remotely RSS",
    "NoDesk RSS",
    "Hacker News Who is Hiring",
    f"{len(CURATED_PUBLIC_ATS_BOARDS)} Verified Public ATS Boards (Greenhouse/Lever/Ashby)",
]


def _clean_query_phrase(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9+#.\s-]", " ", raw).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    words = cleaned.split()
    if len(words) > 4 or any(w.lower() in SENTENCE_NOISE_WORDS for w in words):
        return ""
    return cleaned[:32]


def build_search_queries(profile: dict[str, Any], max_queries: int = 5) -> list[str]:
    queries: list[str] = []
    seen: set[str] = set()

    def push(term: str) -> None:
        cleaned = _clean_query_phrase(term)
        low = cleaned.lower()
        if cleaned and len(cleaned) >= 2 and low not in seen:
            seen.add(low)
            queries.append(cleaned)

    for role in str(profile.get("target_roles") or "").split(","):
        if role.strip():
            push(role)
            if len(queries) >= 2:
                break

    headline = str(profile.get("headline") or "").strip()
    if headline and len(queries) < 2:
        push(headline.split("|")[0])

    for skill in profile.get("skills") or []:
        s = str(skill).strip()
        if s and len(s) <= 24:
            push(s)
        if len(queries) >= max_queries:
            break

    if not queries:
        push("python")
        push("software engineer")
        push("backend")

    return queries[:max_queries]


def matches_resume_relevance(job: dict[str, Any], profile: dict[str, Any]) -> tuple[bool, list[str]]:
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


def _normalize_remotive(data: dict[str, Any], limit: int = 40) -> list[dict[str, Any]]:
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


def _normalize_jobicy(data: dict[str, Any], limit: int = 40) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data.get("jobs") or [])[:limit]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("jobDescription") or item.get("jobExcerpt") or ""))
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


def _normalize_arbeitnow(data: dict[str, Any], limit: int = 80) -> list[dict[str, Any]]:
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


def _normalize_remoteok(data: list[Any], limit: int = 60) -> list[dict[str, Any]]:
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


def _normalize_himalayas(data: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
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


def _normalize_workingnomads(data: list[Any], limit: int = 60) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    items = data if isinstance(data, list) else []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        _, desc = strip_html(str(item.get("description") or ""))
        loc = str(item.get("location") or "Anywhere").strip()
        if "remote" not in loc.lower():
            loc = f"Remote ({loc})"
        tags = str(item.get("tags") or "")
        full_desc = f"{desc}\nTags: {tags}".strip() if tags else desc
        jobs.append(
            {
                "company": str(item.get("company_name") or "Unknown").strip(),
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": "remote",
                "source": "auto:workingnomads",
                "source_url": url,
                "description": full_desc[:15000],
            }
        )
    return jobs


def _normalize_rss(xml_bytes: bytes, source_label: str, limit: int = 60) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    jobs: list[dict[str, Any]] = []
    for item in root.findall(".//item")[:limit]:
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        _, desc = strip_html(item.findtext("description") or "")
        if not link:
            continue
        if ":" in raw_title and source_label == "weworkremotely":
            company, title = [p.strip() for p in raw_title.split(":", 1)]
        else:
            company, title = source_label.title(), raw_title or "Untitled Role"
        region = (item.findtext("region") or "").strip()
        loc = f"Remote ({region})" if region else "Remote - Worldwide"
        jobs.append(
            {
                "company": company,
                "title": title,
                "location": loc,
                "work_mode": "remote",
                "source": f"auto:{source_label}",
                "source_url": link,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_hn_algolia(data: dict[str, Any], limit: int = 25) -> list[dict[str, Any]]:
    """Parse Hacker News 'Who is Hiring' comments returned by official Algolia API."""
    jobs: list[dict[str, Any]] = []
    for hit in (data.get("hits") or [])[:limit]:
        raw_html = str(hit.get("comment_text") or "")
        story_title = str(hit.get("story_title") or "").lower()
        if "hiring" not in story_title and "who is hiring" not in story_title:
            continue
        _, text = strip_html(raw_html)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            continue
        header = lines[0]
        parts = [p.strip() for p in header.split("|")]
        company = parts[0][:60] if parts else "HN Startup"
        title = parts[1][:100] if len(parts) > 1 else header[:100]
        loc_hint = " | ".join(parts[1:4]) if len(parts) > 1 else header
        obj_id = hit.get("objectID")
        url_match = re.search(r"https?://[^\s<>)\]]+", text)
        url = url_match.group(0).rstrip(".,;)") if url_match else (
            f"https://news.ycombinator.com/item?id={obj_id}" if obj_id else ""
        )
        if not url:
            continue
        jobs.append(
            {
                "company": company,
                "title": title,
                "location": loc_hint[:140],
                "work_mode": detect_work_mode(text, loc_hint),
                "source": "auto:hn_hiring",
                "source_url": url,
                "description": text[:15000],
            }
        )
    return jobs


def _normalize_greenhouse_board(data: dict[str, Any], company: str, slug: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in data.get("jobs") or []:
        url = str(item.get("absolute_url") or "").strip()
        if not url:
            continue
        loc = str((item.get("location") or {}).get("name") or "").strip()
        _, desc = strip_html(str(item.get("content") or ""))
        jobs.append(
            {
                "company": company,
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": detect_work_mode(desc, loc),
                "source": f"ats:greenhouse:{slug}",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_lever_board(data: Any, company: str, slug: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in (data if isinstance(data, list) else []):
        url = str(item.get("hostedUrl") or "").strip()
        if not url:
            continue
        cats = item.get("categories") or {}
        loc = str(cats.get("location") or "").strip()
        workplace = str(item.get("workplaceType") or "").lower()
        desc_parts = [str(item.get("descriptionPlain") or "")]
        for lst in item.get("lists") or []:
            desc_parts.append(str(lst.get("text") or ""))
            _, lst_body = strip_html(str(lst.get("content") or ""))
            desc_parts.append(lst_body)
        desc = "\n".join(p for p in desc_parts if p).strip()
        wmode = (
            workplace
            if workplace in {"remote", "hybrid", "onsite"}
            else detect_work_mode(desc, loc)
        )
        jobs.append(
            {
                "company": company,
                "title": str(item.get("text") or "Untitled Role").strip(),
                "location": loc,
                "work_mode": wmode,
                "source": f"ats:lever:{slug}",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


def _normalize_ashby_board(data: dict[str, Any], company: str, slug: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for item in data.get("jobs") or []:
        url = str(item.get("jobUrl") or "").strip()
        if not url:
            continue
        loc = str(item.get("location") or "").strip()
        sec_locs = [
            str(sl.get("location") or "")
            for sl in (item.get("secondaryLocations") or [])
            if isinstance(sl, dict) and sl.get("location")
        ]
        all_locs = ", ".join(dict.fromkeys([l for l in [loc, *sec_locs] if l]))
        _, desc = strip_html(str(item.get("descriptionHtml") or item.get("descriptionPlain") or ""))
        workplace = str(item.get("workplaceType") or "").lower()
        wmode = (
            "remote"
            if item.get("isRemote") or workplace == "remote"
            else ("hybrid" if workplace == "hybrid" else detect_work_mode(desc, all_locs))
        )
        jobs.append(
            {
                "company": company,
                "title": str(item.get("title") or "Untitled Role").strip(),
                "location": all_locs,
                "work_mode": wmode,
                "source": f"ats:ashby:{slug}",
                "source_url": url,
                "description": desc[:15000],
            }
        )
    return jobs


async def _fetch_feed(
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
    label: str,
    url: str,
    parser,
) -> tuple[str, list[dict[str, Any]], str]:
    async with sem:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            if parser in ("wwr", "nodesk"):
                return label, _normalize_rss(resp.content, parser), ""
            return label, parser(resp.json()), ""
        except Exception as exc:
            return label, [], f"{label}: {str(exc)[:140]}"


async def _fetch_ats_board(
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
    kind: str,
    slug: str,
    company: str,
) -> tuple[str, list[dict[str, Any]], str]:
    label = f"{kind}:{slug}"
    if kind == "greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    elif kind == "lever":
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    else:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    async with sem:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            if kind == "greenhouse":
                return label, _normalize_greenhouse_board(data, company, slug), ""
            if kind == "lever":
                return label, _normalize_lever_board(data, company, slug), ""
            return label, _normalize_ashby_board(data, company, slug), ""
        except Exception as exc:
            return label, [], f"{label}: {str(exc)[:140]}"


async def discover_jobs_from_resume(
    profile: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str], list[str], dict[str, int]]:
    """Query 9 free public job APIs/RSS + 29 verified public ATS boards concurrently."""
    queries = build_search_queries(profile, max_queries=5)
    primary = quote_plus(queries[0])
    tag1 = quote_plus(re.sub(r"[^a-z0-9-]", "", queries[0].split()[0].lower()) or "python")
    tag2_raw = queries[1].split()[0].lower() if len(queries) > 1 else "developer"
    tag2 = quote_plus(re.sub(r"[^a-z0-9-]", "", tag2_raw) or "developer")

    feed_targets = [
        (f"remotive ({queries[0]})", f"https://remotive.com/api/remote-jobs?search={primary}&limit=40", _normalize_remotive),
        (f"jobicy ({tag1})", f"https://jobicy.com/api/v2/remote-jobs?count=40&tag={tag1}", _normalize_jobicy),
        (f"jobicy ({tag2})", f"https://jobicy.com/api/v2/remote-jobs?count=40&tag={tag2}", _normalize_jobicy),
        ("arbeitnow", "https://www.arbeitnow.com/api/job-board-api", _normalize_arbeitnow),
        ("remoteok", "https://remoteok.com/api", _normalize_remoteok),
        ("himalayas", "https://himalayas.app/jobs/api?limit=50", _normalize_himalayas),
        ("workingnomads", "https://www.workingnomads.com/api/exposed_jobs/", _normalize_workingnomads),
        ("weworkremotely", "https://weworkremotely.com/remote-jobs.rss", "wwr"),
        ("nodesk", "https://nodesk.co/remote-jobs/index.xml", "nodesk"),
        ("hn_bangalore", "https://hn.algolia.com/api/v1/search_by_date?tags=comment&query=Bangalore&hitsPerPage=30", _normalize_hn_algolia),
        ("hn_india_remote", "https://hn.algolia.com/api/v1/search_by_date?tags=comment&query=India+remote&hitsPerPage=30", _normalize_hn_algolia),
    ]
    if len(queries) > 1 and queries[1].lower() != queries[0].lower():
        feed_targets.append(
            (f"remotive ({queries[1]})", f"https://remotive.com/api/remote-jobs?search={quote_plus(queries[1])}&limit=30", _normalize_remotive)
        )

    sem = asyncio.Semaphore(8)
    timeout = httpx.Timeout(max(settings.discovery_timeout_seconds, 20), connect=8.0)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        tasks = [_fetch_feed(sem, client, lbl, url, parser) for lbl, url, parser in feed_targets]
        tasks += [
            _fetch_ats_board(sem, client, kind, slug, company)
            for kind, slug, company in CURATED_PUBLIC_ATS_BOARDS
        ]
        results = await asyncio.gather(*tasks)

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
