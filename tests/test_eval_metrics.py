"""Retrieval-eval metric units plus the in-repo case set's integrity.

The metric tests run in CI without a model or network; the corpus test only
checks that every expectation points at a bundled document.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kb.knowledge.evaluation.metrics import aggregate, load_cases, parse_citations, score_case

ROOT = Path(__file__).resolve().parent.parent
EVAL_FILE = ROOT / "eval" / "campus_eval.jsonl"
CORPUS_DIR = ROOT / "eval" / "corpus"

MARKER_PREFIX = "<!--octop-kb-citations:"
MARKER_SUFFIX = "-->"


def _output(citations: list[dict]) -> str:
    payload = json.dumps(citations, ensure_ascii=False, separators=(",", ":"))
    return f"preamble\n\nbody text\n\n{MARKER_PREFIX}{payload}{MARKER_SUFFIX}"


CITATION = {
    "kb_id": "K1",
    "kb_name": "教务库",
    "doc_id": "D1",
    "filename": "教师评优办法.md",
    "path": "教师评优办法.md",
    "anchor": "§2.1 评选条件",
}


class TestParseCitations:
    def test_reads_marker_payload(self) -> None:
        assert parse_citations(_output([CITATION])) == [CITATION]

    def test_empty_and_plain_text(self) -> None:
        assert parse_citations("") == []
        assert parse_citations("no citations here") == []

    def test_malformed_payload(self) -> None:
        assert parse_citations(f"{MARKER_PREFIX}not-json{MARKER_SUFFIX}") == []


class TestScoreCase:
    def test_hit_with_anchor(self) -> None:
        case = {"id": "c1", "category": "anchor", "query": "q",
                "expect": [{"filename": "教师评优办法.md", "anchor": "§2.1"}], "answers": True}
        result = score_case(case, [CITATION], k=8)
        assert result["passed"] is True
        assert result["recall"] == 1.0
        assert result["mrr"] == 1.0
        assert result["anchor_hit"] is True

    def test_wrong_anchor_fails(self) -> None:
        case = {"id": "c2", "category": "anchor", "query": "q",
                "expect": [{"filename": "教师评优办法.md", "anchor": "§5"}], "answers": True}
        result = score_case(case, [CITATION], k=8)
        assert result["passed"] is False
        assert result["recall"] == 0.0

    def test_rank_contributes_to_mrr(self) -> None:
        other = dict(CITATION, filename="无关.md", doc_id="D0", anchor="§1")
        case = {"id": "c3", "category": "anchor", "query": "q",
                "expect": [{"filename": "教师评优办法.md"}], "answers": True}
        result = score_case(case, [other, CITATION], k=8)
        assert result["mrr"] == pytest.approx(0.5)

    def test_k_cutoff(self) -> None:
        other = dict(CITATION, filename="无关.md", doc_id="D0", anchor="§1")
        case = {"id": "c4", "category": "anchor", "query": "q",
                "expect": [{"filename": "教师评优办法.md"}], "answers": True}
        assert score_case(case, [other, CITATION], k=1)["passed"] is False

    def test_rejection_case(self) -> None:
        case = {"id": "c5", "category": "reject", "query": "q", "expect": [], "answers": False}
        assert score_case(case, [], k=8)["passed"] is True
        assert score_case(case, [CITATION], k=8)["passed"] is False

    def test_multi_document_case_needs_every_pinned_anchor(self) -> None:
        second = dict(CITATION, doc_id="D2", filename="学生请假管理规定.md", anchor="§4 销假与补假")
        case = {"id": "c6", "category": "multi", "query": "q",
                "expect": [{"filename": "教师评优办法.md", "anchor": "§2.1"},
                           {"filename": "学生请假管理规定.md", "anchor": "§4"}],
                "answers": True}
        assert score_case(case, [CITATION], k=8)["passed"] is False
        assert score_case(case, [CITATION, second], k=8)["passed"] is True


class TestAggregate:
    def test_overall_and_by_category(self) -> None:
        rows = [
            {"id": "a", "category": "anchor", "answers": True, "recall": 1.0,
             "mrr": 1.0, "anchor_hit": True, "passed": True, "predicted": [CITATION]},
            {"id": "b", "category": "anchor", "answers": True, "recall": 0.0,
             "mrr": 0.0, "anchor_hit": False, "passed": False, "predicted": []},
            {"id": "c", "category": "reject", "answers": False, "recall": None,
             "mrr": 0.0, "anchor_hit": None, "passed": True, "predicted": []},
        ]
        report = aggregate(rows)
        assert report["overall"]["passed"] == 2
        assert report["overall"]["pass_rate"] == pytest.approx(2 / 3)
        assert report["overall"]["recall"] == pytest.approx(0.5)
        assert report["overall"]["rejection_accuracy"] == pytest.approx(1.0)
        assert report["by_category"]["anchor"]["cases"] == 2
        assert report["by_category"]["reject"]["cases"] == 1


class TestCampusEvalSet:
    def test_case_file_loads(self) -> None:
        cases = load_cases(str(EVAL_FILE))
        assert len(cases) == 30
        assert len({case["id"] for case in cases}) == 30

    def test_categories_cover_the_report_findings(self) -> None:
        cases = load_cases(str(EVAL_FILE))
        categories = {case["category"] for case in cases}
        assert {"anchor", "multi", "count", "reject", "table"} <= categories
        assert sum(1 for case in cases if not case["answers"]) >= 3

    def test_every_expectation_points_at_bundled_corpus(self) -> None:
        bundled = {path.name for path in CORPUS_DIR.glob("*.md")}
        assert bundled, "eval corpus missing"
        for case in load_cases(str(EVAL_FILE)):
            for row in case.get("expect") or []:
                assert row["filename"] in bundled, (case["id"], row["filename"])
                if "anchor" in row:
                    assert str(row["anchor"]).startswith("§"), case["id"]

    def test_reject_cases_have_no_expectation(self) -> None:
        for case in load_cases(str(EVAL_FILE)):
            if not case["answers"]:
                assert case.get("expect") in (None, []), case["id"]

    def test_load_cases_rejects_broken_lines(self, tmp_path: Path) -> None:
        broken = tmp_path / "bad.jsonl"
        broken.write_text('{"id": "x"}\n', encoding="utf-8")
        with pytest.raises(ValueError):
            load_cases(str(broken))
