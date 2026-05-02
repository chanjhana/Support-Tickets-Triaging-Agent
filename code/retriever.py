"""
BM25-based retriever over the local markdown corpus.
Indexes all .md files under data/ at startup.
Returns top-k chunks with source metadata.
"""

import os
import re
from pathlib import Path

from rank_bm25 import BM25Okapi


CORPUS_ROOT = Path(__file__).parent.parent / "data"

COMPANY_DIR_MAP = {
    "HackerRank": "hackerrank",
    "Claude": "claude",
    "Visa": "visa",
}


def read_markdown(path: Path) -> str:
    if os.name == "nt":
        path_str = "\\\\?\\" + str(path.resolve())
        with open(path_str, encoding="utf-8", errors="ignore") as file:
            return file.read()

    return path.read_text(encoding="utf-8", errors="ignore")


def load_documents(company: str | None = None) -> list[dict]:
    """
    Load all markdown docs. If company is specified,
    load only that company's corpus. Otherwise load all.
    Returns list of {text, source, company, product_area}.
    """
    if company and company in COMPANY_DIR_MAP:
        dirs = [CORPUS_ROOT / COMPANY_DIR_MAP[company]]
    else:
        dirs = [CORPUS_ROOT / d for d in COMPANY_DIR_MAP.values()]

    docs = []
    for base_dir in dirs:
        if not base_dir.exists():
            continue

        for md_file in sorted(base_dir.rglob("*.md")):
            text = read_markdown(md_file).strip()
            if not text:
                continue

            relative_path = md_file.relative_to(CORPUS_ROOT)
            docs.append(
                {
                    "text": text,
                    "source": str(relative_path),
                    "company": relative_path.parts[0],
                    "product_area": md_file.parent.name,
                }
            )
    return docs


def tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class Retriever:
    def __init__(self, company: str | None = None):
        self.docs = load_documents(company)
        tokenized = [tokenize(d["text"]) for d in self.docs]
        self.bm25 = BM25Okapi(tokenized) if tokenized else None

    def retrieve(self, query: str, top_k: int = 3) -> list[dict]:
        if not self.bm25 or top_k <= 0:
            return []

        tokens = tokenize(query)
        scores = self.bm25.get_scores(tokens)
        top_indices = sorted(
            range(len(scores)),
            key=lambda i: scores[i],
            reverse=True,
        )[:top_k]

        results = []
        for i in top_indices:
            if scores[i] > 0:
                results.append({**self.docs[i], "score": float(scores[i])})
        return results
