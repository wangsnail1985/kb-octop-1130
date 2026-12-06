"""Convert a T2Ranking slice into the evaluation JSONL format plus corpus files.

The public set follows the same case shape as ``eval/campus_eval.jsonl`` so
``scripts/eval_retrieval.py`` can score it unchanged: every T2Ranking passage
becomes one document, and the query's relevant passages become ``expect``
entries.

Inputs (see ``docs/evaluation/README.md``)::

    data/t2ranking/corpus.parquet     id, text   (C-MTEB/T2Retrieval)
    data/t2ranking/qrels.dev.tsv      qid, pid   (THUIR retrieval qrels)

The two id spaces are the same: C-MTEB stores the THUIR ``pid`` as a string,
so they join directly.

Usage::

    .venv/Scripts/python.exe scripts/convert_t2ranking.py --queries 30
    .venv/Scripts/python.exe scripts/convert_t2ranking.py --queries 10000 --out eval/t2ranking_1w.jsonl
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_DATA_DIR = ROOT / "data" / "t2ranking"
DEFAULT_OUT = ROOT / "eval" / "t2ranking.jsonl"
DEFAULT_CORPUS_DIR = ROOT / "eval" / "t2ranking_corpus"

# T2Ranking passages are search-engine snippets with markup noise; strip the
# HTML breaks and images so the indexed text matches the query wording.
_NOISE = ("<br>", "<br/>", "<br />", "<img>", "<p>", "</p>", "<b>", "</b>")


def _clean(text: str) -> str:
    for token in _NOISE:
        text = text.replace(token, " ")
    return " ".join(text.split()).strip()


def _stratum(qid: str, pids: list[str], query: str) -> str:
    """Label a query by shape: how many relevant passages, how long it is.

    Used to sample a representative mix instead of one homogeneous slice.
    """
    count = len(pids)
    if count <= 2:
        width = "few"
    elif count <= 6:
        width = "mid"
    else:
        width = "many"
    length = "long" if len(query) >= 12 else "short"
    return f"{width}-{length}"


def _load_qrels(path: Path) -> dict[str, list[str]]:
    positives: dict[str, list[str]] = {}
    with path.open(encoding="utf-8") as handle:
        reader = csv.reader(handle, delimiter="\t")
        next(reader, None)  # header
        for row in reader:
            if len(row) < 2:
                continue
            positives.setdefault(row[0], []).append(row[1])
    return positives


def _load_queries(path: Path) -> dict[str, str]:
    queries: dict[str, str] = {}
    with path.open(encoding="utf-8") as handle:
        reader = csv.reader(handle, delimiter="\t")
        next(reader, None)  # header
        for row in reader:
            if len(row) < 2:
                continue
            queries[row[0]] = row[1]
    return queries


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert a T2Ranking slice to eval JSONL.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS_DIR)
    parser.add_argument(
        "--queries",
        type=int,
        default=30,
        help="How many queries to keep (the campus sample uses 30).",
    )
    parser.add_argument(
        "--max-positives",
        type=int,
        default=8,
        help="Cap on expected passages per query; keeps recall@k meaningful.",
    )
    parser.add_argument(
        "--distractors",
        type=int,
        default=0,
        help=(
            "Extra non-relevant passages to index as distractors. Without them a "
            "small slice is trivially retrievable, so the score says nothing."
        ),
    )
    parser.add_argument("--seed", type=int, default=2026, help="Sampling seed.")
    args = parser.parse_args()

    import pandas as pd

    corpus_path = args.data_dir / "corpus.parquet"
    qrels_path = args.data_dir / "qrels.dev.tsv"
    queries_path = args.data_dir / "queries.dev.tsv"
    for path in (corpus_path, qrels_path, queries_path):
        if not path.is_file():
            print(f"missing input: {path}", file=sys.stderr)
            return 2

    corpus = pd.read_parquet(corpus_path)
    corpus = {str(row["id"]): str(row["text"]) for _, row in corpus.iterrows()}
    positives = _load_qrels(qrels_path)
    queries = _load_queries(queries_path)

    # Only queries whose passages are all present in the corpus can be scored.
    usable = [
        qid
        for qid, pids in positives.items()
        if qid in queries and all(pid in corpus for pid in pids)
    ]
    rng = random.Random(args.seed)
    rng.shuffle(usable)

    # Stratify by query shape so the sample covers different kinds of question
    # instead of one homogeneous slice: how many relevant passages a query has
    # (how hard it is to find them) and how long the query is (how specific it
    # reads). Sampling per stratum keeps every kind represented.
    strata: dict[str, list[str]] = {}
    for qid in usable:
        strata.setdefault(_stratum(qid, positives[qid], queries[qid]), []).append(qid)

    quota = max(args.queries // max(len(strata), 1), 1)
    selected: list[str] = []
    for name in sorted(strata):
        members = strata[name]
        rng.shuffle(members)
        selected.extend(members[:quota])
        print(f"  stratum {name}: {len(members)} available, taking {min(quota, len(members))}")
    # Top up from the remaining pool if the strata were too small.
    if len(selected) < args.queries:
        extra = [qid for qid in usable if qid not in set(selected)]
        rng.shuffle(extra)
        selected.extend(extra[: args.queries - len(selected)])
    selected = sorted(selected[: args.queries])

    args.corpus_dir.mkdir(parents=True, exist_ok=True)
    for stale in args.corpus_dir.glob("*.md"):
        stale.unlink()

    cases: list[dict[str, object]] = []
    used_passages: dict[str, str] = {}
    for qid in selected:
        pids = positives[qid][: args.max_positives]
        expect = []
        for pid in pids:
            text = _clean(corpus[pid])
            if not text:
                continue
            filename = f"{pid}.md"
            used_passages[filename] = text
            expect.append({"filename": filename})
        if not expect:
            continue
        cases.append(
            {
                "id": f"t2r-{qid}",
                "category": _stratum(qid, positives[qid], queries[qid]),
                "query": queries[qid],
                "expect": expect,
                "answers": True,
            }
        )

    for filename, text in used_passages.items():
        (args.corpus_dir / filename).write_text(f"# {filename[:-3]}\n\n{text}\n", encoding="utf-8")

    # Distractors: passages that are not relevant to the selected queries, so
    # the corpus resembles a real one and the ranking has to discriminate. The
    # public corpus only holds qrels-hit passages, so the pool is the passages
    # that are relevant to *other* queries - same distribution, no overlap.
    if args.distractors > 0:
        relevant = {pid for qid in selected for pid in positives.get(qid, [])}
        pool = [pid for pid in corpus if pid not in relevant and len(corpus[pid].strip()) > 30]
        rng.shuffle(pool)
        added = 0
        for pid in pool:
            if added >= args.distractors:
                break
            text = _clean(corpus[pid])
            if not text:
                continue
            filename = f"{pid}.md"
            used_passages.setdefault(filename, text)
            (args.corpus_dir / filename).write_text(
                f"# {filename[:-3]}\n\n{text}\n", encoding="utf-8"
            )
            added += 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as handle:
        for case in cases:
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")

    print(f"cases:   {len(cases)} -> {args.out}")
    print(f"passages:{len(used_passages)} -> {args.corpus_dir}")
    avg = sum(len(case["expect"]) for case in cases) / max(len(cases), 1)
    print(f"avg expected passages per query: {avg:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
