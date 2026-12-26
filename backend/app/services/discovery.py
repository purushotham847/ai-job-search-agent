from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import settings


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self.parts: list[str] = []
        self.in_title = False
        self.title = ""

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in {"p", "br", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip > 0:
            self._skip -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip > 0:
            return
        if self.in_title:
            self.title += data
        text = data.strip()
        if text:
            self.parts.append(text + " ")


def strip_html(raw: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html.unescape(raw or ""))
    text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return parser.title.strip(), text


def detect_work_mode(text: str, location: str = "") -> str:
    combined = f"{location} {text[:1000]}".lower()
    if "remote" in combined:
        return "remote"
    if "hybrid" in combined:
        return "hybrid"
    if "on-site" in combined or "onsite" in combined:
        return "onsite"
    return "unknown"


async def fetch_url_job(url: str, company_hint: str = "", title_hint: str = "") -> dict[str, Any]:
    parsed_url = urlparse(url)
    if parsed_url.scheme not in {"http", "https"}:
        raise ValueError("URL must start with http:// or https://")
    async with httpx.AsyncClient(
        timeout=settings.discovery_timeout_seconds,
        follow_redirects=True,
        headers={"User-Agent": "AI-Job-Agent-Local/1.0 (+personal job tracker)"},
    ) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        page_title, text = strip_html(resp.text)

    domain = parsed_url.netloc.replace("www.", "")
    company = company_hint.strip() or domain.split(".")[0].replace("-", " ").title()
    title = title_hint.strip() or page_title[:140] or "Job Posting"
    return {
        "company": company,
        "title": title,
        "location": "",
        "work_mode": detect_work_mode(text),
        "source": "url_import",
        "source_url": url.strip(),
        "description": text[:15000],
    }


async def fetch_greenhouse(slug: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug.strip()}/jobs?content=true"
    async with httpx.AsyncClient(timeout=settings.discovery_timeout_seconds) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    jobs = []
    for item in data.get("jobs", [])[:limit]:
        _, desc = strip_html(item.get("content", ""))
        loc = (item.get("location") or {}).get("name", "")
        jobs.append(
            {
                "company": slug.replace("-", " ").title(),
                "title": item.get("title", "Untitled Role"),
                "location": loc,
                "work_mode": detect_work_mode(desc, loc),
                "source": f"greenhouse:{slug}",
                "source_url": item.get("absolute_url", ""),
                "description": desc[:15000],
            }
        )
    return [j for j in jobs if j["source_url"]]


async def fetch_lever(slug: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://api.lever.co/v0/postings/{slug.strip()}?mode=json"
    async with httpx.AsyncClient(timeout=settings.discovery_timeout_seconds) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    jobs = []
    for item in (data if isinstance(data, list) else [])[:limit]:
        loc = (item.get("categories") or {}).get("location", "")
        desc_parts = [item.get("descriptionPlain", "")]
        for lst in item.get("lists", []):
            desc_parts.append(lst.get("text", ""))
            _, lst_body = strip_html(lst.get("content", ""))
            desc_parts.append(lst_body)
        desc = "\n".join(p for p in desc_parts if p).strip()
        jobs.append(
            {
                "company": slug.replace("-", " ").title(),
                "title": item.get("text", "Untitled Role"),
                "location": loc,
                "work_mode": detect_work_mode(desc, loc),
                "source": f"lever:{slug}",
                "source_url": item.get("hostedUrl", ""),
                "description": desc[:15000],
            }
        )
    return [j for j in jobs if j["source_url"]]


async def fetch_ashby(slug: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug.strip()}"
    async with httpx.AsyncClient(timeout=settings.discovery_timeout_seconds) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    jobs = []
    for item in data.get("jobs", [])[:limit]:
        loc = item.get("location", "")
        _, desc = strip_html(item.get("descriptionHtml", "") or item.get("descriptionPlain", ""))
        jobs.append(
            {
                "company": slug.replace("-", " ").title(),
                "title": item.get("title", "Untitled Role"),
                "location": loc,
                "work_mode": "remote" if item.get("isRemote") else detect_work_mode(desc, loc),
                "source": f"ashby:{slug}",
                "source_url": item.get("jobUrl", ""),
                "description": desc[:15000],
            }
        )
    return [j for j in jobs if j["source_url"]]


async def fetch_rss(feed_url: str, source_name: str, limit: int) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=settings.discovery_timeout_seconds, follow_redirects=True) as client:
        resp = await client.get(feed_url)
        resp.raise_for_status()
        xml_bytes = resp.content
    root = ET.fromstring(xml_bytes)
    jobs: list[dict[str, Any]] = []

    # RSS 2.0 items
    items = root.findall(".//item")
    if items:
        for item in items[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            _, desc = strip_html(item.findtext("description") or "")
            if link:
                jobs.append(
                    {
                        "company": source_name,
                        "title": title or "Untitled Role",
                        "location": "",
                        "work_mode": detect_work_mode(desc, title),
                        "source": f"rss:{source_name}",
                        "source_url": link,
                        "description": desc[:15000],
                    }
                )
        return jobs

    # Atom entries
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall("atom:entry", ns)[:limit]:
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        link_el = entry.find("atom:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        content_raw = (
            entry.findtext("atom:content", default="", namespaces=ns)
            or entry.findtext("atom:summary", default="", namespaces=ns)
        )
        _, desc = strip_html(content_raw)
        if link:
            jobs.append(
                {
                    "company": source_name,
                    "title": title or "Untitled Role",
                    "location": "",
                    "work_mode": detect_work_mode(desc, title),
                    "source": f"rss:{source_name}",
                    "source_url": link,
                    "description": desc[:15000],
                }
            )
    return jobs


async def fetch_source(source: dict[str, Any], limit: int | None = None) -> list[dict[str, Any]]:
    cap = limit or settings.max_jobs_per_source
    stype = source["source_type"]
    ident = source["identifier"]
    if stype == "greenhouse":
        return await fetch_greenhouse(ident, cap)
    if stype == "lever":
        return await fetch_lever(ident, cap)
    if stype == "ashby":
        return await fetch_ashby(ident, cap)
    if stype == "rss":
        return await fetch_rss(ident, source["name"], cap)
    raise ValueError(f"Unsupported source_type: {stype}")
