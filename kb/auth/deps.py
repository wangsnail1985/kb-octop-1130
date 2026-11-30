"""FastAPI dependencies: current identity, services, locale."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from kb.auth.identity import Identity
from kb.auth.session import verify_session
from kb.config import AppConfig, load_config
from kb.db.services import Services, get_services
from kb.errors import ErrorCode, OctopError
from kb.i18n import error_message


def get_app_config() -> AppConfig:
    return load_config()


def current_services() -> Services:
    return get_services()


ServicesDep = Annotated[Services, Depends(current_services)]


def current_identity(
    request: Request,
    services: ServicesDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Identity:
    """Resolve the caller from ``Authorization: Bearer <session jwt>``."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise OctopError(ErrorCode.AUTH_FAILED, "missing bearer session token")
    token = authorization[7:].strip()
    identity = verify_session(services, token)
    request.state.identity = identity
    return identity


IdentityDep = Annotated[Identity, Depends(current_identity)]


def request_locale(accept_language: Annotated[str | None, Header()] = None) -> str:
    """Accept-Language resolution: zh prefixes → zh, else en."""
    header = (accept_language or "").lower()
    if header.startswith("zh"):
        return "zh"
    return "en"


LocaleDep = Annotated[str, Depends(request_locale)]


def require_admin(identity: IdentityDep) -> Identity:
    """System-admin gate for instance-level settings endpoints."""
    if not identity.is_admin:
        raise OctopError(ErrorCode.FORBIDDEN, "system administrator role required")
    return identity


AdminDep = Annotated[Identity, Depends(require_admin)]


def http_error_handler(app: object) -> None:
    """Register the OctopError → JSON envelope handler on the app."""
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    async def _handle(request: Request, exc: OctopError) -> JSONResponse:
        locale = getattr(request.state, "locale", None) or request_locale(
            request.headers.get("accept-language")
        )
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "code": exc.code.value,
                    "message": error_message(exc.code.value, locale) or exc.message,
                }
            },
        )

    assert isinstance(app, FastAPI)
    app.add_exception_handler(OctopError, _handle)  # noqa: B010
