#!/usr/bin/env python3
"""
Multi-Domain Support Triage Agent.

Usage: python main.py
Reads:  ../support_tickets/support_tickets.csv
Writes: ../support_tickets/output.csv
"""

import csv
import sys
from pathlib import Path

from dotenv import load_dotenv


CODE_DIR = Path(__file__).parent
REPO_ROOT = CODE_DIR.parent

load_dotenv(CODE_DIR / ".env")

# Allow imports from code/ when launched from the repository root.
sys.path.insert(0, str(CODE_DIR))

from agent import run_triage  # noqa: E402


INPUT_CSV = REPO_ROOT / "support_tickets" / "support_tickets.csv"
OUTPUT_CSV = REPO_ROOT / "support_tickets" / "output.csv"

OUTPUT_FIELDS = [
    "issue",
    "subject",
    "company",
    "status",
    "product_area",
    "response",
    "justification",
    "request_type",
]


def get_cell(row: dict, *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value is not None:
            return str(value).strip()
    return ""


def normalize_company(company: str) -> str | None:
    if not company or company.lower() == "none":
        return None
    return company


def normalize_result(result: dict) -> dict:
    return {
        "status": str(result.get("status", "escalated")).strip() or "escalated",
        "product_area": str(result.get("product_area", "general")).strip()
        or "general",
        "response": str(result.get("response", "")).strip(),
        "justification": str(result.get("justification", "")).strip(),
        "request_type": str(result.get("request_type", "product_issue")).strip()
        or "product_issue",
    }


def process_row(row: dict) -> dict:
    issue = get_cell(row, "issue", "Issue")
    subject = get_cell(row, "subject", "Subject")
    company = normalize_company(get_cell(row, "company", "Company"))

    result = normalize_result(run_triage(issue, subject, company))
    return {
        "issue": issue,
        "subject": subject,
        "company": company or "None",
        **result,
    }


def main() -> None:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Input CSV not found: {INPUT_CSV}")

    with open(INPUT_CSV, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    print(f"Processing {len(rows)} tickets...\n")

    results = []
    for i, row in enumerate(rows, 1):
        issue = get_cell(row, "issue", "Issue")
        subject = get_cell(row, "subject", "Subject")
        company = normalize_company(get_cell(row, "company", "Company"))

        print(f"[{i}/{len(rows)}] {company or 'Unknown'}: {issue[:60]}...")
        output_row = process_row(row)
        results.append(output_row)

        print(
            "  -> status={status} | type={request_type} | area={product_area}\n".format(
                **output_row
            )
        )

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(results)

    print(f"\nDone. Results written to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
