import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from langgraph.checkpoint.memory import MemorySaver
from psycopg import OperationalError

# from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from config import get_settings
from generation.graph.activity import GraphActivityLog
from generation.graph.build import build_graph
from generation.graph.checkpointer import open_checkpointer
from generation.graph.observability import configure_logfire
from generation.graph.supervisor.build import build_supervisor_graph
from routers.agentic import router as agentic_router
from routers.config import router as config_router
from routers.corpus_index import router as corpus_index_router
from routers.embeddings import router as embeddings_router
from routers.estimations import router as estimations_router
from routers.graph_estimate import router as graph_estimate_router
from routers.ingestion import router as ingestion_router
from routers.rag_estimate import router as rag_estimate_router
from routers.rag_runs import router as rag_runs_router
from routers.rate_limiting import limiter, rate_limit_exceeded_handler
from routers.retrieval import router as retrieval_router
from routers.retrieval_advanced import router as retrieval_advanced_router
from routers.search import router as search_router
from routers.sessions import router as sessions_router
from routers.supervisor_estimate import router as supervisor_estimate_router
from services.history import init_db


def configure_logging() -> None:
    """Set up structlog: JSON in production, human-readable in development."""
    settings = get_settings()

    if settings.APP_ENV == "production":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    configure_logging()
    log = structlog.get_logger()
    settings = get_settings()
    try:
        from dependencies import get_catalog

        catalog = get_catalog()
        log.info(
            "catalog_loaded",
            version=catalog.version,
            sources_total=len(catalog.sources),
            sources_included=len(catalog.included_sources()),
        )
    except Exception as exc:  # noqa: BLE001
        log.error("catalog_load_failed", error=str(exc)[:400])
    log.info("application_started", environment=settings.APP_ENV)
    init_db()
    async with AsyncExitStack() as stack:
        app.state.graph_activity = GraphActivityLog()
        if settings.DATABASE_URL:
            try:
                checkpointer = await stack.enter_async_context(open_checkpointer())
            except OperationalError as exc:
                log.error(
                    "graph_checkpointer_unavailable",
                    error_type=type(exc).__name__,
                    error=str(exc)[:300],
                    fallback="memory",
                )
                checkpointer = MemorySaver()
                app.state.graph_checkpoint_backend = "memory"
            else:
                log.info("graph_checkpointer_ready", backend="postgres")
                app.state.graph_checkpoint_backend = "postgres"
        else:
            checkpointer = MemorySaver()
            log.warning("graph_checkpointer_memory", reason="no_database_url")
            app.state.graph_checkpoint_backend = "memory"
        app.state.estimation_graph = build_graph(checkpointer)
        app.state.supervisor_graph = build_supervisor_graph(
            checkpointer,
            competitive=settings.SUPERVISOR_COMPETITION_ENABLED,
            sandboxed=settings.SUPERVISOR_PERSISTENCE_ENABLED,
        )
        configure_logfire(app)
        yield
        log.info("application_shutdown")


app = FastAPI(
    title="Estimation CAG Service",
    description="AI-powered software estimation service using Cache Augmented Generation architecture",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

SERVICE_TOKEN_HEADER = "X-Service-Token"
SERVICE_TOKEN_EXEMPT_PATHS = frozenset(
    {
        "/health",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
        "/openapi.json",
    }
)


@app.middleware("http")
async def service_token_middleware(request: Request, call_next):
    """Require the internal service token on every route except liveness and docs."""
    expected = get_settings().AI_SERVICE_TOKEN
    if (
        not expected
        or request.method == "OPTIONS"
        or request.url.path in SERVICE_TOKEN_EXEMPT_PATHS
    ):
        return await call_next(request)

    provided = request.headers.get(SERVICE_TOKEN_HEADER)
    if not provided or not secrets.compare_digest(provided, expected):
        structlog.get_logger().warning(
            "service_token_rejected",
            path=request.url.path,
            method=request.method,
            reason="missing" if not provided else "mismatch",
        )
        return JSONResponse(
            status_code=401,
            content={"detail": "Missing or invalid service token."},
            headers={"WWW-Authenticate": SERVICE_TOKEN_HEADER},
        )

    return await call_next(request)

# CORS is off on purpose. Streamlit calls from Python, not a browser.
# Wildcard origins plus credentials is invalid CORS — Starlette would echo
# any Origin. If a browser client appears, list its origins explicitly and
# keep credentials off until you actually need cookies.
# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["*"],
#     allow_credentials=True,
#     allow_methods=["*"],
#     allow_headers=["*"],
# )

# Session 9: per-API-key rate limiting (slowapi). The decorators on the routers
# read ``app.state.limiter``; a custom handler turns the limit breach into a
# JSON 429 with a ``Retry-After`` header.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Assign a correlation id per request, bind it for structlog, and echo it
    back on the ``X-Request-ID`` response header so failures are debuggable."""
    request_id = request.headers.get("X-Request-ID") or str(uuid4())
    request.state.request_id = request_id
    structlog.contextvars.bind_contextvars(request_id=request_id)
    try:
        response = await call_next(request)
    finally:
        structlog.contextvars.unbind_contextvars("request_id")
    response.headers["X-Request-ID"] = request_id
    return response


app.include_router(estimations_router)
app.include_router(sessions_router)
app.include_router(ingestion_router)
app.include_router(embeddings_router)
app.include_router(search_router)
app.include_router(config_router)
# Session 9 — RAG retrieval + grounded estimation (each independently secured).
app.include_router(retrieval_router)
app.include_router(retrieval_advanced_router)
app.include_router(rag_estimate_router)
app.include_router(rag_runs_router)
app.include_router(agentic_router)
app.include_router(graph_estimate_router)
app.include_router(supervisor_estimate_router)
app.include_router(corpus_index_router)


@app.get("/health")
async def health_check() -> dict:
    """Liveness probe. Survives a missing API key; reports it instead of dying."""
    settings = get_settings()
    return {
        "status": "healthy",
        "version": "0.1.0",
        "environment": settings.APP_ENV,
        "llm_configured": settings.llm_configured,
    }


# if __name__ == "__main__":
#     uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
