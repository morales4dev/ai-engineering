from types import SimpleNamespace

from fastapi.testclient import TestClient

import main
import service_auth
from main import app


def test_service_token_protects_api_but_not_health_or_docs(monkeypatch):
    monkeypatch.setattr(
        main,
        "get_settings",
        lambda: SimpleNamespace(
            AI_SERVICE_TOKEN="service-secret",
            APP_ENV="test",
            llm_configured=False,
        ),
    )
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/not-a-route").status_code == 401
    assert client.get(
        "/not-a-route", headers={"X-Service-Token": "wrong"}
    ).status_code == 401
    assert client.get(
        "/not-a-route", headers={"X-Service-Token": "service-secret"}
    ).status_code == 404


def test_service_headers_preserve_endpoint_api_key(monkeypatch):
    monkeypatch.setattr(
        service_auth,
        "get_settings",
        lambda: SimpleNamespace(AI_SERVICE_TOKEN="service-secret"),
    )

    assert service_auth.service_headers({"X-API-Key": "estimate-key"}) == {
        "X-API-Key": "estimate-key",
        "X-Service-Token": "service-secret",
    }
