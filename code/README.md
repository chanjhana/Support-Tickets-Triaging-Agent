# Support Triage Agent

Python support triage agent for the HackerRank Orchestrate challenge. The agent
uses the local markdown corpus in `../data/` to classify support tickets, decide
whether to reply or escalate, and produce the required output fields:

- `status`
- `product_area`
- `response`
- `justification`
- `request_type`

## Agent Design & Approach Overview

The triage system is built upon the **Router Agent** design pattern. It is designed for speed, safety, and grounding, utilizing a specialized multi-stage pipeline:

1. **Pre-LLM Gates (`escalation.py`)**: Uses deterministic rules to instantly isolate high-risk scenarios and hardcoded malicious patterns (speed and safety).
2. **Intent Router (`router.py`)**: A single LLM call evaluates the intent to classify the ticket into `faq`, `sensitive`, `invalid`, or `injection`. This restricts downstream LLMs to an explicit lane.
3. **Context Retrieval (`retriever.py`)**: For `faq` and `sensitive` routes, a fast local BM25 engine surfaces the top 5 relevant documents. No external queries or web searches are allowed.
4. **Grounded Handlers (`handlers.py`)**: Route-specific generators process the rules. The FAQ handler strictly generates answers from the retrieved docs, ensuring 0% hallucination. The Sensitive handler outputs partial grounded answers while guaranteeing safe, rules-based escalation.

The implementation is intentionally grounded in the provided corpus only. It
does not use web search for support answers.

## Modules

- `retriever.py` indexes markdown files from `../data/hackerrank`,
  `../data/claude`, and `../data/visa` with BM25 and returns top matching
  documents with source metadata.
- `escalation.py` performs deterministic pre-LLM checks for high-risk issues
  such as fraud, stolen cards, legal threats, account takeover, outages, data
  breaches, prompt injection attempts, and simple invalid/out-of-scope patterns.
- `router.py` runs the first LLM call (routing only): classifies each ticket as
  `faq`, `sensitive`, `invalid`, or `injection`.
- `handlers.py` implements route-specific behavior: deterministic paths for
  `invalid` and `injection`, and corpus-grounded generation (second LLM call) 
  when routed to `faq` or `sensitive` (where `sensitive` always escalates but offers a partial answer).
- `utils.py` shared JSON extraction and `product_area` sanitization.
- `agent.py` orchestrates **Router Agent** flow: rule checks → router → handler
  dispatch, and appends append-only triage entries to the shared log file
  described in `AGENTS.md` (see **Chat / triage logging** below).
- `main.py` is the repository entry point and runs the agent over
  `../support_tickets/support_tickets.csv`.

## Setup

Use Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r ..\requirements.txt
```

(Equivalent: `pip install google-generativeai rank-bm25 python-dotenv` — the
`google-generativeai` package provides `import google.generativeai` used by
`router.py` and `handlers.py`.)

Set your Gemini API key in the environment or in a local `.env` workflow.
Never commit `.env` or API keys.

```powershell
$env:GEMINI_API_KEY = "your-api-key"
```

Optional model override:

```powershell
$env:GEMINI_MODEL = "gemini-2.5-flash"
```

## Running the Agent

To process `support_tickets/support_tickets.csv` and generate `output.csv`:

```powershell
cd code
python main.py
```

## Quick Checks

Compile the current modules from the `code/` directory:

```powershell
python -m py_compile retriever.py escalation.py router.py handlers.py utils.py agent.py
```

Smoke-test retrieval from the repository root:

```powershell
python -c "import sys; sys.path.insert(0, 'code'); from retriever import Retriever; print(Retriever('Claude').retrieve('team workspace access removed seat', 2))"
```

Smoke-test deterministic escalation from the repository root:

```powershell
python -c "import sys; sys.path.insert(0, 'code'); from agent import run_triage; print(run_triage('My Visa card was stolen', 'Urgent', 'Visa'))"
```

## Runtime Behavior

1. **Hard rules (`escalation.py`)** — high-risk patterns escalate immediately;
   obvious invalid/malicious patterns get a deterministic out-of-scope response.
   No LLM.
2. **Router (`router.py`)** — one Gemini call classifies the ticket:
   `faq` | `sensitive` | `invalid` | `injection`.
3. **Handlers (`handlers.py` / `agent.py`)** —
   - `invalid` → deterministic out-of-scope payload (no second LLM).
   - `injection` → deterministic security escalation (no retrieval, no second LLM).
   - `sensitive` → BM25 retrieval over top 5 docs, then one Gemini call to give a grounded partial answer but strictly set `status: "escalated"` for private account actions.
   - `faq` → BM25 retrieval over top 5 docs, then one Gemini call for strict JSON
     grounded in retrieved docs only. If retrieval finds nothing, escalate
     without the FAQ LLM.

The fixed escalation response for sensitive/system paths is:

```text
This issue requires human review and has been escalated to our support team.
```

## Chat / triage logging

Per `AGENTS.md`, an append-only log file lives **outside** the repo:

| Platform | Path |
| -------- | ---- |
| Windows | `%USERPROFILE%\hackerrank_orchestrate\log.txt` |
| macOS / Linux | `$HOME/hackerrank_orchestrate/log.txt` |

Each `run_triage` call appends a §5.2-style summary (timestamp, redacted ticket
preview, pipeline stages, actions). Never commit this file; do not log secrets.
