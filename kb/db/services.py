"""Service bundle: one place wiring config + repos for routers and KB modules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kb.config import AppConfig
from kb.db.migrate import open_database, run_migrations
from kb.db.pool import DatabasePool
from kb.db.repos.knowledge import KnowledgeRepo
from kb.db.repos.platform import ApiKeyRepo, ProviderRepo, UserRepo
from kb.db.repos.settings import SettingsRepo


@dataclass
class Services:
    config: AppConfig
    db: DatabasePool
    knowledge_repo: KnowledgeRepo
    settings_repo: SettingsRepo
    provider_repo: ProviderRepo
    users_repo: UserRepo
    apikey_repo: ApiKeyRepo


def build_services(config: AppConfig) -> Services:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    db = open_database(config)
    run_migrations(db)
    services = Services(
        config=config,
        db=db,
        knowledge_repo=KnowledgeRepo(db),
        settings_repo=SettingsRepo(db),
        provider_repo=ProviderRepo(db),
        users_repo=UserRepo(db),
        apikey_repo=ApiKeyRepo(db),
    )
    from kb.model_config import apply_env_model_config

    apply_env_model_config(services)
    return services


_services: Services | None = None


def get_services() -> Services:
    """Process-wide singleton (created once at startup)."""
    global _services
    if _services is None:
        from kb.config import load_config

        _services = build_services(load_config())
    return _services


def set_services(services: Services) -> None:
    global _services
    _services = services


def service_provider(source: Any) -> Services:
    """Return the Services bundle from an app-state or direct reference."""
    services = getattr(source, "services", None)
    if services is not None:
        return services
    return get_services()
