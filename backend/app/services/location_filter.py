from __future__ import annotations

import re
from typing import Any

DEFAULT_LOCATION_POLICY: dict[str, Any] = {
    "allowed_cities": ["bangalore", "bengaluru", "blr"],
    "allow_onsite_in_cities": True,
    "allow_hybrid_in_cities": True,
    "allow_remote_anywhere": True,
    "allow_other_india_cities": True,
    "enforce_filter_on_discover": True,
}

DEFAULT_TARGET_LOCATIONS = (
    "Priority 1: Bengaluru (onsite/hybrid) · Priority 2: Remote (worldwide/India) · Priority 3: Other India cities"
)

REMOTE_RE = re.compile(
    r"\b(remote|anywhere|worldwide|global|distributed|work from home|wfh|telecommute)\b",
    re.IGNORECASE,
)
HYBRID_RE = re.compile(r"\bhybrid\b", re.IGNORECASE)
ONSITE_RE = re.compile(r"\b(on[- ]?site|in[- ]?office|work from office|wfo)\b", re.IGNORECASE)

INDIA_OR_GLOBAL_REMOTE_RE = re.compile(
    r"\b(worldwide|anywhere|global|international|all countries|everywhere|"
    r"india|ind|apac|asia|south asia|asia[- ]pacific|ist|bangalore|bengaluru|blr)\b",
    re.IGNORECASE,
)

OTHER_INDIA_RE = re.compile(
    r"\b(india|hyderabad|hyd|pune|mumbai|bombay|chennai|delhi|ncr|gurugram|"
    r"gurgaon|noida|kolkata|ahmedabad|kochi|cochin|jaipur|indore|coimbatore|"
    r"trivandrum|thiruvananthapuram|chandigarh|bhubaneswar|nagpur|surat|mysuru|mysore)\b",
    re.IGNORECASE,
)

RESTRICTED_REGION_RE = re.compile(
    r"\b(usa|u\.s\.a\.|u\.s\.|us only|united states|canada|north america|americas|"
    r"uk|u\.k\.|united kingdom|london|europe|european union|eu only|eu|emea|latam|"
    r"latin america|south america|brazil|mexico|argentina|colombia|australia|nz|"
    r"new zealand|germany|berlin|munich|france|paris|spain|madrid|barcelona|italy|"
    r"poland|warsaw|ukraine|bulgaria|czechia|czech republic|hungary|ireland|dublin|"
    r"netherlands|amsterdam|portugal|romania|sweden|norway|finland|denmark|"
    r"switzerland|zurich|austria|belgium|israel|tel aviv|south africa|morocco|"
    r"nigeria|kenya|egypt|usa timezones|us timezones|est only|pst only|cst only|"
    r"cet|cest|gmt only|amer|singapore only|japan only|tokyo)\b",
    re.IGNORECASE,
)

CITY_ALIASES: dict[str, list[str]] = {
    "bangalore": ["bangalore", "bengaluru", "blr"],
    "bengaluru": ["bangalore", "bengaluru", "blr"],
    "blr": ["bangalore", "bengaluru", "blr"],
    "hyderabad": ["hyderabad", "hyd"],
    "mumbai": ["mumbai", "bombay"],
    "pune": ["pune"],
    "chennai": ["chennai"],
    "delhi": ["delhi", "ncr", "gurugram", "gurgaon", "noida"],
}

TIER_LABELS = {
    1: "P1 · Bengaluru",
    2: "P2 · Remote (Global/India)",
    3: "P3 · India (Other Cities)",
    0: "Excluded",
}


def normalize_location_policy(raw: dict[str, Any] | None) -> dict[str, Any]:
    policy = dict(DEFAULT_LOCATION_POLICY)
    if not isinstance(raw, dict):
        return policy
    cities = raw.get("allowed_cities")
    if isinstance(cities, list):
        cleaned = [str(c).strip().lower() for c in cities if str(c).strip()]
        if cleaned:
            policy["allowed_cities"] = cleaned
    for key in (
        "allow_onsite_in_cities",
        "allow_hybrid_in_cities",
        "allow_remote_anywhere",
        "allow_other_india_cities",
        "enforce_filter_on_discover",
    ):
        if key in raw:
            policy[key] = bool(raw[key])
    return policy


def _expand_city_terms(cities: list[str]) -> set[str]:
    terms: set[str] = set()
    for c in cities:
        low = c.strip().lower()
        if not low:
            continue
        terms.add(low)
        for alias in CITY_ALIASES.get(low, []):
            terms.add(alias)
    return terms


def _matches_city(text: str, city_terms: set[str]) -> bool:
    low = text.lower()
    return any(re.search(rf"(?<![a-zA-Z]){re.escape(term)}(?![a-zA-Z])", low) for term in city_terms)


def _is_remote_region_restricted(location: str, title: str) -> bool:
    loc_text = f"{location} | {title}".strip()
    if not loc_text:
        return False
    if re.search(
        r"\b(us|u\.s\.|usa|uk|eu|emea|canada|north america|latam)\s+only\b",
        loc_text,
        re.IGNORECASE,
    ):
        return True
    # E.g. "Remote (USA, Canada, Europe, APAC)" has global/APAC eligibility so stays allowed.
    has_global_or_india = bool(INDIA_OR_GLOBAL_REMOTE_RE.search(location))
    has_foreign_restriction = bool(RESTRICTED_REGION_RE.search(location))
    return has_foreign_restriction and not has_global_or_india


def evaluate_location_match(
    job: dict[str, Any],
    policy_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """3-tier priority matcher:
    Tier 1: Bengaluru / Bangalore (onsite or hybrid) — highest priority
    Tier 2: Remote eligible from India / Worldwide / Global / APAC
    Tier 3: Other India cities (onsite or hybrid), if enabled
    """
    policy = normalize_location_policy(policy_raw)
    city_terms = _expand_city_terms(policy["allowed_cities"])

    location = str(job.get("location") or "").strip()
    title = str(job.get("title") or "").strip()
    desc_head = str(job.get("description") or "")[:1200]
    work_mode = str(job.get("work_mode") or "unknown").lower()

    loc_header = f"{location} | {title}"
    combined = f"{location}\n{title}\n{desc_head}"

    is_remote = work_mode == "remote" or bool(REMOTE_RE.search(loc_header)) or (
        "remote" in desc_head.lower() and not bool(ONSITE_RE.search(loc_header))
    )
    is_hybrid = work_mode == "hybrid" or bool(HYBRID_RE.search(combined))
    is_onsite = work_mode == "onsite" or bool(ONSITE_RE.search(combined))
    in_priority_city = _matches_city(loc_header, city_terms) or (
        not location and _matches_city(desc_head, city_terms)
    )
    in_other_india = bool(OTHER_INDIA_RE.search(loc_header))

    # Tier 1: Priority city (Bengaluru / Bangalore) — onsite/hybrid (or city-based) always wins first!
    if in_priority_city:
        mode = "hybrid" if is_hybrid else ("onsite" if is_onsite else ("remote" if is_remote else "onsite/hybrid"))
        if mode == "hybrid" and policy["allow_hybrid_in_cities"]:
            return {
                "matches": True,
                "priority_tier": 1,
                "tier_label": TIER_LABELS[1],
                "reason": "Priority 1: Bengaluru hybrid",
                "detected_mode": "hybrid",
            }
        if mode == "onsite" and policy["allow_onsite_in_cities"]:
            return {
                "matches": True,
                "priority_tier": 1,
                "tier_label": TIER_LABELS[1],
                "reason": "Priority 1: Bengaluru onsite",
                "detected_mode": "onsite",
            }
        if policy["allow_onsite_in_cities"] or policy["allow_hybrid_in_cities"] or policy["allow_remote_anywhere"]:
            return {
                "matches": True,
                "priority_tier": 1,
                "tier_label": TIER_LABELS[1],
                "reason": f"Priority 1: Bengaluru ({mode})",
                "detected_mode": "remote" if mode == "remote" else ("hybrid" if is_hybrid else ("onsite" if is_onsite else "unknown")),
            }

    # Tier 2: Remote worldwide / anywhere / India / APAC (reject region-locked foreign remote)
    if is_remote and policy["allow_remote_anywhere"]:
        if _is_remote_region_restricted(location, title):
            # If the listing says e.g. "Remote (US, UK)" AND mentions India elsewhere, we already caught India in loc_header.
            return {
                "matches": False,
                "priority_tier": 0,
                "tier_label": TIER_LABELS[0],
                "reason": f"Remote but restricted region ({location or title})",
                "detected_mode": "remote",
            }
        return {
            "matches": True,
            "priority_tier": 2,
            "tier_label": TIER_LABELS[2],
            "reason": "Priority 2: Remote (worldwide / India-eligible)",
            "detected_mode": "remote",
        }

    # Tier 3: Other India cities (Hyderabad, Pune, Mumbai, Chennai, Delhi/NCR, etc.)
    if in_other_india and policy["allow_other_india_cities"]:
        mode = "hybrid" if is_hybrid else ("onsite" if is_onsite else "unknown")
        return {
            "matches": True,
            "priority_tier": 3,
            "tier_label": TIER_LABELS[3],
            "reason": f"Priority 3: India ({location or 'other city'})",
            "detected_mode": mode,
        }

    # Sparse feed item with no location string at all — keep as Tier 2 for manual review.
    if not location and work_mode == "unknown" and not is_onsite and not is_hybrid:
        return {
            "matches": True,
            "priority_tier": 2,
            "tier_label": TIER_LABELS[2],
            "reason": "Location unspecified — kept for review",
            "detected_mode": "unknown",
        }

    return {
        "matches": False,
        "priority_tier": 0,
        "tier_label": TIER_LABELS[0],
        "reason": f"Outside target locations ({location or work_mode})",
        "detected_mode": "hybrid" if is_hybrid else ("onsite" if is_onsite else work_mode),
    }
