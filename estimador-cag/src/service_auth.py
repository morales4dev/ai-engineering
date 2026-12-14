from collections.abc import Mapping

from config import get_settings

SERVICE_TOKEN_HEADER = "X-Service-Token"


def service_headers(headers: Mapping[str, str] | None = None) -> dict[str, str]:
    """Add the internal service token while preserving endpoint-specific headers."""
    result = dict(headers or {})
    token = get_settings().AI_SERVICE_TOKEN
    if token:
        result[SERVICE_TOKEN_HEADER] = token
    return result
