"""FastAPI / service factories for shared singletons."""

from functools import lru_cache

import anthropic
import redis
import structlog
from fastapi import Request
from openai import OpenAI

from cache.semantic import EstimationSemanticCache
from config import get_settings
from generation.rag.chunking.base import Chunker
from generation.rag.chunking.strategies import (
    ContextualRetrievalChunker,
    FixedSizeChunker,
    HierarchicalChunker,
    PropositionalChunker,
    RecursiveChunker,
    SemanticChunker,
    SentenceWindowChunker,
)
from generation.rag.chunking.structural import JSONStructuralChunker
from generation.rag.embedding.embedder import OpenAIEmbedder
from generation.rag.ingest_service import RagIngestService
from generation.rag.retriever import SemanticRetriever
from generation.rag.store.repository import ChunkStore
from ingestion.catalog import DataCatalog, load_catalog
from ingestion.loaders.filesystem import FileSystemLoader
from ingestion.parsers.registry import ParserRegistry, default_registry
from persistence.database import get_async_session_factory
from services.cache import EstimationCache
from services.llm_wrapper import LLMWrapper
from services.runtime_config import RuntimeModelConfig, RuntimeRetrievalConfig
from sessions import SessionStore

log = structlog.get_logger()


@lru_cache
def get_reranker():
    """Cross-encoder singleton; model weights load only when reranking starts."""
    from generation.rag.retrieval.reranker import CrossEncoderReranker

    return CrossEncoderReranker.from_settings()


@lru_cache
def get_cache() -> EstimationCache:
    settings = get_settings()
    return EstimationCache.from_url(settings.REDIS_URL, ttl=settings.CACHE_TTL)


@lru_cache
def get_runtime_config() -> RuntimeModelConfig:
    """Redis-backed override store for the LLM model knobs (Ajustes).

    The singleton is just the Redis handle — freshness comes from reading
    Redis inside on every call, not from rebuilding this object.
    """
    settings = get_settings()
    return RuntimeModelConfig.from_url(settings.REDIS_URL, settings)


@lru_cache
def get_runtime_retrieval_config() -> RuntimeRetrievalConfig:
    """Redis-backed overrides for Session 10 retrieval behavior."""
    settings = get_settings()
    return RuntimeRetrievalConfig.from_url(settings.REDIS_URL, settings)


@lru_cache
def get_llm_wrapper() -> LLMWrapper:
    settings = get_settings()
    return LLMWrapper(
        openai_api_key=settings.OPENAI_API_KEY,
        anthropic_api_key=settings.ANTHROPIC_API_KEY,
        primary_model=settings.PRIMARY_MODEL,
        timeout=settings.LLM_TIMEOUT,
        runtime_config=get_runtime_config(),
    )


@lru_cache
def get_openai_client() -> OpenAI | None:
    """OpenAI client for moderation (step 2) and later embeddings. None without a key."""
    settings = get_settings()
    if not settings.OPENAI_API_KEY:
        return None
    return OpenAI(api_key=settings.OPENAI_API_KEY)


@lru_cache
def get_chunker() -> JSONStructuralChunker:
    """Stateless structural chunker for the embedding pipeline."""
    return JSONStructuralChunker()


@lru_cache
def get_embedder() -> OpenAIEmbedder | None:
    """OpenAI embedder for the embedding pipeline. ``None`` when no API key is
    configured (mirrors ``get_semantic_cache``); the router maps that to a 500."""
    settings = get_settings()
    client = get_openai_client()
    if client is None:
        log.warning("embedder_disabled", reason="no_openai_key")
        return None
    return OpenAIEmbedder(client=client, model=settings.EMBEDDING_MODEL)


@lru_cache
def get_chunk_store() -> ChunkStore:
    """Stateless async data-access layer over documents/chunks."""
    return ChunkStore()


@lru_cache
def get_rag_ingest_service() -> RagIngestService | None:
    """Chunk → embed → persist. ``None`` without an embedder or async DB."""
    embedder = get_embedder()
    session_factory = get_async_session_factory()
    if embedder is None or session_factory is None:
        return None
    return RagIngestService(
        chunker=get_chunker(),
        embedder=embedder,
        session_factory=session_factory,
        store=get_chunk_store(),
    )


@lru_cache
def get_semantic_retriever() -> SemanticRetriever | None:
    """Query-side counterpart of the ingest service. Same ``None`` contract."""
    embedder = get_embedder()
    session_factory = get_async_session_factory()
    if embedder is None or session_factory is None:
        return None
    return SemanticRetriever(
        embedder=embedder,
        session_factory=session_factory,
        store=get_chunk_store(),
    )


@lru_cache
def get_idempotency_store():
    """Idempotency cache for ``POST /v1/estimate/from-transcript`` (singleton).

    Redis-backed when ``REDIS_URL`` is reachable, in-process dict otherwise."""
    from generation.rag.idempotency import IdempotencyStore

    return IdempotencyStore.from_settings(get_settings())


@lru_cache
def get_token_encoder():
    """tiktoken ``cl100k_base`` encoder used for the context token budget."""
    import tiktoken

    return tiktoken.get_encoding("cl100k_base")


@lru_cache
def get_anthropic_client() -> anthropic.Anthropic | None:
    """Anthropic client for Contextual Retrieval. None without a key."""
    settings = get_settings()
    if not settings.ANTHROPIC_API_KEY:
        return None
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)


# Propositional / contextual are NOT @lru_cache: rebuilt per compare so a
# runtime model override takes effect on the next run.


@lru_cache
def get_fixed_size_chunker() -> FixedSizeChunker:
    return FixedSizeChunker()


@lru_cache
def get_recursive_chunker() -> RecursiveChunker:
    return RecursiveChunker()


@lru_cache
def get_sentence_window_chunker() -> SentenceWindowChunker:
    return SentenceWindowChunker()


@lru_cache
def get_hierarchical_chunker() -> HierarchicalChunker:
    return HierarchicalChunker()


@lru_cache
def get_semantic_chunker() -> SemanticChunker:
    settings = get_settings()
    return SemanticChunker(api_key=settings.OPENAI_API_KEY, model=settings.EMBEDDING_MODEL)


def get_propositional_chunker() -> PropositionalChunker:
    client = get_openai_client()
    if client is None:
        raise RuntimeError("PropositionalChunker requires OPENAI_API_KEY.")
    model = get_runtime_config().effective("PROPOSITIONAL_CHUNKER_MODEL")
    return PropositionalChunker(client=client, model=model)


def get_contextual_retrieval_chunker() -> ContextualRetrievalChunker:
    client = get_anthropic_client()
    if client is None:
        raise RuntimeError("ContextualRetrievalChunker requires ANTHROPIC_API_KEY.")
    model = get_runtime_config().effective("CONTEXTUAL_CHUNKER_MODEL")
    return ContextualRetrievalChunker(client=client, model=model)


CHUNKER_FACTORIES = {
    "structural": get_chunker,
    "fixed_size": get_fixed_size_chunker,
    "recursive": get_recursive_chunker,
    "sentence_window": get_sentence_window_chunker,
    "semantic": get_semantic_chunker,
    "propositional": get_propositional_chunker,
    "contextual_retrieval": get_contextual_retrieval_chunker,
    "hierarchical": get_hierarchical_chunker,
}
ALL_STRATEGIES = list(CHUNKER_FACTORIES)


def build_chunkers(names: list[str]) -> list[Chunker]:
    """Instantiate the requested chunkers by name.

    Raises ``KeyError`` for an unknown strategy and ``RuntimeError`` for a
    strategy whose API key is missing (both mapped to HTTP errors by the router).
    """
    chunkers: list[Chunker] = []
    for name in names:
        factory = CHUNKER_FACTORIES.get(name)
        if factory is None:
            raise KeyError(name)
        chunkers.append(factory())
    return chunkers


@lru_cache
def get_semantic_cache() -> EstimationSemanticCache | None:
    """Build the semantic cache, or None if embeddings / RediSearch are unavailable."""
    settings = get_settings()
    if get_openai_client() is None:
        log.warning("semantic_cache_disabled", reason="no_openai_key")
        return None

    try:
        from redisvl.utils.vectorize import OpenAITextVectorizer

        vectorizer = OpenAITextVectorizer(
            model=settings.EMBEDDING_MODEL,
            api_config={"api_key": settings.OPENAI_API_KEY},
        )
        redis_client = redis.from_url(settings.REDIS_URL, decode_responses=False)
        return EstimationSemanticCache(
            redis_client=redis_client,
            vectorizer=vectorizer,
            threshold=settings.SEMANTIC_CACHE_THRESHOLD,
            ttl=settings.SEMANTIC_CACHE_TTL,
            log_only=settings.SEMANTIC_CACHE_LOG_ONLY,
        )
    except Exception as exc:  # noqa: BLE001 — exact-match must keep working
        log.warning(
            "semantic_cache_disabled",
            reason="setup_failed",
            error_type=type(exc).__name__,
            error=str(exc)[:200],
        )
        return None


@lru_cache
def get_catalog() -> DataCatalog:
    """Load and cache the data-source catalog (Session 6).

    The catalog is read once at startup. Re-reading would invalidate the
    decisions baked into the running pipeline; rolling a new catalog version
    requires a process restart by design.
    """
    settings = get_settings()
    return load_catalog(settings.CATALOG_PATH)


@lru_cache
def get_filesystem_loader() -> FileSystemLoader:
    settings = get_settings()
    return FileSystemLoader(data_root=settings.INGESTION_DATA_ROOT)


@lru_cache
def get_parser_registry() -> ParserRegistry:
    """Registry of parsers available in this branch. XLSX/DOCX/PDF parsers
    live in ``guides/session-06-reference/`` and are not registered here."""
    return default_registry()


def build_pseudonymizer(session):
    """Build a :class:`ConsistentPseudonymizer` backed by Postgres.

    Not a singleton — the mapping store wraps a Session, so callers (scripts,
    BackgroundTasks, tests) must pass their own. The analyzer (singleton via
    ``build_analyzer``) and the salt come from settings.
    """
    from ingestion.pii import (
        ConsistentPseudonymizer,
        PostgresMappingStore,
        build_analyzer,
    )

    settings = get_settings()
    return ConsistentPseudonymizer(
        analyzer=build_analyzer(),
        mapping_store=PostgresMappingStore(session),
        salt=settings.PSEUDONYM_HASH_SALT,
        faker_locale=settings.PSEUDONYM_FAKER_LOCALE,
        language="es",
    )


@lru_cache
def get_session_store() -> SessionStore:
    """In-process conversational sessions. Singleton per worker.

    Restart clears the dict. workers > 1 each get their own copy.
    """
    settings = get_settings()
    return SessionStore(max_turns=settings.MAX_CONVERSATION_TURNS)


def get_graph_activity(request: Request):
    """Return the process-local graph activity store initialized by the app lifespan."""
    return request.app.state.graph_activity
