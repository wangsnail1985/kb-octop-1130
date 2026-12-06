"""Standalone knowledge-service configuration (env-driven)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

# Upload cap shared by the routers and the knowledge service.
DEFAULT_MAX_UPLOAD_MB = 100
MAX_MAX_UPLOAD_MB = 100


def upload_mb_to_bytes(limit_mb: int) -> int:
    return limit_mb * 1024 * 1024


@dataclass(frozen=True)
class DatabaseConfig:
    """Database connection settings (SQLite or PostgreSQL)."""

    driver: str = "sqlite"
    sqlite_path: str = "kb.db"
    host: str = "127.0.0.1"
    port: int = 5432
    database: str = "kb"
    user: str = "kb"
    password: str | None = None
    url: str | None = None  # verbatim KB_DATABASE_URL when set

    @property
    def is_sqlite(self) -> bool:
        return self.driver == "sqlite"

    @property
    def is_postgresql(self) -> bool:
        return self.driver == "postgresql"

    def resolve_sqlite_path(self, root: Path) -> Path:
        p = Path(self.sqlite_path)
        return p if p.is_absolute() else root / p

    def postgresql_conninfo(self) -> str:
        if self.driver != "postgresql":
            raise ValueError("postgresql_conninfo() requires driver=postgresql")
        if self.url:
            return self.url
        user = quote_plus(self.user)
        auth = user if not self.password else f"{user}:{quote_plus(self.password)}"
        return f"postgresql://{auth}@{self.host}:{self.port}/{self.database}"


@dataclass(frozen=True)
class OidcConfig:
    """External user-system OIDC contract (design doc §4.1).

    Empty ``issuer_url`` selects built-in dev login mode (no external system).
    """

    issuer_url: str = ""
    client_id: str = ""
    client_secret: str = ""
    jwks_url: str = ""
    userinfo_fallback: bool = False

    @property
    def enabled(self) -> bool:
        return bool(self.issuer_url)


@dataclass(frozen=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 8100
    data_dir: Path = field(default_factory=lambda: Path("./data"))
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    oidc: OidcConfig = field(default_factory=OidcConfig)
    secret_key: str = ""
    default_timezone: str = "Asia/Shanghai"
    default_locale: str = "zh"
    # MCP clients that cannot set headers pass the key as ``?api_key=``.
    # Set KB_MCP_ALLOW_KEY_IN_QUERY=0 to reject query-string keys (strict mode).
    allow_mcp_key_in_query: bool = True
    # Absolute cosine floor for the vector path. A hit below it is not
    # evidence the base covers the question, so an unanswerable query returns
    # no context instead of the least-unrelated passages. Tune per embedding
    # model (see docs/evaluation/BASELINE.md); 0 disables the floor.
    retrieval_min_similarity: float = 0.58
    # Per-hit floor applied only after a base clears ``retrieval_min_similarity``.
    # A multi-topic question dilutes the second topic (cosine ~0.50), so once a
    # base is known to be relevant its moderately-scored hits stay in the pool.
    retrieval_min_hit_similarity: float = 0.45


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float_env(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def load_config() -> AppConfig:
    from kb.model_config import load_env_file

    load_env_file()
    data_dir = Path(_env("KB_DATA_DIR", "./data")).expanduser().resolve()
    url = os.environ.get("KB_DATABASE_URL") or None
    if url:
        database = DatabaseConfig(driver="postgresql", url=url)
    else:
        database = DatabaseConfig(driver="sqlite", sqlite_path=_env("KB_DB_PATH", "kb.db"))
    oidc = OidcConfig(
        issuer_url=_env("KB_OIDC_ISSUER_URL"),
        client_id=_env("KB_OIDC_CLIENT_ID"),
        client_secret=_env("KB_OIDC_CLIENT_SECRET"),
        jwks_url=_env("KB_OIDC_JWKS_URL"),
        userinfo_fallback=_env("KB_OIDC_USERINFO_FALLBACK") in {"1", "true", "yes"},
    )
    return AppConfig(
        host=_env("KB_HOST", "127.0.0.1"),
        port=int(_env("KB_PORT", "8100")),
        data_dir=data_dir,
        database=database,
        oidc=oidc,
        secret_key=_env("KB_SECRET_KEY"),
        default_timezone=_env("KB_DEFAULT_TIMEZONE", "Asia/Shanghai"),
        default_locale=_env("KB_DEFAULT_LOCALE", "zh"),
        allow_mcp_key_in_query=_env("KB_MCP_ALLOW_KEY_IN_QUERY", "1") not in {"0", "false", "no"},
        retrieval_min_similarity=_float_env("KB_RETRIEVAL_MIN_SIMILARITY", 0.58),
        retrieval_min_hit_similarity=_float_env("KB_RETRIEVAL_MIN_HIT_SIMILARITY", 0.45),
    )
