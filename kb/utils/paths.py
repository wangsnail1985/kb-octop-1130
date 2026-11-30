"""Filesystem layout for the standalone knowledge service data directory."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PathLayout:
    root: Path

    @classmethod
    def from_env(cls) -> PathLayout:
        """Resolve data root from ``KB_DATA_DIR`` (default ``./data``)."""
        raw = os.environ.get("KB_DATA_DIR", "").strip()
        if raw:
            return cls(Path(raw).expanduser().resolve())
        return cls(Path("./data").expanduser().resolve())

    @property
    def knowledge_dir(self) -> Path:
        """Global knowledge base files: ``<data>/knowledge/``."""
        return self.root / "knowledge"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    def ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root
