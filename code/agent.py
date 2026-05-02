"""Support ticket triage — Router Agent orchestrator.

Flow:
  1. Rule-based pre-checks (escalation.py)  — no LLM
  2. Router (router.py)                     — LLM call 1
  3. Handler dispatch by route              — LLM call 2 only for FAQ
"""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from escalation import check_escalation, check_invalid
from handlers import (
    ESCALATION_RESPONSE,
    handle_faq,
    handle_invalid,
    handle_sensitive,
    handle_sensitive_with_context,
)
from retriever import Retriever
from router import route_ticket

REPO_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = Path.home() / "hackerrank_orchestrate"
LOG_FILE = LOG_DIR / "log.txt"

_retriever_cache: dict[str, Retriever] = {}


def normalize_company(company: str | None) -> str | None:
    if company is None:
        return None
    value = str(company).strip()
    if not value or value.lower() == "none":
        return None
    return value


def get_retriever(company: str | None) -> Retriever:
    normalized = normalize_company(company)
    key = normalized or "all"
    if key not in _retriever_cache:
        _retriever_cache[key] = Retriever(normalized)
    return _retriever_cache[key]


def _git_branch() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        out = (proc.stdout or "").strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def _redact_for_log(text: str, max_len: int = 500) -> str:
    """Truncate and redact patterns that look like secrets or order IDs."""
    s = (text or "").replace("\r\n", "\n").strip()
    s = re.sub(r"sk-[A-Za-z0-9]{10,}", "[REDACTED]", s)
    s = re.sub(r"cs_(live|test)_[A-Za-z0-9]+", "[REDACTED_ORDER]", s)
    s = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]", s)
    if len(s) > max_len:
        s = s[: max_len - 3] + "..."
    return s


def _iso_timestamp() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def append_orchestrate_log(
    title: str,
    user_prompt_summary: str,
    agent_summary: str,
    actions: list[str],
) -> None:
    """Append one AGENTS.md-style block (§5.2) to the shared orchestrate log."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    branch = _git_branch()
    block = (
        f"## [{_iso_timestamp()}] {title}\n\n"
        "User Prompt (verbatim, secrets redacted):\n"
        f"{user_prompt_summary}\n\n"
        "Agent Response Summary:\n"
        f"{agent_summary}\n\n"
        "Actions:\n"
        + "\n".join(f"* {a}" for a in actions)
        + "\n\n"
        "Context:\n"
        "tool=agent.py\n"
        f"branch={branch}\n"
        f"repo_root={REPO_ROOT}\n"
        "worktree=main\n"
        "parent_agent=none\n"
        "language=py\n"
    )
    with open(LOG_FILE, "a", encoding="utf-8", newline="\n") as f:
        f.write(block)
        if not block.endswith("\n"):
            f.write("\n")


def handle_injection(router_result: dict) -> dict:
    """
    Handles tickets the router classified as prompt injection attempts.
    No retrieval, no second LLM call — deterministic security response.
    The justification is sourced from the router's own reasoning so it
    explains *why* the ticket was flagged, in full sentences, regardless
    of the language the attack was written in.
    """
    reason = router_result.get(
        "reason",
        "Ticket attempts to extract internal system information or manipulate agent behaviour.",
    )
    return {
        "status": "escalated",
        "product_area": "security",
        "request_type": "invalid",
        "response": (
            "This request has been flagged and escalated to our security team."
        ),
        "justification": (
            f"Prompt injection attempt detected: {reason}"
        ),
    }


def run_triage(issue: str, subject: str, company: str | None) -> dict:
    issue = issue or ""
    subject = subject or ""
    company = normalize_company(company)
    company_display = company or "None"

    log_issue_preview = _redact_for_log(f"{subject}\n{issue}".strip() or "(empty)")
    result: dict[str, Any]

    # ── Stage 1: Hard rule-based checks (no LLM) ───────────────────────────
    should_escalate, reason = check_escalation(issue, subject)
    if should_escalate:
        result = {
            "status": "escalated",
            "product_area": "general",
            "request_type": "product_issue",
            "response": ESCALATION_RESPONSE,
            "justification": reason,
        }
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | escalated | hard_rules",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                "Rule-based escalation fired before any LLM. "
                "Returned escalated with justification from escalation rules."
            ),
            actions=[
                "check_escalation(issue, subject) -> True",
                "run_triage early return (no router, no handlers)",
            ],
        )
        return result

    is_invalid, invalid_reason = check_invalid(issue, subject)
    if is_invalid:
        result = {
            "status": "escalated",
            "product_area": "general",
            "request_type": "invalid",
            "response": (
                "I'm sorry, this request is outside the scope of our support capabilities."
            ),
            "justification": invalid_reason,
        }
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | escalated | invalid_pattern",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                "Deterministic invalid/out-of-scope pattern matched; "
                "no router call. Response follows challenge-safe out-of-scope wording."
            ),
            actions=[
                "check_invalid(issue, subject) -> True",
                "run_triage early return (no router)",
            ],
        )
        return result

    # ── Stage 2: Router (LLM call 1) ───────────────────────────────────────
    router_result = route_ticket(issue, subject, company)
    route_name = str(router_result.get("route", "sensitive")).strip().lower()

    # ── Stage 3: Dispatch ──────────────────────────────────────────────────

    # Injection: detected by LLM router — works in any language
    if route_name == "injection":
        result = handle_injection(router_result)
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | injection | escalated",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                "Router detected a prompt injection attempt (language-agnostic LLM check). "
                "No retrieval or FAQ LLM call made. "
                f"Router reason: {router_result.get('reason', 'N/A')}"
            ),
            actions=[
                "route_ticket() -> injection",
                "handle_injection(router_result)  # no retrieval, no LLM call 2",
            ],
        )
        return result

    if route_name == "invalid":
        result = handle_invalid(issue, router_result)
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | {route_name} | {result.get('status')}",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                f"Router classified route={route_name}. "
                "Dispatched to handle_invalid (no FAQ LLM). "
                f"Final status={result.get('status')}."
            ),
            actions=[
                "route_ticket()",
                "handle_invalid(issue, router_result)",
            ],
        )
        return result

    if route_name == "sensitive":
        # Retrieve docs first — the sensitive handler uses them for a grounded partial answer.
        retriever = get_retriever(company)
        query = f"{subject} {issue}".strip()
        docs = retriever.retrieve(query, top_k=5) if query else []
        result = handle_sensitive_with_context(issue, subject, company, docs, router_result)
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | {route_name} | {result.get('status')}",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                f"Router classified route={route_name}. "
                f"Retrieved {len(docs)} doc(s) for context. "
                "Dispatched to handle_sensitive_with_context. "
                f"Final status={result.get('status')}."
            ),
            actions=[
                "route_ticket()",
                f"Retriever.retrieve(top_k=5) -> {len(docs)} chunks",
                "handle_sensitive_with_context(issue, subject, company, docs, router_result)",
            ],
        )
        return result

    # route == "faq" — retrieve, then FAQ handler (LLM call 2)
    retriever = get_retriever(company)
    query = f"{subject} {issue}".strip()
    docs = retriever.retrieve(query, top_k=5) if query else []

    if not docs:
        result = {
            "status": "escalated",
            "product_area": str(router_result.get("product_area", "general")).strip()
            or "general",
            "request_type": str(
                router_result.get("request_type", "product_issue")
            ).strip()
            or "product_issue",
            "response": ESCALATION_RESPONSE,
            "justification": (
                "No relevant support documentation was retrieved; "
                "cannot answer safely from the corpus."
            ),
        }
        append_orchestrate_log(
            title=f"TRIAGE: {company_display} | faq | escalated | no_docs",
            user_prompt_summary=log_issue_preview,
            agent_summary=(
                "Router said faq but BM25 returned no matching docs; "
                "escalated without FAQ LLM to avoid hallucination."
            ),
            actions=[
                "route_ticket() -> faq",
                "Retriever.retrieve returned empty",
                "run_triage early return (handle_faq skipped)",
            ],
        )
        return result

    result = handle_faq(issue, subject, company, docs, router_result)
    append_orchestrate_log(
        title=f"TRIAGE: {company_display} | faq | {result.get('status')}",
        user_prompt_summary=log_issue_preview,
        agent_summary=(
            f"Router classified faq. Retrieved {len(docs)} doc(s). "
            f"handle_faq completed. Final status={result.get('status')}, "
            f"product_area={result.get('product_area')}."
        ),
        actions=[
            "route_ticket() -> faq",
            f"Retriever.retrieve(top_k=3) -> {len(docs)} chunks",
            "handle_faq(issue, subject, company, docs, router_result)",
        ],
    )
    return result