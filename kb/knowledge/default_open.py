"""Knowledge-base selection defaults (chat-turn stamping removed)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from kb.db.repos.knowledge import KnowledgeBaseRow


def merge_knowledge_base_ids(
    visible_bases: Sequence[KnowledgeBaseRow],
    explicit_ids: list[str] | None,
    *,
    owner_user_id: int,
    extra_ids: Sequence[str] | None = None,
) -> list[str]:
    """Use the actor's own default-open bases when a turn omits a list.

    ``default_open`` is per-owner preference: shared bases marked default-open
    are auto-injected only for the creating user, not for other viewers.
    ``extra_ids`` (expert composer picks) are unioned in when still visible.
    """
    if explicit_ids is not None:
        return list(explicit_ids)
    selected: list[str] = []
    visible_ids = {base.id for base in visible_bases}
    for base in visible_bases:
        if base.default_open and int(base.owner_user_id) == int(owner_user_id):
            selected.append(base.id)
    for kb_id in extra_ids or []:
        text = str(kb_id).strip()
        if text and text in visible_ids and text not in selected:
            selected.append(text)
    return selected
