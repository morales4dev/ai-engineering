from types import SimpleNamespace

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from graph_ui import _edited_estimate_modules, _modules_from_rows


def test_structure_editor_rows_build_modules_without_losing_descriptions():
    modules = _modules_from_rows(
        [
            {"module": "API", "task": "Authentication", "description": "Secure endpoints."},
            {"module": "API", "task": "Orders", "description": ""},
            {"module": "Web", "task": "Dashboard", "description": "Show metrics."},
        ]
    )

    assert modules == [
        {
            "name": "API",
            "tasks": [
                {"name": "Authentication", "description": "Secure endpoints."},
                {"name": "Orders", "description": None},
            ],
        },
        {"name": "Web", "tasks": [{"name": "Dashboard", "description": "Show metrics."}]},
    ]


def test_final_hours_editor_rejects_negative_values():
    estimate = {"modules": [{"name": "API", "tasks": [{"name": "Build", "estimated_hours": 20}]}]}

    with pytest.raises(ValueError, match="between 0 and 20000"):
        _edited_estimate_modules(
            estimate,
            [
                {
                    "module": "API",
                    "task": "Build",
                    "description": "",
                    "estimated_hours": -1,
                    "match": "matched",
                }
            ],
        )


def test_graph_console_starts_streaming_run_and_polls_progress(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "service_auth.get_settings",
        lambda: SimpleNamespace(AI_SERVICE_TOKEN="service-secret"),
    )

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if method == "POST":
            return httpx.Response(
                202,
                request=httpx.Request(method, url),
                json={"estimation_id": "estimate-123", "state": "running"},
            )
        return httpx.Response(
            200,
            request=httpx.Request(method, url),
            json={
                "estimation_id": "estimate-123",
                "state": "running",
                "activity": [],
            },
        )

    monkeypatch.setattr("graph_ui.httpx.request", request)
    app = AppTest.from_string(
        "from graph_ui import render_graph_console\n"
        "render_graph_console('http://test/v1/estimate/graph', 'test-key')"
    ).run()
    start = next(button for button in app.button if button.label == "Start estimation graph")
    start.click().run()

    assert not app.exception
    assert calls[0][0:2] == ("POST", "http://test/v1/estimate/graph/stream")
    assert calls[0][2]["headers"] == {
        "X-API-Key": "test-key",
        "X-Service-Token": "service-secret",
    }
    assert any(url.endswith("/estimate-123/progress") for _method, url, _kwargs in calls)
    assert any("Agents are working" in item.value for item in app.info)
