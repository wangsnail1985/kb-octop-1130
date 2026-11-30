"""Optional OCR for knowledge-base images and scanned PDFs (remote vision models).

Local rapidocr/ONNX was removed in the standalone service: OCR always goes
through the configured provider's vision model. ``pymupdf`` stays a runtime
need for rasterizing scanned PDF pages before they are sent to the model.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from kb.providers.messages import HumanMessage

from kb.providers.flags import is_chat_eligible_model, is_vision_model
from kb.providers.client import build_chat_model
from kb.utils.llm_text import llm_text_content
from kb.utils.runtime_packages import PackageInstallSpec, install_packages

logger = logging.getLogger(__name__)

OCR_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})

# One OCR unit: ``(page_number, text)``. ``None`` marks a non-paginated image.
OcrPageText = tuple[int | None, str]


class OcrPagesExtractor(Protocol):
    """OCR a file into per-page ``(page_number, text)`` units, in page order."""

    def __call__(self, path: Path) -> list[OcrPageText]: ...


_ENABLED_KEY = "knowledge_ocr_enabled"
_BACKEND_KEY = "knowledge_ocr_backend"
_MODEL_KEY = "knowledge_ocr_model"
_PROVIDER_ID_KEY = "knowledge_ocr_provider_id"
_PDF_SPEC = PackageInstallSpec(packages=("pymupdf>=1.24",), extra_fallback="knowledge-ocr")
_OCR_PROMPT = (
    "Transcribe all visible text in this image exactly. Preserve reading order, headings, "
    "lists, and table rows. Return only the transcription, without commentary."
)

# A remote vision model that never received the image answers with a refusal such as
# "No image was attached. Please upload an image.". That is not source text: indexing it
# poisons the knowledge base and still marks the document ready. Refusals are short and
# addressed to the caller, so require both a short answer and a refusal phrasing; a real
# page that merely mentions uploading an image stays well above the length bound.
_OCR_REFUSAL_MAX_CHARS = 400
_OCR_REFUSAL_RE = re.compile(
    r"no image (?:was |is |has been )?(?:attached|provided|found|received|included)"
    r"|(?:don'?t|do not|can'?t|cannot|unable to|didn'?t) "
    r"(?:see|find|detect|receive|locate)[^.\n]{0,30}(?:image|picture|photo|scan|attachment)"
    r"|please (?:attach|upload|provide|send|share)[^.\n]{0,40}"
    r"(?:image|picture|photo|scan|attachment|file)"
    r"|未(?:收到|看到|检测到|获取到)[^。\n]{0,10}(?:图片|图像|照片|附件)"
    r"|请(?:上传|提供|重新上传|发送)[^。\n]{0,10}(?:图片|图像|照片|附件|文件)",
    re.IGNORECASE,
)


def _is_no_image_refusal(text: str) -> bool:
    """Return ``True`` when OCR output is the model asking for an image, not a transcription."""
    stripped = text.strip()
    if not stripped or len(stripped) > _OCR_REFUSAL_MAX_CHARS:
        return False
    return _OCR_REFUSAL_RE.search(stripped) is not None


class OcrExtractor(Protocol):
    def __call__(self, path: Path) -> str: ...


@dataclass(frozen=True)
class OcrConfig:
    enabled: bool
    backend: str
    model: str
    provider_id: str


def _as_bool(value: str | None) -> bool:
    if value is None:
        return False
    try:
        decoded: Any = json.loads(value)
    except json.JSONDecodeError:
        decoded = value
    if isinstance(decoded, bool):
        return decoded
    return str(decoded).strip().lower() == "true"


def load_ocr_config(settings_get: Any) -> OcrConfig:
    return OcrConfig(
        enabled=_as_bool(settings_get(_ENABLED_KEY)),
        backend="remote",
        model=(settings_get(_MODEL_KEY) or "").strip(),
        provider_id=(settings_get(_PROVIDER_ID_KEY) or "").strip(),
    )


def pdf_ocr_deps_available() -> bool:
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        return False
    return True


def ensure_ocr_deps(*, backend: str) -> str:
    _ = backend
    if pdf_ocr_deps_available():
        return "ready"
    outcome = install_packages(
        _PDF_SPEC,
        is_satisfied=pdf_ocr_deps_available,
        import_modules=("pymupdf",),
    )
    if not pdf_ocr_deps_available():
        raise RuntimeError("PDF OCR components were installed but could not be loaded")
    return outcome


async def ensure_ocr_deps_async(*, backend: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: ensure_ocr_deps(backend=backend))


def _provider_for_config(provider_repo: Any, config: OcrConfig) -> Any | None:
    if provider_repo is None or not config.provider_id:
        return None
    try:
        return provider_repo.get(config.provider_id)
    except (TypeError, ValueError):
        return None


def _remote_ready(provider: Any | None, model_id: str) -> bool:
    if not (provider and provider.api_key and provider.base_url and model_id):
        return False
    return any(
        str(model.get("id") or "").strip() == model_id
        and is_chat_eligible_model(
            model,
            provider_name=provider.name,
            provider_api_key=provider.api_key,
        )
        and is_vision_model(model)
        for model in provider.models()
    )


def get_ocr_capability(settings_get: Any, provider_repo: Any = None) -> dict[str, Any]:
    config = load_ocr_config(settings_get)
    provider = _provider_for_config(provider_repo, config)
    prerequisites_ok = _remote_ready(provider, config.model)
    return {
        "enabled": config.enabled,
        "backend": config.backend,
        "model": config.model,
        "provider_id": config.provider_id,
        "prerequisites_ok": prerequisites_ok,
        "usable": config.enabled and prerequisites_ok,
        "checks": {
            "deps_available": pdf_ocr_deps_available(),
            "provider_ready": _remote_ready(provider, config.model),
        },
    }


def warn_if_local_ocr_deps_missing(settings_get: Any, provider_repo: Any = None) -> None:
    """No local OCR runtime in this service; kept for caller compatibility."""
    return None


def set_ocr_settings(
    settings_set: Any,
    *,
    enabled: bool,
    backend: str | None,
    model: str | None,
    provider_id: str | None,
    provider_repo: Any = None,
) -> None:
    config = validate_ocr_settings(
        enabled=enabled,
        backend=backend,
        model=model,
        provider_id=provider_id,
        provider_repo=provider_repo,
    )
    settings_set(_ENABLED_KEY, "true" if enabled else "false")
    settings_set(_BACKEND_KEY, "remote")
    settings_set(_MODEL_KEY, config.model)
    settings_set(_PROVIDER_ID_KEY, config.provider_id)


def validate_ocr_settings(
    *,
    enabled: bool,
    backend: str | None,
    model: str | None,
    provider_id: str | None,
    provider_repo: Any = None,
) -> OcrConfig:
    _ = backend
    selected_model = (model or "").strip()
    selected_provider_id = (provider_id or "").strip()
    if enabled:
        config = OcrConfig(True, "remote", selected_model, selected_provider_id)
        if not _remote_ready(_provider_for_config(provider_repo, config), selected_model):
            raise ValueError("knowledge remote OCR provider is not ready")
        return config
    return OcrConfig(False, "remote", selected_model, selected_provider_id)


def require_ocr_extractor(services: Any) -> OcrExtractor:
    config = load_ocr_config(services.settings_repo.get)
    if not config.enabled:
        raise RuntimeError("knowledge OCR is not enabled")
    provider = _provider_for_config(services.provider_repo, config)
    if not _remote_ready(provider, config.model):
        raise RuntimeError("knowledge remote OCR provider is not ready")
    return _RemoteOcr(provider, config.model)


def optional_ocr_extractor(services: Any) -> OcrExtractor | None:
    if not load_ocr_config(services.settings_repo.get).enabled:
        return None

    def extract(path: Path) -> str:
        return require_ocr_extractor(services)(path)

    return extract


def optional_ocr_page_extractor(services: Any) -> OcrPagesExtractor | None:
    """Per-page OCR for indexing: scanned PDFs keep their page numbers.

    ``None`` when OCR is disabled; the caller indexes without OCR instead.
    """
    if not load_ocr_config(services.settings_repo.get).enabled:
        return None

    def extract(path: Path) -> list[OcrPageText]:
        config = load_ocr_config(services.settings_repo.get)
        provider = _provider_for_config(services.provider_repo, config)
        if not _remote_ready(provider, config.model):
            raise RuntimeError("knowledge remote OCR provider is not ready")
        return _RemoteOcr(provider, config.model).extract_pages(path)

    return extract


def _image_inputs(path: Path) -> Iterator[tuple[int | None, bytes, str]]:
    """Yield ``(page_number, image_bytes, media_type)`` in reading order.

    PDFs rasterize one entry per page (1-based numbers); other supported files
    are single images whose number is ``None``.
    """
    if path.suffix.lower() != ".pdf":
        media_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(path.suffix.lower(), "image/png")
        yield None, path.read_bytes(), media_type
        return

    import pymupdf

    pymupdf_api: Any = pymupdf
    document = pymupdf_api.open(path)
    try:
        for page_no, page in enumerate(document, start=1):
            yield (
                page_no,
                page.get_pixmap(matrix=pymupdf_api.Matrix(2, 2), alpha=False).tobytes("png"),
                "image/png",
            )
    finally:
        document.close()


class _RemoteOcr:
    """Vision-model OCR over provider chat models (Qwen VL / qwen-vl-ocr, GPT-4o, ...)."""

    def __init__(self, provider: Any, model_id: str) -> None:
        self._model = build_chat_model(provider, model_id=model_id)
        # OCR-specialized models (DashScope qwen-vl-ocr, ...) accept image-only
        # messages: a custom transcription prompt is unsupported and can error.
        self._image_only = "ocr" in model_id.lower()

    def _page_text(self, path_name: str, data: bytes, media_type: str) -> str:
        encoded = base64.b64encode(data).decode("ascii")
        content: list[dict[str, Any]] = []
        if not self._image_only:
            content.append({"type": "text", "text": _OCR_PROMPT})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{media_type};base64,{encoded}"},
            }
        )
        message_content = cast("list[str | dict[Any, Any]]", content)
        text = llm_text_content(self._model.invoke([HumanMessage(content=message_content)]))
        if not text:
            return ""
        if _is_no_image_refusal(text):
            # Indexing a refusal would mark the document ready with junk chunks; an empty
            # result instead fails the document with "no extractable text".
            logger.warning(
                "remote OCR returned a no-image refusal for %s; treating the page as empty",
                path_name,
            )
            return ""
        return text

    def extract_pages(self, path: Path) -> list[OcrPageText]:
        pages: list[OcrPageText] = []
        for page_no, data, media_type in _image_inputs(path):
            text = self._page_text(path.name, data, media_type)
            if text.strip():
                pages.append((page_no, text))
        return pages

    def __call__(self, path: Path) -> str:
        return "\n\n".join(text for _page_no, text in self.extract_pages(path))
