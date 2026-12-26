from __future__ import annotations

import json
import re
from typing import Any

from app.services.location_filter import DEFAULT_TARGET_LOCATIONS
from app.services.ollama import _ollama_json

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4,5}")
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[a-zA-Z0-9._%-]+/?", re.IGNORECASE)
GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[a-zA-Z0-9-]+/?", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s,;|)\]>]+", re.IGNORECASE)
YEARS_RE = re.compile(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp)", re.IGNORECASE)

SKILL_CATALOG = [
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go", "Rust", "PHP", "Ruby", "Kotlin", "Swift",
    "FastAPI", "Django", "Flask", "Spring Boot", "Node.js", "Express", "React", "Next.js", "Vue", "Angular",
    "HTML", "CSS", "Tailwind CSS", "Bootstrap", "GraphQL", "REST API",
    "SQL", "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Elasticsearch", "Firebase", "Supabase",
    "Docker", "Kubernetes", "AWS", "GCP", "Azure", "Terraform", "CI/CD", "GitHub Actions", "Linux", "Nginx",
    "Git", "GitHub", "GitLab", "Jira", "Postman",
    "Playwright", "Selenium", "Cypress", "Pytest", "Jest",
    "Pandas", "NumPy", "Scikit-learn", "PyTorch", "TensorFlow", "Machine Learning", "Deep Learning",
    "NLP", "LLM", "RAG", "LangChain", "Ollama", "Power BI", "Tableau", "Excel",
    "Agile", "Scrum", "System Design", "Microservices",
]

IGNORED_NAME_WORDS = {
    "resume", "curriculum", "vitae", "cv", "profile", "summary", "contact",
    "experience", "education", "skills", "projects", "objective", "page",
}

SECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "summary": re.compile(r"^(summary|professional summary|about me|objective|profile)\s*:?$", re.IGNORECASE),
    "experience": re.compile(r"^(experience|work experience|employment|professional experience|internships?)\s*:?$", re.IGNORECASE),
    "education": re.compile(r"^(education|academic background|academics|qualifications)\s*:?$", re.IGNORECASE),
    "projects": re.compile(r"^(projects|key projects|personal projects|academic projects)\s*:?$", re.IGNORECASE),
    "certifications": re.compile(r"^(certifications?|licenses?|courses?)\s*:?$", re.IGNORECASE),
    "skills": re.compile(r"^(skills|technical skills|core competencies|tech stack)\s*:?$", re.IGNORECASE),
    "languages": re.compile(r"^(languages?)\s*:?$", re.IGNORECASE),
}

LOCATION_HINTS = [
    "Bengaluru", "Bangalore", "Hyderabad", "Mumbai", "Pune", "Chennai",
    "Delhi", "Gurugram", "Gurgaon", "Noida", "Kolkata", "India",
]


def _normalize_url(raw: str) -> str:
    url = raw.strip().rstrip(".,;)")
    if not url:
        return ""
    if not url.lower().startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


def _extract_phone(text: str) -> str:
    for match in PHONE_RE.finditer(text[:2000]):
        candidate = match.group(0).strip()
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 13:
            if not re.fullmatch(r"(19|20)\d{2}[\s.-]+(19|20)\d{2}", candidate):
                return candidate
    return ""


def _guess_full_name(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()[:10] if ln.strip()]
    for line in lines[:4]:
        cleaned = re.split(r"[|•·]", line)[0].strip()
        if any(ch in cleaned for ch in "@:/\\0123456789"):
            continue
        words = cleaned.split()
        if 2 <= len(words) <= 4 and all(re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", w) for w in words):
            if not any(w.lower() in IGNORED_NAME_WORDS for w in words):
                return cleaned.title() if cleaned.isupper() else cleaned
    return ""


def _guess_location(text: str) -> str:
    header = "\n".join(text.splitlines()[:12])
    for city in LOCATION_HINTS:
        if re.search(rf"\b{re.escape(city)}\b", header, re.IGNORECASE):
            if city.lower() in {"bangalore", "bengaluru"}:
                return "Bengaluru, India"
            if city.lower() == "india":
                return "India"
            return f"{city}, India"
    return ""


def _guess_headline(text: str, full_name: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()[:8] if ln.strip()]
    sentence_verbs = (
        "experience ", "developing ", "building ", "passionate ", "looking ",
        "seeking ", "skilled in ", "worked ", "responsible ", "years of ",
    )
    for line in lines:
        if full_name and line.lower() == full_name.lower():
            continue
        if "@" in line or "http" in line.lower() or "linkedin.com" in line.lower():
            continue
        if re.fullmatch(r"[\d+\s().-]+", line):
            continue
        # Reject full summary sentences (too long, ends with period, or starts with summary verbs)
        if line.endswith(".") or len(line.split()) > 7:
            continue
        if any(v in line.lower() for v in sentence_verbs):
            continue
        if 8 <= len(line) <= 70 and any(
            k in line.lower()
            for k in (
                "engineer", "developer", "architect", "analyst", "scientist",
                "manager", "designer", "intern", "full stack", "full-stack", "backend", "frontend",
            )
        ):
            return line
    return ""


def _extract_skills(text: str) -> list[str]:
    found: list[str] = []
    lowered = text.lower()
    for skill in SKILL_CATALOG:
        escaped = re.escape(skill.lower())
        if re.search(rf"(?<![a-zA-Z0-9]){escaped}(?![a-zA-Z0-9])", lowered):
            found.append(skill)
    return found


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = "header"
    sections[current] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matched_section = None
        for sec_name, pattern in SECTION_PATTERNS.items():
            if pattern.match(line):
                matched_section = sec_name
                break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _infer_target_roles(headline: str, skills: list[str]) -> str:
    roles: list[str] = []
    if headline:
        roles.append(headline.split("|")[0].strip())
    low_skills = {s.lower() for s in skills}
    if not roles:
        if {"react", "next.js", "python"} & low_skills and ({"fastapi", "django", "node.js"} & low_skills):
            roles.append("Full-Stack Developer")
        if {"python", "fastapi", "django", "flask"} & low_skills:
            roles.append("Python Backend Developer")
        if {"react", "next.js", "typescript"} & low_skills:
            roles.append("Frontend Engineer")
        if {"machine learning", "llm", "nlp", "pytorch"} & low_skills:
            roles.append("AI / ML Engineer")
    return ", ".join(dict.fromkeys(r for r in roles if r))[:240]


def parse_resume_deterministic(text: str) -> dict[str, Any]:
    """Fast multi-stage offline extraction (regex + section segmentation + embedded links)."""
    if not text or not text.strip():
        return {}

    email_match = EMAIL_RE.search(text[:3000])
    linkedin_match = LINKEDIN_RE.search(text)
    github_match = GITHUB_RE.search(text)
    years_match = YEARS_RE.search(text[:4000])

    portfolio = ""
    for url_match in URL_RE.finditer(text):
        url = _normalize_url(url_match.group(0))
        low = url.lower()
        if "linkedin.com" in low or "github.com" in low or "mailto:" in low:
            continue
        portfolio = url
        break

    sections = _split_sections(text)
    full_name = _guess_full_name(text)
    headline = _guess_headline(text, full_name)
    skills = _extract_skills(text)
    summary = " ".join(sections.get("summary", []))[:600]

    structured = {
        "years_experience": f"{years_match.group(1)}+ years" if years_match else "",
        "education": sections.get("education", [])[:8],
        "work_experience": sections.get("experience", [])[:18],
        "projects": sections.get("projects", [])[:12],
        "certifications": sections.get("certifications", [])[:8],
        "languages": sections.get("languages", [])[:6],
    }

    return {
        "full_name": full_name,
        "email": email_match.group(0).strip() if email_match else "",
        "phone": _extract_phone(text),
        "location": _guess_location(text),
        "headline": headline,
        "summary": summary,
        "linkedin_url": _normalize_url(linkedin_match.group(0)) if linkedin_match else "",
        "github_url": _normalize_url(github_match.group(0)) if github_match else "",
        "portfolio_url": portfolio,
        "target_roles": _infer_target_roles(headline, skills),
        "skills": skills,
        "structured_resume": structured,
    }


async def parse_resume_fields(
    text: str,
    *,
    base_url: str = "",
    model: str = "",
    llm_provider: str = "ollama",
    llm_api_base_url: str = "",
    llm_api_key: str = "",
) -> tuple[dict[str, Any], str]:
    """Multi-stage pipeline: deterministic regex/sections + LLM structured extraction when configured."""
    parsed = parse_resume_deterministic(text)
    mode = "deterministic"

    can_call_llm = bool(model) and (
        (llm_provider == "openai_compatible" and llm_api_base_url.strip() and llm_api_key.strip())
        or (llm_provider == "ollama" and base_url.strip())
    )
    if can_call_llm and text.strip():
        system = (
            "You are a precision resume parser. Extract structured details strictly from the resume text. "
            "Never invent, guess, or embellish missing facts—return '' or [] when absent. "
            "Return ONLY valid JSON with keys: "
            "full_name (string), email (string), phone (string), location (string), "
            "headline (string), summary (2-sentence factual string), "
            "linkedin_url (string), github_url (string), portfolio_url (string), "
            "target_roles (comma-separated string of 2-4 realistic job titles suited to the resume), "
            "skills (string array), years_experience (string), "
            "education (string array of concise entries), "
            "work_experience (string array of 'Role @ Company (Dates) — key impact'), "
            "projects (string array of concise entries), "
            "certifications (string array), languages (string array)."
        )
        user = json.dumps({"resume_text": text[:8000]})
        ai = await _ollama_json(
            base_url=base_url,
            model=model,
            system_prompt=system,
            user_prompt=user,
            llm_provider=llm_provider,
            llm_api_base_url=llm_api_base_url,
            llm_api_key=llm_api_key,
        )
        if ai and isinstance(ai, dict):
            mode = f"llm:{llm_provider}:{model}"
            # Keep deterministic regex hits for exact contact identifiers; let LLM fill everything else.
            for key in ("full_name", "email", "phone", "linkedin_url", "github_url", "portfolio_url"):
                val = ai.get(key)
                if not parsed.get(key) and isinstance(val, str) and val.strip():
                    parsed[key] = _normalize_url(val) if key.endswith("_url") else val.strip()
            for key in ("location", "headline", "summary", "target_roles"):
                val = ai.get(key)
                if isinstance(val, str) and val.strip():
                    parsed[key] = val.strip()[:600]
            ai_skills = ai.get("skills")
            if isinstance(ai_skills, list):
                existing_lower = {s.lower() for s in parsed.get("skills", [])}
                for item in ai_skills:
                    s = str(item).strip()
                    if s and s.lower() not in existing_lower:
                        parsed.setdefault("skills", []).append(s)
                        existing_lower.add(s.lower())

            structured = dict(parsed.get("structured_resume") or {})
            if isinstance(ai.get("years_experience"), str) and ai["years_experience"].strip():
                structured["years_experience"] = ai["years_experience"].strip()[:80]
            for list_key in ("education", "work_experience", "projects", "certifications", "languages"):
                val = ai.get(list_key)
                if isinstance(val, list) and val:
                    structured[list_key] = [str(x).strip() for x in val if str(x).strip()][:18]
            parsed["structured_resume"] = structured

    return parsed, mode


def merge_into_empty_profile(
    existing: dict[str, Any],
    parsed: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Fill only empty profile fields, union skills, and persist structured_resume in preferences."""
    updated = dict(existing)
    filled_fields: list[str] = []

    text_fields = (
        "full_name",
        "email",
        "phone",
        "location",
        "headline",
        "summary",
        "linkedin_url",
        "github_url",
        "portfolio_url",
        "target_roles",
    )
    for field in text_fields:
        new_val = str(parsed.get(field) or "").strip()
        if new_val and not str(existing.get(field) or "").strip():
            updated[field] = new_val
            filled_fields.append(field)

    existing_skills = [s.strip() for s in existing.get("skills", []) if s.strip()]
    existing_lower = {s.lower() for s in existing_skills}
    added_skills = False
    for skill in parsed.get("skills", []):
        s = str(skill).strip()
        if s and s.lower() not in existing_lower:
            existing_skills.append(s)
            existing_lower.add(s.lower())
            added_skills = True
    if added_skills:
        updated["skills"] = existing_skills
        filled_fields.append("skills")

    prefs = dict(existing.get("preferences") or {})
    if parsed.get("structured_resume"):
        prefs["structured_resume"] = parsed["structured_resume"]
        updated["preferences"] = prefs
        filled_fields.append("structured_resume")

    return updated, filled_fields


def build_qa_seed_entries(profile: dict[str, Any]) -> list[dict[str, str]]:
    """Build reusable Q&A Bank entries strictly from verified extracted profile facts."""
    structured = (profile.get("preferences") or {}).get("structured_resume") or {}
    seeds: list[dict[str, str]] = []

    def add(key: str, q: str, a: str, tags: str) -> None:
        if a and a.strip():
            seeds.append({"question_key": key, "question_text": q, "answer_text": a.strip(), "tags": tags})

    add(
        "preferred_work_location",
        "What is your preferred work location and work mode?",
        profile.get("target_locations") or DEFAULT_TARGET_LOCATIONS,
        "location,work_mode",
    )
    add(
        "current_location",
        "Where are you currently located?",
        profile.get("location", ""),
        "location,contact",
    )
    add(
        "years_of_experience",
        "How many years of experience do you have?",
        str(structured.get("years_experience") or ""),
        "experience",
    )
    add(
        "short_bio",
        "Tell us briefly about yourself / professional summary.",
        profile.get("summary", ""),
        "summary,bio",
    )
    skills = profile.get("skills") or []
    if skills:
        add(
            "key_skills",
            "What are your core technical skills?",
            ", ".join(skills[:20]),
            "skills",
        )
    edu = structured.get("education") or []
    if edu:
        add(
            "education_background",
            "What is your highest education qualification?",
            "; ".join(edu[:2]),
            "education",
        )
    add("linkedin_profile", "LinkedIn profile URL", profile.get("linkedin_url", ""), "links")
    add("github_profile", "GitHub profile URL", profile.get("github_url", ""), "links")
    add("portfolio_link", "Portfolio / personal website URL", profile.get("portfolio_url", ""), "links")
    return seeds
