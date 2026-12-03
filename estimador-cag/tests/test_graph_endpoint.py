from types import SimpleNamespace

from fastapi.testclient import TestClient

from main import app
from routers import security


def test_graph_endpoint_protects_request_and_uses_estimation_id_as_thread(
    monkeypatch,
):
    settings = SimpleNamespace(ESTIMATE_API_KEY="test-estimate-key")
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    captured = {}

    class FakeGraph:
        async def ainvoke(self, state, config):
            captured["state"] = state
            captured["config"] = config
            return {
                "status": "validated",
                "estimate": {"total_hours": 120},
                "requirements": ["Build an API."],
                "components": [{"name": "API", "category": "backend"}],
                "budget_matches": [],
                "errors": [],
                "trace": [
                    {"node": "extract_requirements", "summary": "Extracted 1 requirements."}
                ],
            }

    monkeypatch.setattr(app.state, "estimation_graph", FakeGraph(), raising=False)
    client = TestClient(app)
    body = {"transcript": "x" * 100, "estimation_id": "estimate-123"}

    assert client.post("/v1/estimate/graph", json=body).status_code == 401
    response = client.post(
        "/v1/estimate/graph",
        json=body,
        headers={"X-API-Key": "test-estimate-key"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "validated"
    assert response.json()["checkpoint_backend"] == "memory"
    assert response.json()["estimate"]["total_hours"] == 120
    assert captured["config"] == {"configurable": {"thread_id": "estimate-123"}}
    assert captured["state"]["estimation_id"] == "estimate-123"
