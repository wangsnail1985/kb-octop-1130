"""Generate and/or seed the campus mock dataset into the KB database.

Dataset layout (``mock/campus_mock.json``):
  - 1 system admin: ``admin`` (role=system_admin)
  - 5 schools (``school01``..``school05``), each with a school admin
    ``sadmin01``..``sadmin05`` (role=school_admin)
  - 5 departments per school (25 total), each with a department admin
    display name ``padmin01``..``padmin05`` (unique login sub ``s01_padmin01``..``s05_padmin05``,
    role=dept_admin) and one read-only consumer
    ``user01``..``user05`` (login sub ``s01_user01``..``s05_user05``, role=dept_user)
  - 5 knowledge bases per department: ``kb01``..``kb05`` (125 total, scope=department)

Usage:
    # Seed from mock/campus_mock.json (idempotent; keeps existing providers/settings)
    uv run python scripts/seed_mock.py

    # Wipe existing users & knowledge bases before seeding a clean mock dataset
    uv run python scripts/seed_mock.py --reset

    # Regenerate mock/campus_mock.json from the canonical generator
    uv run python scripts/seed_mock.py --write-json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

DEFAULT_MOCK_JSON = REPO_ROOT / "mock" / "campus_mock.json"

_SCHOOL_NAMES = (
    "第一实验学校",
    "第二实验学校",
    "第三实验学校",
    "第四实验学校",
    "第五实验学校",
)

_DEPT_NAMES = (
    "教务处",
    "德育处",
    "信息中心",
    "科研处",
    "总务处",
)

_KB_ICONS = (
    "book-open",
    "graduation-cap",
    "database",
    "folder-kanban",
    "file-text",
)


def build_campus_mock_data() -> dict[str, Any]:
    """Build the canonical 1-admin / 5-school / 25-dept / 125-kb mock payload."""
    users: list[dict[str, Any]] = [
        {
            "sub": "admin",
            "name": "admin",
            "role": "system_admin",
            "school_id": "",
            "school_name": "",
            "departments": [],
        }
    ]
    schools: list[dict[str, Any]] = []
    knowledge_bases: list[dict[str, Any]] = []

    for s_idx, school_name in enumerate(_SCHOOL_NAMES, start=1):
        school_id = f"school{s_idx:02d}"
        school_admin_sub = f"sadmin{s_idx:02d}"
        school_depts: list[dict[str, Any]] = []

        users.append(
            {
                "sub": school_admin_sub,
                "name": school_admin_sub,
                "role": "school_admin",
                "school_id": school_id,
                "school_name": school_name,
                "departments": [],
            }
        )

        for d_idx, dept_name in enumerate(_DEPT_NAMES, start=1):
            dept_id = f"{school_id}_dept{d_idx:02d}"
            # ``users.sub`` is globally UNIQUE; prefix with ``sXX_`` so each school's
            # 5 department admins have distinct login subs while keeping display name ``padmin01..05``.
            padmin_label = f"padmin{d_idx:02d}"
            padmin_sub = f"s{s_idx:02d}_{padmin_label}"
            dept_entry = {
                "dept_id": dept_id,
                "name": dept_name,
                "school_id": school_id,
                "school_name": school_name,
            }
            users.append(
                {
                    "sub": padmin_sub,
                    "name": padmin_label,
                    "role": "dept_admin",
                    "school_id": school_id,
                    "school_name": school_name,
                    "departments": [dept_entry],
                }
            )

            # One read-only consumer per department, so the ``dept_user``
            # permission branch can be exercised without hand-editing claims.
            # Same ``sXX_`` prefix rule as the department admins.
            user_label = f"user{d_idx:02d}"
            user_sub = f"s{s_idx:02d}_{user_label}"
            users.append(
                {
                    "sub": user_sub,
                    "name": user_label,
                    "role": "dept_user",
                    "school_id": school_id,
                    "school_name": school_name,
                    "departments": [dept_entry],
                }
            )

            dept_kb_names: list[str] = []
            for k_idx in range(1, 6):
                kb_name = f"kb{k_idx:02d}"
                dept_kb_names.append(kb_name)
                knowledge_bases.append(
                    {
                        "owner_sub": padmin_sub,
                        "scope": "department",
                        "school_id": school_id,
                        "department_id": dept_id,
                        "name": kb_name,
                        "description": f"{school_name} · {dept_name} · {kb_name} 知识库",
                        "icon_name": _KB_ICONS[(k_idx - 1) % len(_KB_ICONS)],
                        "max_documents": 100,
                        "retrieval_mode": "basic",
                    }
                )

            school_depts.append(
                {
                    "dept_id": dept_id,
                    "name": dept_name,
                    "admin_sub": padmin_sub,
                    "admin_name": padmin_label,
                    "readonly_sub": user_sub,
                    "readonly_name": user_label,
                    "knowledge_bases": dept_kb_names,
                }
            )

        schools.append(
            {
                "school_id": school_id,
                "name": school_name,
                "admin_sub": school_admin_sub,
                "departments": school_depts,
            }
        )

    return {
        "meta": {
            "description": "校级知识库（智慧校园数据底座）Mock 数据集",
            "system_admin": "admin",
            "schools": len(schools),
            "departments_per_school": len(_DEPT_NAMES),
            "kbs_per_department": 5,
            "total_users": len(users),
            "total_knowledge_bases": len(knowledge_bases),
            "note": (
                "由于 users.sub 全局唯一，5 所学校的部门管理员登录账号(sub)为 "
                "s01_padmin01..s05_padmin05，显示姓名均为 padmin01..padmin05；"
                "部门只读用户登录账号为 s01_user01..s05_user05，显示姓名 user01..user05。"
            ),
        },
        "schools": schools,
        "users": users,
        "knowledge_bases": knowledge_bases,
    }


def write_mock_json(path: Path = DEFAULT_MOCK_JSON) -> dict[str, Any]:
    data = build_campus_mock_data()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def seed_mock_into_services(
    services: Any,
    data: dict[str, Any],
    *,
    reset: bool = False,
) -> dict[str, int]:
    """Insert mock users and knowledge bases into ``services`` (idempotent)."""
    if reset:
        with services.db.transaction() as conn:
            conn.execute("DELETE FROM knowledge_base_members")
            conn.execute("DELETE FROM knowledge_documents")
            conn.execute("DELETE FROM knowledge_bases")
            conn.execute("DELETE FROM users")

    user_ids_by_sub: dict[str, int] = {}
    for u in data["users"]:
        row = services.users_repo.upsert_from_claims(
            sub=u["sub"],
            name=u["name"],
            role=u["role"],
            school_id=u.get("school_id", ""),
            departments=u.get("departments", []),
            school_name=u.get("school_name", ""),
        )
        user_ids_by_sub[row.sub] = row.id

    embedding_model = (services.settings_repo.get("knowledge_embedding_model") or "").strip()

    existing_keys = {
        (kb.owner_user_id, kb.name) for kb in services.knowledge_repo.list_all()
    }
    created = 0
    skipped = 0
    for kb in data["knowledge_bases"]:
        owner_id = user_ids_by_sub[kb["owner_sub"]]
        key = (owner_id, kb["name"])
        if key in existing_keys:
            skipped += 1
            continue
        services.knowledge_repo.create_base(
            owner_user_id=owner_id,
            name=kb["name"],
            description=kb.get("description", ""),
            scope=kb.get("scope", "department"),
            school_id=kb.get("school_id", ""),
            department_id=kb.get("department_id", ""),
            icon_name=kb.get("icon_name", "book-open"),
            embedding_model=embedding_model,
            max_documents=int(kb.get("max_documents", 100)),
        )
        existing_keys.add(key)
        created += 1

    return {
        "users": len(user_ids_by_sub),
        "kbs_created": created,
        "kbs_skipped": skipped,
        "kbs_total": len(existing_keys),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        type=Path,
        default=DEFAULT_MOCK_JSON,
        help="Path to mock JSON file (default: mock/campus_mock.json).",
    )
    parser.add_argument(
        "--write-json",
        action="store_true",
        help="Generate/overwrite mock/campus_mock.json without touching the database.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing users & knowledge bases before seeding (keeps model providers & settings).",
    )
    args = parser.parse_args()

    if args.write_json:
        data = write_mock_json(args.json)
        meta = data["meta"]
        print(
            f"wrote {args.json}: users={meta['total_users']} "
            f"schools={meta['schools']} kbs={meta['total_knowledge_bases']}"
        )
        return 0

    if not args.json.is_file():
        data = write_mock_json(args.json)
    else:
        data = json.loads(args.json.read_text(encoding="utf-8"))

    from kb.config import load_config
    from kb.db.services import build_services

    services = build_services(load_config())
    stats = seed_mock_into_services(services, data, reset=args.reset)
    print(
        f"seeded mock data: users={stats['users']} "
        f"kbs_created={stats['kbs_created']} kbs_skipped={stats['kbs_skipped']} "
        f"kbs_total={stats['kbs_total']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
