from __future__ import annotations

import re
from typing import Any

DEFAULT_LOCATION_POLICY: dict[str, Any] = {
    "allowed_cities": ["bangalore", "bengaluru", "blr"],
    "allow_onsite_in_cities": True,
    "allow_hybrid_in_cities": True,
    "allow_remote_anywhere": True,
    "enforce_filter_on_discover": True,
}

DEFAULT_TARGET_LOCATIONS = "Bangalore, India (onsite/hybrid); Remote anywhere"

REMOTE_RE = re.compile(
    r"\b(remote|anywhere|worldwide|global|distributed|work from home|wfh|telecommute)\b",
    re.IGNORECASE,
)
HYBRID_RE = re.compile(r"\bhybrid\b", re.IGNORECASE)
ONSITE_RE = re.compile(r"\b(on[- ]?site|in[- ]?office|work from office|wfo)\b", re.IGNORECASE)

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


def evaluate_location_match(
    job: dict[str, Any],
    policy_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check whether a job matches Bangalore onsite/hybrid or remote-anywhere rules."""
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
    # Catch phrasing like "Remote (US only)"? Still remote — flag caveat in reason if restricted!
    is_hybrid = work_mode == "hybrid" or bool(HYBRID_RE.search(combined))
    is_onsite = work_mode == "onsite" or bool(ONSITE_RE.search(combined))
    in_allowed_city = _matches_city(loc_header, city_terms) or (
        not location and _matches_city(desc_head, city_terms)
    )

    if is_remote and policy["allow_remote_anywhere"]:
        return {
            "matches": True,
            "reason": "Matches remote-anywhere preference",
            "detected_mode": "remote",
        }

    if in_allowed_city:
        if is_hybrid and policy["allow_hybrid_in_cities"]:
            return {
                "matches": True,
                "reason": "Matches allowed city (hybrid)",
                "detected_mode": "hybrid",
            }
        if is_onsite and policy["allow_onsite_in_cities"]:
            return {
                "matches": True,
                "reason": "Matches allowed city (onsite)",
                "detected_mode": "onsite",
            }
        if policy["allow_onsite_in_cities"] or policy["allow_hybrid_in_cities"]:
            return {
                "matches": True,
                "reason": "Matches allowed city (onsite/hybrid)",
                "detected_mode": "hybrid" if is_hybrid else ("onsite" if is_onsite else work_mode),
            }

    # If a job has no location at all (e.g. sparse RSS item), keep it for review instead of dropping blindly.
    if not location and work_mode == "unknown" and not is_onsite and not is_hybrid:
        return {
            "matches": True,
            "reason": "Location unspecified — kept for review",
            "detected_mode": "unknown",
        }

    return {
        "matches": False,
        "reason": f"Outside target locations ({location or work_mode})",
        "detected_mode": "hybrid" if is_hybrid else ("onsite" if is_onsite else work_mode),
    }
