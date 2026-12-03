import httpx
from streamlit.testing.v1 import AppTest


def test_graph_console_runs_and_renders_the_node_trace(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "estimation_id": "estimate-123",
                "status": "validated",
                "checkpoint_backend": "postgres",
                "estimate": {"total_hours": 120},
                "requirements": ["Build an API."],
                "components": [{"name": "API", "category": "backend"}],
                "budget_matches": [],
                "errors": [],
                "trace": [
                    {"node": "extract_requirements", "summary": "Extracted 1 requirements."}
                ],
            },
        )

    monkeypatch.setattr("graph_ui.httpx.post", post)
    app = AppTest.from_string(
        "from graph_ui import render_graph_console\n"
        "render_graph_console('http://test/v1/estimate/graph', 'test-key')"
    ).run()
    app.button[1].click().run()

    assert not app.exception
    assert calls[0][0] == "http://test/v1/estimate/graph"
    assert calls[0][1]["headers"] == {"X-API-Key": "test-key"}
    assert calls[0][1]["json"]["estimation_id"]
    assert any("120.0 hours" in item.value for item in app.metric)
    assert any("extract_requirements" in item.value for item in app.markdown)
