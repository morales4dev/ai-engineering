from types import SimpleNamespace

from fastapi.testclient import TestClient

from generation.graph.activity import GraphActivityLog
from main import app
from routers import security


def test_graph_endpoint_protects_request_and_starts_the_run(monkeypatch):
    settings = SimpleNamespace(ESTIMATE_API_KEY="test-estimate-key")
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    captured = {}
    snapshot = SimpleNamespace(
        created_at="now",
        values={"complexity": "medium", "structure": {"modules": []}},
        next=("human_gate_structure",),
        interrupts=[
            SimpleNamespace(
                value={
                    "gate": "structure_review",
                    "estimation_id": "estimate-123",
                    "complexity": "medium",
                    "structure": {"modules": []},
                }
            )
        ],
    )

    class FakeGraph:
        async def ainvoke(self, state, config):
            captured["state"] = state
            captured["config"] = config

        async def aget_state(self, _config):
            return snapshot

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
    assert response.json()["state"] == "paused"
    assert response.json()["pending_gate"]["gate"] == "structure_review"
    assert captured["config"] == {"configurable": {"thread_id": "estimate-123"}}
    assert captured["state"]["estimation_id"] == "estimate-123"


def test_stream_endpoint_exposes_agent_activity_and_gate_state(monkeypatch):
    monkeypatch.setattr(
        security, "get_settings", lambda: SimpleNamespace(ESTIMATE_API_KEY="test-estimate-key")
    )
    app.state.graph_activity = GraphActivityLog()
    snapshot = SimpleNamespace(
        created_at="now",
        values={"complexity": "high"},
        next=("human_gate_structure",),
        interrupts=[
            SimpleNamespace(value={
                "gate": "structure_review",
                "estimation_id": "stream-123",
                "complexity": "high",
                "structure": {"modules": []},
            })
        ],
    )

    class FakeGraph:
        async def astream(self, _payload, _config, *, stream_mode):
            assert stream_mode == "updates"
            yield {"classifier_agent": {"complexity": "high"}}

        async def aget_state(self, _config):
            return snapshot

    monkeypatch.setattr(app.state, "estimation_graph", FakeGraph(), raising=False)
    client = TestClient(app)
    response = client.post(
        "/v1/estimate/graph/stream",
        json={"transcript": "x" * 100, "estimation_id": "stream-123"},
        headers={"X-API-Key": "test-estimate-key"},
    )

    assert response.status_code == 202
    progress = client.get(
        "/v1/estimate/graph/stream-123/progress",
        headers={"X-API-Key": "test-estimate-key"},
    )
    assert progress.status_code == 200
    assert progress.json()["state"] == "paused"
    assert progress.json()["activity"][0]["message"] == "Complexity: high"
