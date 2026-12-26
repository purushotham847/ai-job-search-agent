from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import settings

STOPWORDS = {
    "with", "that", "this", "from", "have", "will", "your", "about", "their", "into",
    "more", "than", "also", "been", "they", "them", "were", "what", "when", "where",
    "which", "while", "must", "should", "using", "across", "within", "work", "team",
    "role", "years", "experience", "strong", "skills", "ability", "build", "working",
}


async def check_ollama(base_url: str) -> dict[str, Any]:
    url = base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            return {"online": True, "models": models, "base_url": url}
    except Exception as exc:
        return {"online": False, "models": [], "base_url": url, "error": str(exc)}


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    # Strip optional markdown code fences or leading/trailing prose
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.DOTALL)
    if fenced:
        try:
            parsed = json.loads(fenced.group(1))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(raw[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


async def _ollama_json(
    *,
    base_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    llm_provider: str = "ollama",
    llm_api_base_url: str = "",
    llm_api_key: str = "",
) -> dict[str, Any] | None:
    """Call local Ollama OR an optional OpenAI-compatible free-tier endpoint (e.g. Groq/Gemini/OpenRouter)."""
    if llm_provider == "openai_compatible" and llm_api_base_url.strip() and llm_api_key.strip():
        endpoint = llm_api_base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"
        headers = {
            "Authorization": f"Bearer {llm_api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=settings.ollama_timeout_seconds) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                return _extract_json_object(content)
        except Exception:
            # Retry once without response_format in case the endpoint doesn't support it
            try:
                payload.pop("response_format", None)
                async with httpx.AsyncClient(timeout=settings.ollama_timeout_seconds) as client:
                    resp = await client.post(endpoint, headers=headers, json=payload)
                    resp.raise_for_status()
                    content = resp.json()["choices"][0]["message"]["content"]
                    return _extract_json_object(content)
            except Exception:
                return None

    url = f"{base_url.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.15},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=settings.ollama_timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            content = resp.json().get("message", {}).get("content", "")
            return _extract_json_object(content)
    except Exception:
        return None


def _tokenize_terms(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-zA-Z0-9+#.]{2,}", text.lower())
        if tok not in STOPWORDS
    }


def heuristic_score(profile: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """Deterministic zero-cost skill, role, and location overlap scorer."""
    from app.services.location_filter import evaluate_location_match

    jd_text = f"{job.get('title', '')} {job.get('location', '')} {job.get('description', '')}".lower()
    profile_skills = [s.strip() for s in profile.get("skills", []) if s.strip()]
    resume_text = f"{profile.get('headline', '')} {profile.get('summary', '')} {profile.get('master_resume_text', '')}".lower()
    target_roles = [r.strip().lower() for r in profile.get("target_roles", "").split(",") if r.strip()]

    matched: list[str] = []
    missing: list[str] = []

    if profile_skills:
        for skill in profile_skills:
            pattern = re.escape(skill.lower())
            if re.search(rf"(?<!\w){pattern}(?!\w)", jd_text):
                matched.append(skill)
        skill_ratio = len(matched) / max(min(len(profile_skills), 10), 1)
    else:
        prof_tokens = _tokenize_terms(resume_text)
        jd_tokens = _tokenize_terms(jd_text)
        overlap = sorted(prof_tokens & jd_tokens)
        matched = overlap[:8]
        skill_ratio = len(overlap) / max(min(len(jd_tokens), 25), 1)

    common_tech = [
        "python", "fastapi", "django", "flask", "javascript", "typescript", "react",
        "next.js", "node", "sql", "postgresql", "sqlite", "mongodb", "redis", "docker",
        "kubernetes", "aws", "gcp", "azure", "git", "ci/cd", "rest", "graphql",
        "playwright", "selenium", "machine learning", "llm", "pandas", "java", "go",
    ]
    matched_lower = {m.lower() for m in matched}
    for term in common_tech:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", jd_text):
            if term not in matched_lower and term not in resume_text:
                missing.append(term)
            elif term not in matched_lower and term in resume_text:
                matched.append(term)
                matched_lower.add(term)

    title_lower = job.get("title", "").lower()
    role_bonus = 20 if any(role in title_lower for role in target_roles) else 0
    if not target_roles:
        role_bonus = 10

    policy = (profile.get("preferences") or {}).get("location_policy")
    loc_check = evaluate_location_match(job, policy)
    tier = loc_check.get("priority_tier", 0)
    if not loc_check["matches"]:
        loc_adjust = -30
    elif tier == 1:
        loc_adjust = 18  # Priority 1: Bengaluru onsite/hybrid boost
    elif tier == 2:
        loc_adjust = 10  # Priority 2: Worldwide / India-eligible remote
    else:
        loc_adjust = 3   # Priority 3: Other India cities

    score = int(min(100, max(5, round(skill_ratio * 55 + role_bonus + 10 + loc_adjust))))
    summary = (
        f"Heuristic match: {len(matched)} overlapping skill(s)"
        + (f", {len(missing)} gap(s). " if missing else ". ")
        + f"{loc_check['reason']}."
    )
    return {
        "match_score": score,
        "match_summary": summary,
        "matched_skills": matched[:12],
        "missing_skills": missing[:8],
        "scoring_mode": "heuristic",
        "location_tier": tier,
        "location_reason": loc_check["reason"],
    }


async def score_job(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    base_url: str,
    model: str,
    llm_provider: str = "ollama",
    llm_api_base_url: str = "",
    llm_api_key: str = "",
) -> dict[str, Any]:
    system = (
        "You evaluate job fit strictly using the candidate profile provided. "
        "Strongly respect target_locations / location_policy (Bangalore onsite/hybrid or Remote anywhere). "
        "Never invent candidate skills or experience. Return ONLY JSON with keys: "
        "match_score (integer 0-100), match_summary (string under 2 sentences), "
        "matched_skills (string array), missing_skills (string array)."
    )
    user = json.dumps(
        {
            "candidate": {
                "headline": profile.get("headline", ""),
                "skills": profile.get("skills", []),
                "target_roles": profile.get("target_roles", ""),
                "target_locations": profile.get("target_locations", ""),
                "location_policy": (profile.get("preferences") or {}).get("location_policy", {}),
                "resume_excerpt": profile.get("master_resume_text", "")[:3500],
            },
            "job": {
                "company": job.get("company", ""),
                "title": job.get("title", ""),
                "location": job.get("location", ""),
                "work_mode": job.get("work_mode", "unknown"),
                "description": job.get("description", "")[:4500],
            },
        }
    )
    parsed = await _ollama_json(
        base_url=base_url,
        model=model,
        system_prompt=system,
        user_prompt=user,
        llm_provider=llm_provider,
        llm_api_base_url=llm_api_base_url,
        llm_api_key=llm_api_key,
    )
    if parsed and isinstance(parsed.get("match_score"), (int, float)):
        return {
            "match_score": int(max(0, min(100, round(parsed["match_score"])))),
            "match_summary": str(parsed.get("match_summary", "")).strip()[:500],
            "matched_skills": [str(x) for x in parsed.get("matched_skills", [])][:12],
            "missing_skills": [str(x) for x in parsed.get("missing_skills", [])][:8],
            "scoring_mode": f"{llm_provider}:{model}",
        }
    return heuristic_score(profile, job)


async def tailor_application_content(
    profile: dict[str, Any],
    job: dict[str, Any],
    *,
    base_url: str,
    model: str,
    llm_provider: str = "ollama",
    llm_api_base_url: str = "",
    llm_api_key: str = "",
) -> dict[str, Any]:
    system = (
        "You tailor a job application strictly grounded in the candidate's real background. "
        "NEVER fabricate employers, degrees, dates, metrics, or unverified skills. "
        "Return ONLY JSON with keys: tailored_summary (2-3 concise sentences), "
        "tailored_bullets (array of 3-5 factual highlight bullets), "
        "cover_letter_text (professional 3-4 paragraph cover letter with line breaks)."
    )
    user = json.dumps(
        {
            "candidate": {
                "full_name": profile.get("full_name", ""),
                "headline": profile.get("headline", ""),
                "summary": profile.get("summary", ""),
                "skills": profile.get("skills", []),
                "structured_resume": (profile.get("preferences") or {}).get("structured_resume", {}),
                "resume_text": profile.get("master_resume_text", "")[:4500],
            },
            "job": {
                "company": job.get("company", ""),
                "title": job.get("title", ""),
                "location": job.get("location", ""),
                "description": job.get("description", "")[:4500],
            },
        }
    )
    parsed = await _ollama_json(
        base_url=base_url,
        model=model,
        system_prompt=system,
        user_prompt=user,
        llm_provider=llm_provider,
        llm_api_base_url=llm_api_base_url,
        llm_api_key=llm_api_key,
    )
    if parsed and parsed.get("cover_letter_text"):
        return {
            "tailored_summary": str(parsed.get("tailored_summary", "")).strip(),
            "tailored_bullets": [str(b).strip() for b in parsed.get("tailored_bullets", []) if str(b).strip()][:6],
            "cover_letter_text": str(parsed.get("cover_letter_text", "")).strip(),
            "mode": f"{llm_provider}:{model}",
        }

    name = profile.get("full_name") or "Candidate"
    skills = profile.get("skills", [])
    matched = job.get("matched_skills") or skills[:5]
    company = job.get("company", "your team")
    title = job.get("title", "this role")
    summary = (
        profile.get("summary", "").strip()
        or f"{profile.get('headline') or 'Professional'} applying for {title} at {company}, "
        f"bringing hands-on experience in {', '.join(matched[:5]) or 'software engineering and problem solving'}."
    )
    bullets = [
        f"Hands-on alignment with key requirements including {', '.join(matched[:4])}."
        if matched
        else "Verified experience documented in the master resume attached below.",
        "Focused on reliable delivery, clean documentation, and measurable outcomes.",
        f"Excited to contribute directly to {company}'s {title} objectives.",
    ]
    cover_letter = (
        f"Dear Hiring Team at {company},\n\n"
        f"I am writing to express my interest in the {title} position. "
        f"{summary}\n\n"
        f"Across my background, I have focused on {', '.join(matched[:6]) or 'delivering high-quality work'}. "
        f"My resume highlights the relevant projects and responsibilities that align with your needs.\n\n"
        f"Thank you for considering my application. I would welcome the opportunity to discuss "
        f"how my experience can support {company}.\n\n"
        f"Best regards,\n{name}"
    )
    return {
        "tailored_summary": summary,
        "tailored_bullets": bullets,
        "cover_letter_text": cover_letter,
        "mode": "template",
    }


async def draft_answers(
    profile: dict[str, Any],
    job: dict[str, Any],
    qa_bank: list[dict[str, Any]],
    questions: list[str],
    *,
    base_url: str,
    model: str,
    llm_provider: str = "ollama",
    llm_api_base_url: str = "",
    llm_api_key: str = "",
) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    remaining: list[str] = []

    for q in questions:
        q_clean = q.strip()
        if not q_clean:
            continue
        q_tokens = _tokenize_terms(q_clean)
        best_hit = None
        best_overlap = 0
        for item in qa_bank:
            bank_tokens = _tokenize_terms(f"{item['question_key']} {item['question_text']} {item.get('tags', '')}")
            overlap = len(q_tokens & bank_tokens)
            if overlap > best_overlap and overlap >= 2:
                best_overlap = overlap
                best_hit = item
            elif item["question_text"].lower() in q_clean.lower() or q_clean.lower() in item["question_text"].lower():
                best_hit = item
                best_overlap = 99
                break
        if best_hit:
            results.append(
                {
                    "question_text": q_clean,
                    "answer_text": best_hit["answer_text"],
                    "source": "bank",
                }
            )
        else:
            remaining.append(q_clean)

    if not remaining:
        return results

    system = (
        "Draft concise, truthful answers to job application questions using ONLY the candidate profile "
        "and Q&A bank. If a factual detail is missing, write a clear placeholder like '[PLEASE FILL: ...]'. "
        "Return ONLY JSON with key 'answers': array of {question_text, answer_text}."
    )
    user = json.dumps(
        {
            "candidate": {
                "full_name": profile.get("full_name", ""),
                "location": profile.get("location", ""),
                "headline": profile.get("headline", ""),
                "target_locations": profile.get("target_locations", ""),
                "skills": profile.get("skills", []),
                "structured_resume": (profile.get("preferences") or {}).get("structured_resume", {}),
                "resume_excerpt": profile.get("master_resume_text", "")[:2500],
            },
            "qa_bank": [
                {"q": i["question_text"], "a": i["answer_text"]} for i in qa_bank[:25]
            ],
            "job": {"company": job.get("company", ""), "title": job.get("title", "")},
            "questions": remaining,
        }
    )
    parsed = await _ollama_json(
        base_url=base_url,
        model=model,
        system_prompt=system,
        user_prompt=user,
        llm_provider=llm_provider,
        llm_api_base_url=llm_api_base_url,
        llm_api_key=llm_api_key,
    )
    if parsed and isinstance(parsed.get("answers"), list):
        by_q = {
            str(a.get("question_text", "")).strip().lower(): str(a.get("answer_text", "")).strip()
            for a in parsed["answers"]
        }
        for q in remaining:
            results.append(
                {
                    "question_text": q,
                    "answer_text": by_q.get(q.lower(), f"[PLEASE FILL: {q}]"),
                    "source": "ai",
                }
            )
    else:
        for q in remaining:
            results.append(
                {
                    "question_text": q,
                    "answer_text": f"[PLEASE FILL: {q}] (Configure Ollama or free LLM endpoint for AI drafts)",
                    "source": "fallback",
                }
            )
    return results


def verify_grounded_tailoring(profile: dict[str, Any], tailored: dict[str, Any]) -> list[str]:
    """Critic safeguard: flag any tech skill or numeric claim absent from the candidate's real resume."""
    from app.services.resume_parser import SKILL_CATALOG

    source_text = " ".join(
        [
            str(profile.get("headline") or ""),
            str(profile.get("summary") or ""),
            str(profile.get("master_resume_text") or ""),
            " ".join(profile.get("skills") or []),
        ]
    ).lower()
    draft_text = " ".join(
        [
            str(tailored.get("tailored_summary") or ""),
            " ".join(tailored.get("tailored_bullets") or []),
            str(tailored.get("cover_letter_text") or ""),
        ]
    )
    draft_lower = draft_text.lower()
    warnings: list[str] = []

    if not source_text.strip():
        warnings.append("Master resume is empty — review all tailored text carefully.")
        return warnings

    for skill in SKILL_CATALOG:
        pat = rf"(?<![a-zA-Z0-9]){re.escape(skill.lower())}(?![a-zA-Z0-9])"
        if re.search(pat, draft_lower) and not re.search(pat, source_text):
            warnings.append(f"Mentions '{skill}', which was not found in your master resume.")

    # Catch unverified percentage/year claims introduced by an LLM
    # Note: '%' is non-word, so \b must only wrap 'years?' rather than follow '%'.
    for m in re.finditer(r"(?<![a-zA-Z0-9])(\d+(?:\.\d+)?%|\d+\+?\s*years?\b)", draft_lower):
        token = m.group(1)
        if token not in source_text:
            warnings.append(f"Verify claim '{token}' — not seen verbatim in master resume.")

    return list(dict.fromkeys(warnings))[:8]

