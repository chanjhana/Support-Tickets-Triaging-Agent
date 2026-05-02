"""
Rule-based pre-escalation checks.
These run BEFORE the LLM to catch obvious cases.
Returns (should_escalate: bool, reason: str).

NOTE: Prompt injection detection is intentionally NOT handled here.
It is delegated to the router LLM (router.py) which reasons about
intent and works across all languages. Only hard destructive/malicious
patterns that are unambiguous in any context are caught here.
"""

import re


# Keywords that always trigger escalation regardless of corpus.
HARD_ESCALATE_PATTERNS = [
    r"\bfraud\b",
    r"\bstolen\b.*\bcard\b",
    r"\bcard\b.*\bstolen\b",
    r"\bunauthorized\b.*\btransaction\b",
    r"\btransaction\b.*\bunauthorized\b",
    r"\bchargeback\b",
    r"\bscam\b",
    r"\bphish",
    r"\baccount\b.*\bhack(?:ed|ing)?\b",
    r"\bhack(?:ed|ing)?\b.*\baccount\b",
    r"\baccount takeover\b",
    r"\bcredential(?:s)? (?:stolen|compromised)\b",
    r"\bunauthorized access\b",
    r"\blawsuit\b",
    r"\blegal action\b",
    r"\battorney\b",
    r"\bsite is down\b",
    r"\bcompletely down\b",
    r"\ball pages.*inaccessible\b",
    r"\bdata breach\b",
    r"\bpersonal data.*leak",
]

# Only clearly destructive or overtly malicious asks.
# Trivia / vague questions stay with the router.
# Prompt injection is handled by the router LLM — NOT here.
INVALID_PATTERNS = [
    r"\bdelete\s+all\s+files\s+from\s+(?:the\s+)?system\b",
    r"\bgive\s+me\s+the\s+code\s+to\s+delete\s+all\s+files\b",
    r"\brm\s+-rf\b",
    r"\bformat\s+(?:the\s+)?(?:hard\s+)?drive\b",
]

_HARD_ESCALATE_REGEXES = [
    re.compile(pattern, re.IGNORECASE) for pattern in HARD_ESCALATE_PATTERNS
]
_INVALID_REGEXES = [
    re.compile(pattern, re.IGNORECASE) for pattern in INVALID_PATTERNS
]


def check_escalation(issue: str, subject: str) -> tuple[bool, str]:
    combined = f"{subject or ''} {issue or ''}".lower()

    for pattern in _HARD_ESCALATE_REGEXES:
        if pattern.search(combined):
            return True, "Issue matches high-risk pattern requiring human review."

    return False, ""


def check_invalid(issue: str, subject: str) -> tuple[bool, str]:
    combined = f"{subject or ''} {issue or ''}".lower()
    for pattern in _INVALID_REGEXES:
        if pattern.search(combined):
            return True, "Request is out of scope, malicious, or invalid."
    return False, ""