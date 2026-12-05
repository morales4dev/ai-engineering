"""In-process activity feed for graph runs, used by the Streamlit live panel."""

from __future__ import annotations

import threading
from datetime import UTC, datetime

_NODE_LABELS = {
    "classifier_agent": ("classifier", "Classifier"),
    "structure_agent": ("structure", "Structure"),
    "human_gate_structure": ("gate_structure", "Gate 1"),
    "estimate_task_hours": ("hours", "Hours"),
    "recover_and_handover": ("recover", "Recover"),
    "analysis_agent": ("analysis", "Analysis"),
    "human_gate_analysis": ("gate_analysis", "Gate 2"),
    "proposal_agent": ("proposal", "Proposal"),
}


def _updates(value) -> list[dict]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def describe_node(node_name: str, update) -> list[dict]:
    key, label = _NODE_LABELS.get(node_name, (node_name, node_name))
    updates = _updates(update)
    if node_name == "classifier_agent":
        complexity = next((item["complexity"] for item in updates if "complexity" in item), "?")
        return [{"node": key, "label": label, "message": f"Complexity: {complexity}"}]
    if node_name == "structure_agent":
        structure = next((item["structure"] for item in updates if "structure" in item), {})
        modules = structure.get("modules") or []
        tasks = sum(len(module.get("tasks") or []) for module in modules)
        return [{"node": key, "label": label, "message": f"{len(modules)} modules · {tasks} tasks"}]
    if node_name == "estimate_task_hours":
        lines = []
        for item in updates:
            for result in item.get("task_hours") or []:
                hours = result.get("estimated_hours")
                message = (
                    f"{result.get('task', 'Task')}: {hours} h"
                    if result.get("has_match") and hours is not None
                    else f"{result.get('task', 'Task')}: no historical match"
                )
                lines.append({"node": key, "label": label, "message": message})
        return lines or [{"node": key, "label": label, "message": "Estimating task hours"}]
    if node_name == "recover_and_handover":
        estimate = next((item["estimate"] for item in updates if "estimate" in item), {})
        days = estimate.get("total_engineer_days")
        suffix = f" · {days} days" if days is not None else ""
        return [{"node": key, "label": label, "message": f"Estimate assembled{suffix}"}]
    if node_name == "analysis_agent":
        report = next(
            (item["analysis_report"] for item in updates if "analysis_report" in item), {}
        )
        return [
            {
                "node": key,
                "label": label,
                "message": f"Confidence {report.get('overall_confidence', '?')} · "
                f"grounded {round(report.get('grounded_task_ratio', 0) * 100)}%",
            }
        ]
    if node_name == "proposal_agent":
        proposal = next((item["proposal"] for item in updates if "proposal" in item), "")
        return [
            {"node": key, "label": label, "message": f"Proposal drafted ({len(proposal)} chars)"}
        ]
    if node_name == "human_gate_structure":
        return [{"node": key, "label": label, "message": "Structure approved"}]
    if node_name == "human_gate_analysis":
        return [{"node": key, "label": label, "message": "Final review submitted"}]
    return [{"node": key, "label": label, "message": "Complete"}]


class GraphActivityLog:
    """Thread-safe activity and run-state store for this single service process."""

    def __init__(self) -> None:
        self._entries: dict[str, list[dict]] = {}
        self._states: dict[str, str] = {}
        self._lock = threading.Lock()

    def reset(self, estimation_id: str) -> None:
        with self._lock:
            self._entries[estimation_id] = []
            self._states[estimation_id] = "running"

    def append(self, estimation_id: str, node: str, label: str, message: str) -> None:
        with self._lock:
            bucket = self._entries.setdefault(estimation_id, [])
            bucket.append(
                {
                    "seq": len(bucket),
                    "node": node,
                    "label": label,
                    "message": message,
                    "ts": datetime.now(UTC).isoformat(),
                }
            )

    def read(self, estimation_id: str) -> list[dict]:
        with self._lock:
            return list(self._entries.get(estimation_id, []))

    def set_state(self, estimation_id: str, state: str) -> None:
        with self._lock:
            self._states[estimation_id] = state

    def get_state(self, estimation_id: str) -> str | None:
        with self._lock:
            return self._states.get(estimation_id)
