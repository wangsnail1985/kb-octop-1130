"""Retrieval evaluation metrics (pure functions, no I/O).

The evaluator reads the same citation marker the dashboard consumes, so what
is scored is exactly what an agent would receive: the cited documents in
retrieval order, each with its strongest page/anchor.

Metric definitions
------------------
recall@k      share of expected documents present in the top-k citations.
mrr           reciprocal rank of the first expected document (0 when absent).
anchor_hit    expected page/anchor matches the citation for that document;
              ``None`` when the case does not pin a position.
answered      the retrieval returned context at all (used for rejection cases).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from kb.knowledge.retrieval.citations import CITATIONS_MARKER_PREFIX, CITATIONS_MARKER_SUFFIX

_MARKER_RE = re.compile(
    re.escape(CITATIONS_MARKER_PREFIX) + r"(\[.*?\])" + re.escape(CITATIONS_MARKER_SUFFIX),
    re.DOTALL,
)


def parse_citations(text: str) -> list[dict[str, Any]]:
    """Citations embedded in retrieval output, in retrieval order."""
    if not text:
        return []
    match = _MARKER_RE.search(text)
    if match is None:
        return []
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    return [row for row in payload if isinstance(row, dict)]


def _norm(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def _expected(case: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = case.get("expect")
    return [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []


def _matches(expect: Mapping[str, Any], citation: Mapping[str, Any]) -> bool:
    """A citation satisfies an expectation when every pinned field agrees."""
    filename = expect.get("filename")
    if filename and _norm(filename) != _norm(citation.get("filename")):
        return False
    page = expect.get("page")
    if page is not None and int(page) != citation.get("page"):
        return False
    anchor = expect.get("anchor")
    if anchor and _norm(anchor) not in _norm(citation.get("anchor")):
        return False
    return True


def score_case(
    case: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    *,
    k: int,
) -> dict[str, Any]:
    """Score one case against the top-k citations."""
    top = list(citations)[: max(k, 0)]
    expected = _expected(case)
    answers = bool(case.get("answers", True))
    matched: list[dict[str, Any]] = []
    first_rank: int | None = None
    for index, citation in enumerate(top, start=1):
        hit = next((row for row in expected if _matches(row, citation)), None)
        if hit is None:
            continue
        matched.append({"expect": hit, "citation": citation, "rank": index})
        if first_rank is None:
            first_rank = index

    recall = (len(matched) / len(expected)) if expected else None
    # Anchor accuracy is judged against every pinned expectation, so a
    # multi-document case cannot pass on one of its two positions.
    pinned = [row for row in expected if row.get("anchor") is not None]
    anchor_hit = (
        all(any(_matches(row, citation) for citation in top) for row in pinned)
        if pinned
        else None
    )

    if answers:
        passed = bool(expected) and recall is not None and recall > 0.0
        if any(row.get("anchor") is not None for row in expected):
            passed = passed and bool(anchor_hit)
    else:
        passed = not top

    return {
        "id": str(case.get("id", "")),
        "category": str(case.get("category", "")),
        "query": str(case.get("query", "")),
        "answers": answers,
        "recall": recall,
        "mrr": (1.0 / first_rank) if first_rank else 0.0,
        "anchor_hit": anchor_hit,
        "predicted": [
            {
                "filename": row.get("filename"),
                "page": row.get("page"),
                "anchor": row.get("anchor"),
            }
            for row in top
        ],
        "passed": passed,
    }


def _mean(values: Iterable[float | None]) -> float | None:
    numbers = [value for value in values if value is not None]
    return (sum(numbers) / len(numbers)) if numbers else None


def aggregate(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Overall and per-category metrics."""
    def block(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        answerable = [row for row in rows if row["answers"]]
        reject = [row for row in rows if not row["answers"]]
        return {
            "cases": len(rows),
            "passed": sum(1 for row in rows if row["passed"]),
            "pass_rate": (sum(1 for row in rows if row["passed"]) / len(rows)) if rows else None,
            "recall": _mean(row["recall"] for row in answerable),
            "mrr": _mean(row["mrr"] for row in answerable),
            "anchor_hit_rate": _mean(
                1.0 if row["anchor_hit"] else 0.0
                for row in answerable
                if row["anchor_hit"] is not None
            ),
            "rejection_accuracy": _mean(
                1.0 if not row["predicted"] else 0.0 for row in reject
            ),
        }

    categories = sorted({row["category"] for row in results})
    return {
        "overall": block(results),
        "by_category": {name: block([row for row in results if row["category"] == name])
                        for name in categories},
    }


def load_cases(path: str) -> list[dict[str, Any]]:
    """Read a JSONL case file, skipping blank and ``#`` comment lines."""
    cases: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            try:
                case = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number} is not valid JSON: {exc}") from exc
            if not isinstance(case, dict):
                raise ValueError(f"{path}:{number} must be a JSON object")
            if not str(case.get("id") or "").strip():
                raise ValueError(f"{path}:{number} is missing id")
            if not str(case.get("query") or "").strip():
                raise ValueError(f"{path}:{number} is missing query")
            cases.append(case)
    return cases
