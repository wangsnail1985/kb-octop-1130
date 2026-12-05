"""Upload the evaluation corpus into one department knowledge base.

Run once before ``scripts/eval_retrieval.py``. Requires a configured model
(``.env``) because indexing embeds the documents; without it the upload is
rejected by the knowledge gate.

Usage::

    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --reset
    .venv/Scripts/python.exe scripts/seed_eval_corpus.py --sub s01_padmin01 --kb "评测语料库"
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


def _ensure_base(services, user, name: str) -> str:
    for base in services.knowledge_repo.list_all():
        if base.owner_user_id == user.id and base.name == name:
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
        max_documents=200,
    )
    print(f"created base {base.id} ({base.name})")
    return base.id


async def _seed(args: argparse.Namespace) -> int:
    from kb.config import load_config
    from kb.db.services import build_services
    from kb.knowledge.jobs import enqueue_index_document
    from kb.knowledge.service import KnowledgeService

    files = sorted(CORPUS_DIR.glob("*.md"))
    if not files:
        raise SystemExit(f"no corpus files under {CORPUS_DIR}")

    services = build_services(load_config())
    user = _pick_admin(services, args.sub)
    kb_id = _ensure_base(services, user, args.kb)
    service = KnowledgeService(services)

    if args.reset:
        for document in services.knowledge_repo.list_documents(kb_id):
            service.delete_document(kb_id, document.id, actor_user_id=user.id)
        print(f"cleared existing documents in {kb_id}")

    from kb.errors import KbError

    tasks = []
    for path in files:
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
        tasks.append(enqueue_index_document(services, kb_id, document.id))
        print(f"queued {path.name} -> {document.id}")

    started = time.time()
    await asyncio.gather(*tasks)
    print(f"indexed {len(tasks)} documents in {time.time() - started:.1f}s")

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
    parser.add_argument("--reset", action="store_true", help="Delete existing docs in that base.")
    parser.add_argument("--timeout", type=int, default=180, help="Seconds to wait for indexing.")
    return asyncio.run(_seed(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
