"""
Three handlers - one per route.
Each returns the final output dict for a ticket.
"""

import os
import time
from typing import Any

from dotenv import load_dotenv
import google.generativeai as genai

from utils import extract_json, sanitize_product_area


load_dotenv()

DEFAULT_HANDLER_MODEL = "gemini-2.5-flash"
ESCALATION_RESPONSE = (
    "This issue requires human review and has been escalated to our support team."
)
VALID_STATUSES = {"replied", "escalated"}
VALID_REQUEST_TYPES = {"product_issue", "feature_request", "bug", "invalid"}
HANDLER_MODEL_ALIASES = {
    "gemini 2 flash": "gemini-2.0-flash",
    "gemini 2.0 flash": "gemini-2.0-flash",
    "gemini 2.5 flash": "gemini-2.5-flash",
    "gemini flash": "gemini-flash-latest",
}

_model: Any | None = None


def get_handler_model_name() -> str:
    model = os.getenv("GEMINI_HANDLER_MODEL") or os.getenv("GEMINI_MODEL")
    model = model or os.getenv("MODEL") or DEFAULT_HANDLER_MODEL
    value = str(model).strip()
    return HANDLER_MODEL_ALIASES.get(value.lower(), value)


def get_handler_model() -> Any:
    global _model
    if _model is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set.")
        genai.configure(api_key=api_key)
        _model = genai.GenerativeModel(get_handler_model_name())
    return _model


# ────────────────────────────────────────────────────────────────
# Handler 1: INVALID
# ────────────────────────────────────────────────────────────────

def handle_invalid(issue: str, router_result: dict) -> dict:
    """No LLM call needed — deterministic response."""
    return {
        "status": "escalated",
        "product_area": "general",
        "request_type": "invalid",
        "response": "I'm sorry, this request is outside the scope of our support capabilities.",
        "justification": router_result.get(
            "reason", "Request is invalid or out of scope."
        ),
    }


# ────────────────────────────────────────────────────────────────
# Handler 2: SENSITIVE (with corpus context)
# ────────────────────────────────────────────────────────────────

SENSITIVE_PROMPT = """
You are a support agent for {company}. The user's request involves a sensitive topic
that will require human review. However, you should first check the retrieved docs to
see if there is ANY safe general process information you can provide to help the user
understand what happens next or what steps they can take on their own.

STRICT RULES:
- status MUST always be "escalated" — these cases always need human review.
- NEVER invent policies, pricing, or procedures not in the documentation.
- If the docs describe a self-serve step or general process (e.g. how to file a dispute,
  how to report fraud, what info to have ready), include that in response — be helpful.
- If the docs have NO relevant information at all, response should be the standard
  escalation message.
- product_area must be the exact folder slug from the doc source path.
- For product_area, use exactly the folder name from the source path
  (e.g. "screen", "billing", "privacy-and-legal", "support").

RETRIEVED DOCUMENTATION:
{context}

TICKET:
Company: {company}
Subject: {subject}
Issue: {issue}

Respond ONLY in this exact JSON, no other text:
{{
  "status": "escalated",
  "product_area": "<exact corpus folder slug>",
  "request_type": "product_issue" | "feature_request" | "bug" | "invalid",
  "response": "<helpful info from docs if available, otherwise: '{escalation_msg}'>",
  "justification": "<1-2 sentences citing what in the docs supports this, or why escalation is needed>"
}}
"""


def handle_sensitive_with_context(
    issue: str,
    subject: str,
    company: str | None,
    docs: list[dict],
    router_result: dict,
) -> dict:
    """Sensitive route — escalate, but still try to give grounded partial answer."""
    if not docs:
        # No corpus coverage — fall back to plain escalation.
        return handle_sensitive(issue, router_result, company)

    context = format_docs(docs)
    prompt = SENSITIVE_PROMPT.format(
        company=company or "Unknown",
        subject=subject or "(no subject)",
        issue=issue or "",
        context=context,
        escalation_msg=ESCALATION_RESPONSE,
    )

    for attempt in range(2):
        try:
            response = get_handler_model().generate_content(prompt)
            result = extract_json(getattr(response, "text", ""))
            if result and "status" in result:
                # Force status to escalated regardless of model output.
                result["status"] = "escalated"
                return normalize_faq_result(result, docs, router_result, company)
        except Exception:
            if attempt == 0:
                time.sleep(1)

    # Fallback to plain escalation.
    return handle_sensitive(issue, router_result, company)


def handle_sensitive(
    issue: str,
    router_result: dict,
    company: str | None = None,
) -> dict:
    """Plain escalation — no retrieval context available."""
    return {
        "status": "escalated",
        "product_area": sanitize_product_area(
            router_result.get("product_area", "general"), None, company
        ),
        "request_type": router_result.get("request_type", "product_issue"),
        "response": ESCALATION_RESPONSE,
        "justification": router_result.get(
            "reason", "Issue involves sensitive topic requiring human review."
        ),
    }


# ────────────────────────────────────────────────────────────────
# Handler 3: FAQ
# ────────────────────────────────────────────────────────────────

FAQ_PROMPT = """
You are a support agent for {company}. Answer the support ticket below using
ONLY the retrieved documentation provided.

STRICT RULES:
- Never invent policies, pricing, or procedures not in the documentation.
- If the documentation does not cover the issue, set status to "escalated".
- Keep response clear, factual, and user-friendly.
- For product_area, use EXACTLY the folder name from the doc source path
  (e.g. "screen", "skillup", "claude-mobile-apps", "privacy-and-legal", "support").
  Do NOT use company names or free-text categories.

RETRIEVED DOCUMENTATION:
{context}

TICKET:
Company: {company}
Subject: {subject}
Issue: {issue}

Respond ONLY in this exact JSON, no other text:
{{
  "status": "replied" | "escalated",
  "product_area": "<exact corpus folder slug from the doc source path>",
  "request_type": "product_issue" | "feature_request" | "bug" | "invalid",
  "response": "<user-facing reply grounded strictly in the documentation above>",
  "justification": "<1-2 sentences: what in the docs supports this response>"
}}
"""


def handle_faq(
    issue: str,
    subject: str,
    company: str | None,
    docs: list[dict],
    router_result: dict,
) -> dict:
    """Retrieval + LLM generation for answerable tickets."""
    context = format_docs(docs)
    prompt = FAQ_PROMPT.format(
        company=company or "Unknown",
        subject=subject or "(no subject)",
        issue=issue or "",
        context=context,
    )

    for attempt in range(2):
        try:
            response = get_handler_model().generate_content(prompt)
            result = extract_json(getattr(response, "text", ""))
            if result and "status" in result:
                return normalize_faq_result(result, docs, router_result, company)
        except Exception:
            if attempt == 0:
                time.sleep(1)

    # Fallback — escalate safely.
    return {
        "status": "escalated",
        "product_area": sanitize_product_area(
            router_result.get("product_area", ""),
            docs[0] if docs else None,
            company,
        ),
        "request_type": router_result.get("request_type", "product_issue"),
        "response": ESCALATION_RESPONSE,
        "justification": "FAQ handler failed to produce structured response after retries.",
    }


def format_docs(docs: list[dict]) -> str:
    if not docs:
        return "No relevant documentation found."

    parts = []
    for i, doc in enumerate(docs, 1):
        parts.append(
            f"[Doc {i} | source: {doc['source']} | product_area: {doc['product_area']} | score: {doc['score']:.2f}]\n"
            f"{doc['text'][:800]}"
        )
    return "\n\n---\n\n".join(parts)


def normalize_faq_result(
    result: dict,
    docs: list[dict],
    router_result: dict,
    company: str | None = None,
) -> dict:
    status = str(result.get("status", "")).strip().lower()
    if status not in VALID_STATUSES:
        status = "escalated"

    request_type = str(result.get("request_type", "")).strip().lower()
    if request_type not in VALID_REQUEST_TYPES:
        request_type = router_result.get("request_type", "product_issue")

    response = str(result.get("response", "")).strip()
    if status == "escalated":
        # Keep informative response text even on escalation (may contain process steps).
        if not response:
            response = ESCALATION_RESPONSE
    elif not response:
        status = "escalated"
        response = ESCALATION_RESPONSE

    area = sanitize_product_area(
        result.get("product_area", ""),
        docs[0] if docs else None,
        company,
    )
    if area == "general" and router_result.get("product_area"):
        router_area = sanitize_product_area(
            router_result.get("product_area", ""),
            None,
            company,
        )
        if router_area != "general":
            area = router_area

    return {
        "status": status,
        "product_area": area,
        "request_type": request_type,
        "response": response,
        "justification": str(result.get("justification", "")).strip()
        or router_result.get("reason", "Answered from retrieved documentation."),
    }
