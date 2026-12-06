"""Run the retrieval evaluation set against a local knowledge base.

Two layers, matching the review report's recommendation:

- this script scores an in-repo JSONL set (``eval/campus_eval.jsonl``) through
  the real retrieval pipeline and prints recall@k / MRR / anchor hit / rejection;
- public corpora (MIRACL-zh, T2Ranking, BEIR) are *converted* into the same
  JSONL shape once, then scored here — see ``docs/evaluation/README.md`` for the mapping.

Usage::

    # 1) seed the bundled campus corpus into a department base (once)
    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --reset

    # 2) run the evaluation (needs the model config from .env)
    .venv/Scripts/python.exe scripts/eval_retrieval.py --k 8

    # gate a build: non-zero exit when recall@k drops below the threshold
    .venv/Scripts/python.exe scripts/eval_retrieval.py --min-pass 0.8

Exit codes: 0 = passed, 1 = below threshold, 2 = setup problem.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_EVAL = ROOT / "eval" / "campus_eval.jsonl"


def _load_actor(services: Any, sub: str | None) -> Any:
    """Pick the caller whose visible bases include the evaluation corpus."""
    if sub:
        user = services.users_repo.get_by_sub(sub)
        if user is None:
            raise SystemExit(f"no such user: {sub}")
        return user
    users = services.users_repo.list_all()
    for role in ("dept_admin", "school_admin", "system_admin"):
        for user in users:
            if user.role == role and user.departments:
                return user
    for user in users:
        if user.role == "system_admin":
            return user
    raise SystemExit("no user available; run scripts/seed_mock.py --reset first")


def _select_bases(services: Any, user: Any, only: list[str] | None = None) -> list[str]:
    from kb.knowledge.service import KnowledgeService

    service = KnowledgeService(services)
    rows = service.list_visible_bases(actor_user_id=user.id, is_admin=user.role == "system_admin")
    wanted = {name.strip() for name in (only or []) if name.strip()}
    if wanted:
        rows = [base for base in rows if base.name in wanted]
        missing = wanted - {base.name for base in rows}
        if missing:
            raise SystemExit(f"no visible knowledge base named: {', '.join(sorted(missing))}")
    with_docs = [
        base.id
        for base in rows
        if any(
            document.status == "ready" and not document.is_dir
            for document in services.knowledge_repo.list_documents(base.id)
        )
    ]
    if not with_docs:
        raise SystemExit(
            "no indexed documents found; run scripts/seed_eval_corpus.py --reset "
            "after configuring the model in .env"
        )
    return with_docs


def _modes(services: Any, kb_ids: list[str], mode: str) -> dict[str, str]:
    return {kb_id: mode for kb_id in kb_ids}


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the knowledge retrieval set.")
    parser.add_argument("--eval", type=Path, default=DEFAULT_EVAL, help="JSONL case file.")
    parser.add_argument("--k", type=int, default=8, help="Citations considered for recall.")
    parser.add_argument(
        "--user", default=None, help="Caller sub (default: first department admin)."
    )
    parser.add_argument(
        "--kb",
        action="append",
        default=None,
        help=(
            "Restrict the search to these knowledge-base names (repeatable). "
            "Use it to keep a public corpus from mixing with the business one."
        ),
    )
    parser.add_argument(
        "--mode",
        default="basic",
        choices=("basic", "advanced"),
        help="advanced enables PageIndex LLM + graph entity seeding.",
    )
    parser.add_argument(
        "--min-pass",
        type=float,
        default=None,
        help="Fail (exit 1) when the pass rate is below this value.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON instead of a table.")
    parser.add_argument(
        "--verbose", action="store_true", help="List every case with its prediction."
    )
    args = parser.parse_args()

    from kb.config import load_config
    from kb.db.services import build_services
    from kb.errors import KbError
    from kb.knowledge.evaluation.metrics import aggregate, load_cases, score_case
    from kb.knowledge.retrieval.retrieve import retrieve_context

    cases = load_cases(str(args.eval))
    services = build_services(load_config())
    user = _load_actor(services, args.user)
    try:
        kb_ids = _select_bases(services, user, args.kb)
    except KbError as exc:
        print(f"setup problem: {exc.message}", file=sys.stderr)
        return 2
    modes = _modes(services, kb_ids, args.mode)

    async def run() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for case in cases:
            text = await retrieve_context(
                services,
                user_id=user.id,
                is_admin=user.role == "system_admin",
                query=str(case["query"]),
                knowledge_base_ids=kb_ids,
                knowledge_base_modes=modes,
                k=args.k,
                locale="zh",
            )
            from kb.knowledge.evaluation.metrics import parse_citations

            results.append(score_case(case, parse_citations(text), k=args.k))
        return results

    results = asyncio.run(run())
    report = aggregate(results)

    if args.json:
        print(json.dumps({"overall": report["overall"], "by_category": report["by_category"],
                          "cases": results if args.verbose else None}, ensure_ascii=False, indent=2))
    else:
        overall = report["overall"]
        print(f"user={user.sub} bases={len(kb_ids)} mode={args.mode} k={args.k}")
        print(
            "overall: "
            f"pass={overall['passed']}/{overall['cases']} "
            f"({(overall['pass_rate'] or 0.0):.1%}) "
            f"recall={_fmt(overall['recall'])} mrr={_fmt(overall['mrr'])} "
            f"anchor={_fmt(overall['anchor_hit_rate'])} "
            f"reject={_fmt(overall['rejection_accuracy'])}"
        )
        for name, block in report["by_category"].items():
            print(
                f"  {name:<10} pass={block['passed']}/{block['cases']} "
                f"recall={_fmt(block['recall'])} mrr={_fmt(block['mrr'])}"
            )
        if args.verbose:
            print("\ncases:")
            for row in results:
                mark = "PASS" if row["passed"] else "FAIL"
                predicted = ", ".join(
                    f"{item['filename']}#{item['anchor'] or item['page'] or ''}"
                    for item in row["predicted"]
                ) or "-"
                print(f"  [{mark}] {row['id']:<6} {row['query']}\n         -> {predicted}")

    rate = report["overall"]["pass_rate"] or 0.0
    if args.min_pass is not None and rate < args.min_pass:
        print(f"below threshold: {rate:.1%} < {args.min_pass:.1%}", file=sys.stderr)
        return 1
    return 0


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


if __name__ == "__main__":
    raise SystemExit(main())
