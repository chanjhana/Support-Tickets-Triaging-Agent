"""Shared helpers for parsing and normalizing triage outputs."""

import json
import re


COMPANY_NAMES = {"hackerrank", "claude", "visa"}

# Valid corpus folder slugs by company (direct children of data/<company>/).
VALID_PRODUCT_AREAS: dict[str, set[str]] = {
    "HackerRank": {
        "screen", "skillup", "integrations", "interviews", "library",
        "settings", "hackerrank_community", "engage", "general-help",
        "chakra", "uncategorized",
    },
    "Claude": {
        "claude", "claude-api-and-console", "claude-mobile-apps",
        "claude-desktop", "amazon-bedrock", "claude-code",
        "claude-for-education", "claude-for-government",
        "claude-for-nonprofits", "claude-in-chrome", "connectors",
        "identity-management-sso-jit-scim", "privacy-and-legal",
        "pro-and-max-plans", "safeguards", "team-and-enterprise-plans",
    },
    "Visa": {"support"},
}

# All valid slugs flattened for cross-company fallback lookups.
_ALL_SLUGS: set[str] = {slug for slugs in VALID_PRODUCT_AREAS.values() for slug in slugs}


def extract_json(text: str) -> dict | None:
    """Robustly extract JSON from LLM output with fences, preamble, or trailing text."""
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text)
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    return None


def _normalize_slug(area: str) -> str:
    """Lowercase and replace spaces/underscores with hyphens."""
    return re.sub(r"[\s_]+", "-", area.lower().strip())


def sanitize_product_area(
    area: str,
    top_doc: dict | None,
    company: str | None = None,
) -> str:
    """
    Return a valid corpus folder slug for the product_area.

    Priority:
      1. If area is already a valid slug for this company -> return it.
      2. Normalize area and try again.
      3. Substring-match against valid slugs for the company.
      4. Fall back to top_doc's product_area folder name.
      5. Final fallback: "general".
    """
    # Determine the slug set to check against.
    valid_slugs: set[str] = (
        VALID_PRODUCT_AREAS.get(company, set()) if company else set()
    ) | _ALL_SLUGS

    raw = str(area).strip() if area else ""

    # Reject bare company names.
    if raw.lower() in COMPANY_NAMES:
        raw = ""

    if raw:
        # 1. Exact match (case-insensitive).
        if raw.lower() in valid_slugs:
            return raw.lower()

        # 2. Normalized slug match.
        normalized = _normalize_slug(raw)
        if normalized in valid_slugs:
            return normalized

        # 3. Substring match (e.g. "Screen" -> "screen", "Mobile apps" -> "claude-mobile-apps").
        for slug in valid_slugs:
            key = slug.replace("-", " ")
            if key in normalized.replace("-", " ") or normalized.replace("-", " ") in key:
                return slug

    # 4. Top document's folder name.
    if top_doc:
        doc_area = str(top_doc.get("product_area", "")).strip().lower()
        if doc_area and doc_area not in COMPANY_NAMES:
            return doc_area

    return "general"
