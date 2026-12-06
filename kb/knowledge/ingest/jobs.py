"""In-process document indexing jobs."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Sequence

from kb.knowledge.storage.blobs import KnowledgeBlobs
from kb.knowledge.ingest.chunk import chunk_pages
from kb.knowledge.retrieval.embed import embed_knowledge_texts
from kb.knowledge.retrieval.gate import assert_knowledge_usable
from kb.knowledge.graph.graph import enqueue_document_graph, mark_document_reindexed
from kb.knowledge.ingest.ocr import optional_ocr_page_extractor
from kb.knowledge.retrieval.params import get_advanced_settings
from kb.knowledge.ingest.parse import parse_document_pages
from kb.knowledge.retrieval.backend import open_knowledge_index, open_page_index
from kb.knowledge.retrieval.tree import build_nodes

logger = logging.getLogger(__name__)

# Parsing/OCR also consumes memory; only one document should be in flight.
INDEX_CONCURRENCY = 1
_index_semaphore: asyncio.Semaphore | None = None


def reset_index_semaphore_for_tests() -> None:
    """Drop the cached semaphore so tests can change INDEX_CONCURRENCY."""
    global _index_semaphore
    _index_semaphore = None


def _get_index_semaphore() -> asyncio.Semaphore:
    global _index_semaphore
    if _index_semaphore is None:
        _index_semaphore = asyncio.Semaphore(INDEX_CONCURRENCY)
    return _index_semaphore


def process_document(services: Any, kb_id: str, doc_id: str) -> None:
    """Synchronously parse, embed, and atomically replace one document's chunks."""
    repo = services.knowledge_repo
    assert_knowledge_usable(services.settings_repo.get, getattr(services, "provider_repo", None))
    document = repo.get_document(doc_id)
    base = repo.get_base(kb_id)
    if document is None or base is None:
        raise LookupError("knowledge document or base not found")
    if document.kb_id != kb_id or document.is_dir:
        # Moved to another base after this job was queued; the move queued it there.
        return
    repo.update_document(doc_id, status="processing", error_message="")
    try:
        path = KnowledgeBlobs.from_services(services).ensure_local(kb_id, doc_id, document.filename)
        pages = parse_document_pages(
            path, ocr=optional_ocr_page_extractor(services), title=Path(document.filename).stem
        )
        knobs = get_advanced_settings(services.settings_repo.get)
        chunks = chunk_pages(pages, size=knobs["chunk_size"], overlap=knobs["chunk_overlap"])
        if not any(unit.text.strip() for unit in pages) or not chunks:
            raise ValueError("knowledge document has no extractable text")
        embeddings = embed_knowledge_texts(services, [chunk.text for chunk in chunks])
        open_knowledge_index(services, kb_id).replace_doc_chunks(
            doc_id,
            [chunk.text for chunk in chunks],
            embeddings,
            pages=[chunk.page for chunk in chunks],
            anchors=[chunk.anchor for chunk in chunks],
        )
        try:
            open_page_index(services, kb_id).replace_doc_nodes(doc_id, build_nodes(pages, doc_id))
        except Exception:
            # The tree is one retrieval path; indexing succeeds without it.
            logger.warning("knowledge page tree build skipped for %s", doc_id, exc_info=True)
        dimension = len(embeddings[0]) if embeddings else 0
        repo.update_document(doc_id, status="ready", error_message="", chunk_count=len(chunks))
        if dimension and base.embedding_dim != dimension:
            repo.update_base(kb_id, embedding_dim=dimension)
    except Exception as exc:
        repo.update_document(doc_id, status="failed", error_message=str(exc), chunk_count=0)
        raise


def index_documents_batch(services: Any, kb_id: str, doc_ids: Sequence[str]) -> int:
    """Index several documents, embedding their chunks in one remote round-trip.

    ``process_document`` embeds one document at a time, so a bulk import pays a
    remote request per document. Batching the chunk texts amortizes that
    latency, which is what makes seeding a large corpus practical.

    Returns the number of documents that indexed successfully.
    """
    repo = services.knowledge_repo
    assert_knowledge_usable(services.settings_repo.get, getattr(services, "provider_repo", None))
    base = repo.get_base(kb_id)
    if base is None:
        raise LookupError("knowledge base not found")

    prepared: list[tuple[str, list[Any], list[str]]] = []
    for doc_id in doc_ids:
        document = repo.get_document(doc_id)
        if document is None or document.kb_id != kb_id or document.is_dir:
            continue
        repo.update_document(doc_id, status="processing", error_message="")
        try:
            path = KnowledgeBlobs.from_services(services).ensure_local(
                kb_id, doc_id, document.filename
            )
            pages = parse_document_pages(
                path, ocr=optional_ocr_page_extractor(services), title=Path(document.filename).stem
            )
            knobs = get_advanced_settings(services.settings_repo.get)
            chunks = chunk_pages(pages, size=knobs["chunk_size"], overlap=knobs["chunk_overlap"])
            if not any(unit.text.strip() for unit in pages) or not chunks:
                raise ValueError("knowledge document has no extractable text")
            prepared.append((doc_id, chunks, [chunk.text for chunk in chunks]))
        except Exception as exc:
            repo.update_document(doc_id, status="failed", error_message=str(exc), chunk_count=0)

    if not prepared:
        return 0

    # One embedding request for every chunk of every document in the batch.
    flat = [text for _, _, texts in prepared for text in texts]
    try:
        vectors = embed_knowledge_texts(services, flat)
    except Exception:
        for doc_id, _, _ in prepared:
            repo.update_document(doc_id, status="failed", error_message="embedding failed")
        raise

    indexed = 0
    offset = 0
    for doc_id, chunks, texts in prepared:
        count = len(texts)
        try:
            open_knowledge_index(services, kb_id).replace_doc_chunks(
                doc_id,
                texts,
                vectors[offset : offset + count],
                pages=[chunk.page for chunk in chunks],
                anchors=[chunk.anchor for chunk in chunks],
            )
            try:
                pages = parse_document_pages(
                    KnowledgeBlobs.from_services(services).ensure_local(
                        kb_id, doc_id, repo.get_document(doc_id).filename
                    ),
                    ocr=None,
                    title=Path(repo.get_document(doc_id).filename).stem,
                )
                open_page_index(services, kb_id).replace_doc_nodes(doc_id, build_nodes(pages, doc_id))
            except Exception:
                # The tree is one retrieval path; indexing succeeds without it.
                logger.warning("knowledge page tree build skipped for %s", doc_id, exc_info=True)
            dimension = count and len(vectors[offset]) or 0
            repo.update_document(
                doc_id, status="ready", error_message="", chunk_count=count
            )
            if dimension and base.embedding_dim != dimension:
                repo.update_base(kb_id, embedding_dim=dimension)
            indexed += 1
        except Exception as exc:
            repo.update_document(doc_id, status="failed", error_message=str(exc), chunk_count=0)
        finally:
            offset += count
    return indexed


def enqueue_index_document(services: Any, kb_id: str, doc_id: str) -> asyncio.Task[None]:
    """Schedule CPU- and I/O-bound indexing outside the event loop."""
    loop = asyncio.get_running_loop()
    sem = _get_index_semaphore()

    async def _run() -> None:
        async with sem:
            await loop.run_in_executor(None, process_document, services, kb_id, doc_id)
        # The document is searchable now; its graph is refreshed outside the index slot.
        try:
            stale = await loop.run_in_executor(
                None, mark_document_reindexed, services, kb_id, doc_id
            )
        except Exception:
            logger.warning("knowledge graph refresh skipped for %s", doc_id, exc_info=True)
            return
        if stale:
            enqueue_document_graph(services, kb_id, doc_id)

    return asyncio.create_task(_run())


def reindex_all_documents(services: Any, embedding_model: str) -> None:
    """Reset every index to use ``embedding_model`` and schedule fresh work."""
    documents = services.knowledge_repo.reindex_all_documents(embedding_model)
    for document in documents:
        enqueue_index_document(services, document.kb_id, document.id)


def resume_pending_index_jobs(services: Any) -> None:
    """Resume pending work and jobs interrupted by a prior process shutdown."""
    documents = services.knowledge_repo.resume_pending_documents()
    for document in documents:
        enqueue_index_document(services, document.kb_id, document.id)
