"""Seed the standalone KB service from an existing Octop instance database.

Copies the model provider (name/base_url/api_key/models/extra) and the
knowledge feature settings so embedding works immediately. Values flow
database-to-database; secrets are never printed.

Usage:
    KB_DATA_DIR=./data .venv/Scripts/python.exe scripts/seed_provider.py \
        --from-octop "D:/octop-origin/.octop-data/octop.db" \
        --provider-name qwen

Or supply values directly:
    python scripts/seed_provider.py --name qwen --base-url ... --api-key ... \
        --models-json-file catalog.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kb.config import load_config
from kb.db.services import build_services

# Octop settings keys carried over into the standalone service.
_SETTINGS_KEYS = (
    "knowledge_bases_enabled",
    "knowledge_embedding_backend",
    "knowledge_embedding_model",
    "knowledge_embedding_provider_id",
    "knowledge_ocr_enabled",
    "knowledge_ocr_model",
    "knowledge_ocr_provider_id",
    "knowledge_rerank_enabled",
    "knowledge_rerank_provider_id",
    "knowledge_rerank_model",
    "knowledge_graph_enabled",
    "knowledge_graph_provider_id",
    "knowledge_graph_model",
)


def seed_from_octop(octop_db: str, provider_name: str | None) -> int:
    services = build_services(load_config())
    conn = sqlite3.connect(f"file:{octop_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    provider_row = None
    if provider_name:
        provider_row = conn.execute(
            "SELECT * FROM providers WHERE name = ?", (provider_name,)
        ).fetchone()
    else:
        provider_id = conn.execute(
            "SELECT value FROM settings WHERE key = 'knowledge_embedding_provider_id'"
        ).fetchone()
        if provider_id and provider_id["value"]:
            provider_row = conn.execute(
                "SELECT * FROM providers WHERE id = ?", (int(provider_id["value"]),)
            ).fetchone()
    if provider_row is None:
        provider_row = conn.execute("SELECT * FROM providers LIMIT 1").fetchone()
    if provider_row is None:
        print("no provider found in source database", file=sys.stderr)
        return 1

    row = services.provider_repo.upsert(
        name=str(provider_row["name"]),
        base_url=str(provider_row["base_url"] or ""),
        api_key=str(provider_row["api_key"] or ""),
        models=json.loads(provider_row["models_json"] or "[]"),
        extra=json.loads(provider_row["extra_json"] or "{}"),
        kind=str(provider_row["kind"] or "openai"),
    )
    print(f"provider seeded: name={row.name} id={row.id} models={len(row.models())}")

    copied = []
    for key in _SETTINGS_KEYS:
        src = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if src is None or src["value"] is None:
            continue
        value = str(src["value"])
        if key == "knowledge_embedding_provider_id":
            # Remap the Octop integer id to this service's provider id.
            value = row.id
        services.settings_repo.set(key, value)
        copied.append(key)
    print("settings copied:", ", ".join(copied))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-octop", help="Path to the source Octop octop.db")
    parser.add_argument("--provider-name", help="Provider row name in the source DB")
    args = parser.parse_args()
    if not args.from_octop:
        parser.error("--from-octop is required")
    return seed_from_octop(args.from_octop, args.provider_name)


if __name__ == "__main__":
    raise SystemExit(main())
