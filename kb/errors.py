"""Shared exception types (subset of Octop's ``infra.errors`` used by KB code)."""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    AUTH_FAILED = "AUTH_FAILED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    ATTACHMENT_TOO_LARGE = "ATTACHMENT_TOO_LARGE"
    CONNECTOR_INVALID_CREDENTIALS = "CONNECTOR_INVALID_CREDENTIALS"
    CONNECTOR_NOT_FOUND = "CONNECTOR_NOT_FOUND"
    KNOWLEDGE_BASE_LIMIT = "KNOWLEDGE_BASE_LIMIT"
    KNOWLEDGE_DOC_LIMIT = "KNOWLEDGE_DOC_LIMIT"
    KNOWLEDGE_DOC_TOO_LARGE = "KNOWLEDGE_DOC_TOO_LARGE"
    KNOWLEDGE_FEATURE_DISABLED = "KNOWLEDGE_FEATURE_DISABLED"
    KNOWLEDGE_FORBIDDEN = "KNOWLEDGE_FORBIDDEN"
    KNOWLEDGE_GRAPH_NOT_READY = "KNOWLEDGE_GRAPH_NOT_READY"
    KNOWLEDGE_MOVE_BUSY = "KNOWLEDGE_MOVE_BUSY"
    KNOWLEDGE_MOVE_INVALID = "KNOWLEDGE_MOVE_INVALID"
    KNOWLEDGE_MOVE_NAME_TAKEN = "KNOWLEDGE_MOVE_NAME_TAKEN"
    KNOWLEDGE_NAME_INVALID = "KNOWLEDGE_NAME_INVALID"
    KNOWLEDGE_NAME_TAKEN = "KNOWLEDGE_NAME_TAKEN"
    KNOWLEDGE_NOT_FOUND = "KNOWLEDGE_NOT_FOUND"
    KNOWLEDGE_PREREQUISITES_FAILED = "KNOWLEDGE_PREREQUISITES_FAILED"
    KNOWLEDGE_PREREQUISITES_RESTART_REQUIRED = "KNOWLEDGE_PREREQUISITES_RESTART_REQUIRED"
    KNOWLEDGE_RERANK_NOT_READY = "KNOWLEDGE_RERANK_NOT_READY"
    KNOWLEDGE_UNSUPPORTED_TYPE = "KNOWLEDGE_UNSUPPORTED_TYPE"


# HTTP status per error code family (mirrors Octop's api/errors mapping).
_STATUS: dict[str, int] = {
    "AUTH_FAILED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "INTERNAL_ERROR": 500,
    "ATTACHMENT_TOO_LARGE": 413,
    "CONNECTOR_INVALID_CREDENTIALS": 400,
    "CONNECTOR_NOT_FOUND": 404,
}


class OctopError(Exception):
    """Domain error carrying a stable code, localized message and HTTP status."""

    def __init__(self, code: ErrorCode, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status if status is not None else _STATUS.get(code.value, 400)

    def to_envelope(self, locale: str = "en") -> dict[str, object]:
        return {"error": {"code": self.code.value, "message": self.message}}

    @classmethod
    def localized(
        cls,
        code: ErrorCode,
        locale: str = "en",
        *,
        details: dict[str, object] | None = None,
        **fmt: object,
    ) -> OctopError:
        """Build the error with its localized message (and optional details)."""
        from kb.i18n import error_message

        message = error_message(code.value, locale)
        if fmt:
            try:
                message = message.format(**fmt)
            except (KeyError, IndexError):
                pass
        if details:
            extra = "; ".join(f"{k}={v}" for k, v in details.items())
            message = f"{message} ({extra})" if extra else message
        return cls(code, message)
