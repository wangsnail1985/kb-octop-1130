"""Instance-level key/value settings."""

from __future__ import annotations

from kb.db.pool import DatabasePool


class SettingsRepo:
    """Namespaced string settings persisted in the ``settings`` table."""

    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def get(self, key: str) -> str | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        value = row["value"]
        return str(value) if value is not None else None

    def set(self, key: str, value: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def delete(self, key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
