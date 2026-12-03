"""Configure Logfire spans for the API request and graph nodes."""

from __future__ import annotations

import logfire
import structlog
from fastapi import FastAPI

log = structlog.get_logger()
_configured = False


def configure_logfire(app: FastAPI) -> None:
    """Enable Logfire export when a token is configured and instrument HTTP calls."""
    global _configured
    if _configured:
        return
    logfire.configure(
        service_name="estimador-cag",
        send_to_logfire="if-token-present",
        console=False,
    )
    logfire.instrument_fastapi(app)
    logfire.instrument_httpx()
    _configured = True
    log.info("logfire_configured")
