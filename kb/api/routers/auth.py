"""Auth endpoints: dev login + external OIDC flow (design doc §4.1)."""

from __future__ import annotations

import secrets
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from kb.auth.deps import ServicesDep
from kb.auth.identity import identity_from_claims
from kb.auth.oidc import authorization_url, exchange_code, verify_access_token
from kb.auth.session import issue_session, verify_session
from kb.config import load_config
from kb.errors import ErrorCode, OctopError

router = APIRouter(prefix="/auth")

# In-flight authorization-code state → redirect_uri (single-process; v1 accepts this).
_pending_states: dict[str, str] = {}


class DevLoginBody(BaseModel):
    """Dev-mode login mirroring the external token contract (§4.1 claims)."""

    sub: str = Field(min_length=1, description="External user id.")
    name: str = Field(default="", description="Display name.")
    role: str = Field(
        default="dept_user",
        pattern="^(system_admin|company_admin|dept_admin|dept_user)$",
    )
    company_id: str = ""
    company_name: str = ""
    departments: list[dict[str, str]] = Field(default_factory=list)


class TokenBody(BaseModel):
    token: str = Field(min_length=1, description="Access token issued by the external system.")


class SessionResponse(BaseModel):
    token: str
    user: dict[str, object]


def _frontend_origin() -> str:
    return (load_config().oidc.issuer_url and "") or ""


@router.get("/login-url", summary="External login redirect URL (OIDC mode)")
async def login_url(request: Request, services: ServicesDep) -> dict[str, str]:
    config = load_config()
    if not config.oidc.enabled:
        raise OctopError(
            ErrorCode.CONNECTOR_NOT_FOUND,
            "external OIDC is not configured; use the dev login endpoint",
        )
    origin = str(request.base_url).rstrip("/")
    redirect_uri = f"{origin}/api/auth/oidc/callback"
    state = secrets.token_urlsafe(16)
    _pending_states[state] = redirect_uri
    url = authorization_url(config.oidc, redirect_uri, state)
    return {"url": url, "state": state}


@router.get("/oidc/callback", summary="OIDC authorization-code callback")
async def oidc_callback(code: str, state: str, services: ServicesDep) -> RedirectResponse:
    redirect_uri = _pending_states.pop(state, None)
    if redirect_uri is None:
        raise OctopError(ErrorCode.AUTH_FAILED, "unknown oauth state")
    config = load_config()
    identity = exchange_code(config.oidc, code=code, redirect_uri=redirect_uri)
    token = issue_session(services, identity)
    # Hand the session to the SPA via the hash fragment (never sent to servers).
    return RedirectResponse(f"/login?token={quote(token)}")


@router.post("/oidc/token", summary="Exchange an external access token for a KB session")
async def oidc_token(body: TokenBody, services: ServicesDep) -> SessionResponse:
    """Token-level entry: verify an externally issued JWT and mint a session."""
    config = load_config()
    if not config.oidc.enabled:
        raise OctopError(
            ErrorCode.CONNECTOR_NOT_FOUND,
            "external OIDC is not configured; use the dev login endpoint",
        )
    identity = verify_access_token(config.oidc, body.token)
    token = issue_session(services, identity)
    return SessionResponse(token=token, user=identity.to_dict())


@router.post("/dev-login", summary="Dev-mode login with contract-shaped claims")
async def dev_login(body: DevLoginBody, services: ServicesDep) -> SessionResponse:
    """Built-in login used when no external user system is wired yet.

    Issues a real session for contract-shaped claims so the role matrix,
    UI and MCP paths can be exercised end-to-end without the external system.
    """
    config = load_config()
    if config.oidc.enabled:
        raise OctopError(
            ErrorCode.FORBIDDEN, "dev login is disabled while external OIDC is configured"
        )
    identity = identity_from_claims(
        {
            "sub": body.sub,
            "name": body.name or body.sub,
            "role": body.role,
            "company_id": body.company_id,
            "company_name": body.company_name,
            "departments": body.departments,
        }
    )
    token = issue_session(services, identity)
    return SessionResponse(token=token, user=identity.to_dict())


@router.get("/mode", summary="Login mode for the login page (public)")
async def mode() -> dict[str, bool]:
    """Unauthenticated probe: which login UI should the page render."""
    return {"oidc": load_config().oidc.enabled}


@router.get("/me", summary="Current session identity")
async def me(request: Request, services: ServicesDep) -> dict[str, object]:
    authorization = request.headers.get("authorization") or ""
    if not authorization.lower().startswith("bearer "):
        raise OctopError(ErrorCode.AUTH_FAILED, "missing bearer session token")
    identity = verify_session(services, authorization[7:].strip())
    return identity.to_dict()
