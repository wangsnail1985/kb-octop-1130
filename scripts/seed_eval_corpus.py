"""Upload the evaluation corpus into one department knowledge base.

Run once before ``scripts/eval_retrieval.py``. Requires a configured model
(``.env``) because indexing embeds the documents; without it the upload is
rejected by the knowledge gate.

Usage::

    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --reset
    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --sub s01_padmin01 --kb "评测语料库"
    # a public corpus (T2Ranking) lives in its own base so it cannot pollute
    # the business evaluation:
    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --sub s02_padmin01 \
        --kb "T2Ranking公开集" --corpus-dir eval/t2ranking_corpus --max-documents 5000
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CORPUS_DIR = ROOT / "eval" / "corpus"
DEFAULT_KB_NAME = "评测语料库"
DEFAULT_ADMIN_SUB = "s01_padmin01"

# How many documents to upload and index at a time. The remote embedding API
# is the bottleneck, so a bounded window keeps the run predictable.
_UPLOAD_BATCH = 50


def _pick_admin(services, sub: str | None):
    if sub:
        user = services.users_repo.get_by_sub(sub)
        if user is None:
            raise SystemExit(f"no such user: {sub}")
        return user
    for candidate in ("s01_padmin01", "sadmin01", "admin"):
        user = services.users_repo.get_by_sub(candidate)
        if user is not None:
            return user
    users = services.users_repo.list_all()
    if not users:
        raise SystemExit("no users; run scripts/seed_mock.py --reset first")
    return users[0]


def _ensure_base(services, user, name: str, max_documents: int) -> str:
    for base in services.knowledge_repo.list_all():
        if base.owner_user_id == user.id and base.name == name:
            if base.max_documents < max_documents:
                services.knowledge_repo.update_base(base.id, max_documents=max_documents)
                print(f"raised {name} max_documents to {max_documents}")
            return base.id
    dept = user.departments[0] if user.departments else {}
    base = services.knowledge_repo.create_base(
        owner_user_id=user.id,
        name=name,
        description="检索评测语料（scripts/seed_eval_corpus.py 导入）",
        scope="department" if user.departments else "school",
        school_id=user.school_id,
        department_id=str(dept.get("dept_id") or ""),
        icon_name="graduation-cap",
        max_documents=max_documents,
    )
    print(f"created base {base.id} ({base.name})")
    return base.id


async def _seed(args: argparse.Namespace) -> int:
    from kb.config import load_config
    from kb.db.services import build_services
    from kb.knowledge.ingest.jobs import enqueue_index_document, index_documents_batch
    from kb.knowledge.service import KnowledgeService

    corpus_dir = Path(args.corpus_dir) if args.corpus_dir else CORPUS_DIR
    files = sorted(corpus_dir.glob("*.md"))
    if not files:
        raise SystemExit(f"no corpus files under {corpus_dir}")

    services = build_services(load_config())
    user = _pick_admin(services, args.sub)
    kb_id = _ensure_base(services, user, args.kb, args.max_documents)
    service = KnowledgeService(services)

    if args.reset:
        # Delete through the repository in one pass. The service path also
        # rewrites the index, graph and blob store per document, which is slow
        # and races the uploads that follow, leaving rows behind and tripping
        # the (kb_id, path) unique constraint. The sidecar index is one file
        # per base, so removing it resets the vector store in one step.
        from kb.knowledge.retrieval.backend import open_knowledge_index

        documents = services.knowledge_repo.list_documents(kb_id)
        for document in documents:
            services.knowledge_repo.delete_document(document.id)
        try:
            index_path = open_knowledge_index(services, kb_id).path
            index_path.unlink(missing_ok=True)
        except Exception:
            # The index is rebuilt on import; a stale one is not fatal.
            pass
        print(f"cleared {len(documents)} existing documents in {kb_id}")

    from kb.errors import KbError

    # Resume support: without --reset, documents that are already indexed are
    # left alone, so a run interrupted by a network error can be continued.
    # Rows that failed or were left pending are removed first: their path
    # would collide with the re-upload (unique on kb_id + path).
    existing = {}
    if not args.reset:
        for document in services.knowledge_repo.list_documents(kb_id):
            if document.is_dir:
                continue
            if document.status == "ready":
                existing[document.filename] = document
                continue
            services.knowledge_repo.delete_document(document.id)

    started = time.time()
    queued = 0
    indexed = 0
    skipped = 0
    pending = []
    for path in files:
        found = existing.get(path.name)
        if found is not None and found.status == "ready":
            skipped += 1
            continue
        pending.append(path)
    if skipped:
        print(f"skipping {skipped} documents that are already ready")

    for start in range(0, len(pending), _UPLOAD_BATCH):
        batch = pending[start : start + _UPLOAD_BATCH]
        doc_ids: list[str] = []
        for path in batch:
            content = path.read_bytes()
            try:
                document = service.upload_document(
                    kb_id,
                    actor_user_id=user.id,
                    filename=path.name,
                    content_type="text/markdown",
                    content=content,
                )
            except KbError as exc:
                print(f"cannot index {path.name}: {exc.message}", file=sys.stderr)
                print("configure KB_MODEL_* in .env, then re-run", file=sys.stderr)
                return 2
            doc_ids.append(document.id)
            queued += 1
        if args.batch_index:
            # One embedding round-trip for the whole batch instead of one per
            # document; this is what makes a multi-thousand document corpus
            # seed in minutes rather than hours.
            indexed += await asyncio.get_running_loop().run_in_executor(
                None, index_documents_batch, services, kb_id, doc_ids
            )
        else:
            tasks = [
                enqueue_index_document(services, kb_id, doc_id) for doc_id in doc_ids
            ]
            await asyncio.gather(*tasks)
            indexed += len(doc_ids)
        done = min(start + _UPLOAD_BATCH, len(pending))
        rate = done / max(time.time() - started, 0.001)
        print(f"indexed {done}/{len(pending)} ({rate:.1f} docs/s)", flush=True)

    print(f"indexed {indexed}/{queued} documents in {time.time() - started:.1f}s")

    deadline = time.time() + args.timeout
    while time.time() < deadline:
        states = {
            document.filename: document.status
            for document in services.knowledge_repo.list_documents(kb_id)
            if not document.is_dir
        }
        if states and all(state == "ready" for state in states.values()):
            print("all documents ready")
            print(f"kb_id={kb_id} owner={user.sub}")
            return 0
        if any(state == "failed" for state in states.values()):
            print(f"indexing failed: {states}", file=sys.stderr)
            return 2
        time.sleep(1)
    print(f"timed out waiting for indexing: {states}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the evaluation corpus.")
    parser.add_argument("--sub", default=None, help=f"Owner sub (default {DEFAULT_ADMIN_SUB}).")
    parser.add_argument("--kb", default=DEFAULT_KB_NAME, help="Knowledge base name.")
    parser.add_argument(
        "--corpus-dir",
        default=None,
        help="Directory of markdown corpus files (default eval/corpus).",
    )
    parser.add_argument(
        "--max-documents",
        type=int,
        default=200,
        help="Document capacity of the knowledge base.",
    )
    parser.add_argument("--reset", action="store_true", help="Delete existing docs in that base.")
    parser.add_argument(
        "--batch-index",
        action="store_true",
        help="Embed a whole batch of documents in one remote request (bulk seeding).",
    )
    parser.add_argument("--timeout", type=int, default=180, help="Seconds to wait for indexing.")
    return asyncio.run(_seed(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
