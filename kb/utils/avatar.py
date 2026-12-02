"""Knowledge-base portrait storage (file-backed, ports the avatar helper surface).

The original design stored avatars through a DB repo; this service keeps the same
call signatures the router uses but persists bytes under ``<data>/avatars/kb/``.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi.responses import Response

KIND_KNOWLEDGE_BASE = "knowledge_base"

_ICON = re.compile(r"[a-z0-9-]{1,32}")
_STEM = re.compile(r"[A-Za-z0-9_-]{1,64}")


def clean_avatar_icon(raw: str | None) -> str | None:
    text = (raw or "").strip().lower()
    if not text:
        return None
    return text if _ICON.fullmatch(text) else None


def _stem(key: str) -> str:
    if _STEM.fullmatch(key) is None:
        raise ValueError("invalid avatar key")
    return key


class FileAvatarStore:
    """One avatar namespace persisted as files under ``root``."""

    def __init__(self, root: Path, kind: str) -> None:
        self._dir = root / kind
        self._kind = kind

    def _path(self, key: str) -> Path:
        return self._dir / f"{_stem(key)}"

    def url(self, key: str, api_path: str) -> str | None:
        if self.read_bytes_if_present(key) is None:
            return None
        return api_path

    def read_bytes_if_present(self, key: str) -> bytes | None:
        path = self._path(key)
        if path.is_file():
            try:
                return path.read_bytes()
            except OSError:
                return None
        return None

    def write(self, key: str, data: bytes) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(key).write_bytes(data)

    def read(self, key: str) -> tuple[bytes, str] | None:
        data = self.read_bytes_if_present(key)
        if data is None:
            return None
        media_type = mimetypes.guess_type(self._path(key).name)[0] or "application/octet-stream"
        return data, media_type

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def response(self, key: str) -> Response:
        found = self.read(key)
        if found is None:
            return Response(status_code=404)
        data, media_type = found
        return Response(
            content=data,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )


def profile_avatar_url(store: FileAvatarStore, key: str, api_path: str) -> str | None:
    return store.url(key, api_path)


def write_profile_avatar(store: FileAvatarStore, key: str, data: bytes) -> None:
    store.write(key, data)


def read_profile_avatar(store: FileAvatarStore, key: str) -> tuple[bytes, str] | None:
    return store.read(key)


def delete_profile_avatar(store: FileAvatarStore, key: str) -> None:
    store.delete(key)


def avatar_response(store: FileAvatarStore, key: str) -> Response:
    return store.response(key)
