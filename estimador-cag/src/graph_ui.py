"""Streamlit client for the live, human-gated estimation graph."""

from __future__ import annotations

import math
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st

from service_auth import service_headers

_SAMPLE_PATH = (
    Path(__file__).resolve().parent.parent
    / "exercises"
    / "session-13"
    / "sample_transcript_complex.txt"
)

_FLOW = (
    ("Morpheus · Classifier", "Complexity and a clean, grounded project brief."),
    ("Neo · Structure", "Module/task decomposition, with no hour estimates."),
    ("Operator · Gate 1", "Edit and approve the module/task structure."),
    ("Tank · Hours ×N", "Parallel historical task retrieval; no LLM-generated hours."),
    ("Trinity · Recovery", "One agentic recovery pass for doubtful retrievals."),
    ("Oracle · Analysis", "Reliability report; it does not change estimate numbers."),
    ("Operator · Gate 2", "Complete missing hours, review and validate the estimate."),
    ("Architect · Proposal", "Optional client proposal, grounded in the validated estimate."),
)


def _request(method: str, url: str, api_key: str, **kwargs) -> dict | None:
    try:
        response = httpx.request(
            method,
            url,
            headers=service_headers({"X-API-Key": api_key}),
            timeout=httpx.Timeout(600.0, connect=10.0),
            **kwargs,
        )
        response.raise_for_status()
        return response.json() if response.content else {}
    except httpx.HTTPStatusError as exc:
        st.error(f"Service returned {exc.response.status_code}: {exc.response.text}")
    except (httpx.HTTPError, ValueError) as exc:
        st.error(f"Could not use the estimation graph service: {exc}")
    return None


def _render_catalog() -> None:
    with st.expander("How the graph works"):
        st.caption(
            "The API owns the LangGraph run and its checkpoint. The Streamlit client starts "
            "the run, handles both human review gates, and can reopen a run by its ID."
        )
        for index, (name, description) in enumerate(_FLOW, 1):
            st.markdown(f"**{index}. {name}** — {description}")
        st.caption(
            "Command(goto) transfers control between agents; interrupt() pauses at each "
            "human gate; Send fans out one independent task-hours search per approved task."
        )


def _flatten_structure(structure: dict | None) -> list[dict]:
    rows = []
    for module in (structure or {}).get("modules") or []:
        tasks = module.get("tasks") or []
        if not tasks:
            rows.append({"module": module.get("name", ""), "task": "", "description": ""})
        for task in tasks:
            rows.append(
                {
                    "module": module.get("name", ""),
                    "task": task.get("name", ""),
                    "description": task.get("description") or "",
                }
            )
    return rows or [{"module": "", "task": "", "description": ""}]


def _modules_from_rows(rows: list[dict]) -> list[dict]:
    modules: dict[str, dict] = {}
    for row in rows:
        module_name = str(row.get("module") or "").strip()
        task_name = str(row.get("task") or "").strip()
        if not module_name and not task_name:
            continue
        if not module_name or not task_name:
            raise ValueError("Every row needs both a module name and a task name.")
        module = modules.setdefault(module_name, {"name": module_name, "tasks": []})
        if any(task["name"] == task_name for task in module["tasks"]):
            raise ValueError(f"Task names must be unique within module {module_name!r}.")
        module["tasks"].append(
            {
                "name": task_name,
                "description": str(row.get("description") or "").strip() or None,
            }
        )
    if not modules:
        raise ValueError("Add at least one module and task before approving the structure.")
    return list(modules.values())


def _gate_structure(endpoint: str, api_key: str, run: dict) -> None:
    pending = run.get("pending_gate") or {}
    payload = pending.get("payload") or {}
    st.subheader("Human gate 1 · Review the structure")
    st.caption(
        f"Complexity: **{run.get('complexity') or payload.get('complexity') or 'unknown'}**. "
        "Edit the proposed modules and tasks, then approve to estimate task hours."
    )
    structure = run.get("structure") or payload.get("structure") or {}
    with st.form(f"graph_structure_gate_{run['estimation_id']}"):
        edited = st.data_editor(
            pd.DataFrame(_flatten_structure(structure)),
            num_rows="dynamic",
            hide_index=True,
            use_container_width=True,
            key=f"graph_structure_editor_{run['estimation_id']}",
            column_config={
                "module": st.column_config.TextColumn("Module", required=True),
                "task": st.column_config.TextColumn("Task", required=True),
                "description": st.column_config.TextColumn("Description"),
            },
        )
        submitted = st.form_submit_button("Approve structure and estimate hours", type="primary")
    if not submitted:
        return
    try:
        modules = _modules_from_rows(edited.to_dict(orient="records"))
    except ValueError as exc:
        st.error(str(exc))
        return
    response = _request(
        "POST",
        f"{endpoint}/{run['estimation_id']}/resume-stream",
        api_key,
        json={"decision": {"approved": True, "modules": modules}},
    )
    if response is not None:
        st.success("Structure approved. The task-hours branches and analysis are running.")


def _estimate_rows(estimate: dict) -> list[dict]:
    rows = []
    for module in estimate.get("modules") or []:
        for task in module.get("tasks") or []:
            rows.append(
                {
                    "module": module.get("name", ""),
                    "task": task.get("name", ""),
                    "description": task.get("description") or "",
                    "estimated_hours": task.get("estimated_hours"),
                    "match": "matched" if task.get("has_match") else "no match",
                }
            )
    return rows


def _edited_estimate_modules(estimate: dict, rows: list[dict]) -> list[dict]:
    if len(rows) != sum(len(module.get("tasks") or []) for module in estimate.get("modules") or []):
        raise ValueError("The task rows no longer match the approved structure.")
    modules = []
    offset = 0
    for module in estimate.get("modules") or []:
        tasks = []
        for task in module.get("tasks") or []:
            raw_hours = rows[offset].get("estimated_hours")
            offset += 1
            if raw_hours is None or pd.isna(raw_hours):
                hours = None
            elif isinstance(raw_hours, bool) or not isinstance(raw_hours, (int, float)):
                raise ValueError(f"Hours for {task['name']!r} must be a non-negative number.")
            elif not math.isfinite(float(raw_hours)) or raw_hours < 0 or raw_hours > 20_000:
                raise ValueError(f"Hours for {task['name']!r} must be between 0 and 20000.")
            else:
                hours = float(raw_hours)
            tasks.append({**task, "estimated_hours": hours})
        modules.append({**module, "tasks": tasks})
    return modules


def _gate_final(endpoint: str, api_key: str, run: dict) -> None:
    st.subheader("Human gate 2 · Final review")
    report = run.get("analysis_report") or {}
    st.caption(
        f"Reliability: **{report.get('overall_confidence', 'unknown')}** · "
        f"Grounded tasks: **{report.get('grounded_task_ratio', 0):.0%}**"
    )
    if report.get("summary"):
        st.write(report["summary"])
    weak_points = report.get("weak_points") or []
    if weak_points:
        st.markdown("**Points to review**")
        st.write(weak_points)

    estimate = run.get("estimate") or {}
    rows = _estimate_rows(estimate)
    with st.form(f"graph_final_gate_{run['estimation_id']}"):
        edited = st.data_editor(
            pd.DataFrame(rows),
            hide_index=True,
            use_container_width=True,
            key=f"graph_hours_editor_{run['estimation_id']}",
            column_config={
                "module": st.column_config.TextColumn("Module", disabled=True),
                "task": st.column_config.TextColumn("Task", disabled=True),
                "description": st.column_config.TextColumn("Description", disabled=True),
                "estimated_hours": st.column_config.NumberColumn(
                    "Estimated hours",
                    min_value=0.0,
                    max_value=20_000.0,
                    step=0.5,
                    format="%.1f",
                    help="Complete missing hours or adjust the estimate.",
                ),
                "match": st.column_config.TextColumn("Historical match", disabled=True),
            },
        )
        want_proposal = st.checkbox(
            "Draft a commercial proposal after validation",
            value=True,
            key=f"graph_want_proposal_{run['estimation_id']}",
        )
        submitted = st.form_submit_button("Validate and finish", type="primary")
    if not submitted:
        return
    try:
        modules = _edited_estimate_modules(estimate, edited.to_dict(orient="records"))
    except ValueError as exc:
        st.error(str(exc))
        return
    response = _request(
        "POST",
        f"{endpoint}/{run['estimation_id']}/resume-stream",
        api_key,
        json={
            "decision": {
                "validated": True,
                "want_proposal": want_proposal,
                "estimate_overrides": {"modules": modules},
            }
        },
    )
    if response is not None:
        st.success("Estimate validated. Completing the requested final stage.")


def _render_completed(endpoint: str, api_key: str, run: dict) -> None:
    estimate = run.get("estimate") or {}
    st.subheader("Graph completed")
    status = run.get("status") or "needs_review"
    if status == "validated":
        st.success("Estimate validated.")
    else:
        st.warning("Estimate completed and requires review.")
    col1, col2, col3 = st.columns(3)
    col1.metric("Total effort", f"{estimate.get('total_engineer_hours', 0):,.1f} hours")
    col2.metric("Engineer-days", f"{estimate.get('total_engineer_days', 0):,}")
    col3.metric("Grounded tasks", f"{estimate.get('grounded_task_ratio', 0):.0%}")
    st.json(estimate.get("modules") or [])
    report = run.get("analysis_report") or {}
    with st.expander("Reliability report"):
        st.write(report.get("summary", ""))
        st.write(report.get("weak_points") or [])

    proposal = run.get("proposal") or st.session_state.get(f"graph_proposal_{run['estimation_id']}")
    if proposal:
        st.markdown("#### Commercial proposal")
        title = run.get("proposal_title") or st.session_state.get(
            f"graph_proposal_title_{run['estimation_id']}"
        )
        if title:
            st.markdown(f"**{title}**")
        st.markdown(proposal)
        st.download_button(
            "Download proposal",
            data=proposal,
            file_name=f"proposal-{run['estimation_id']}.md",
            mime="text/markdown",
            key=f"graph_download_proposal_{run['estimation_id']}",
        )
    elif status == "validated":
        if st.button(
            "Generate proposal",
            type="primary",
            key=f"graph_generate_proposal_{run['estimation_id']}",
        ):
            result = _request(
                "POST",
                f"{endpoint}/{run['estimation_id']}/proposal",
                api_key,
            )
            if result is not None:
                st.session_state[f"graph_proposal_{run['estimation_id']}"] = result["body_markdown"]
                st.session_state[f"graph_proposal_title_{run['estimation_id']}"] = result["title"]
                st.rerun(scope="fragment")


@st.fragment(run_every="2s")
def _render_active_run(endpoint: str, api_key: str, estimation_id: str) -> None:
    result = _request("GET", f"{endpoint}/{estimation_id}/progress", api_key)
    if result is None:
        return
    st.caption(f"Run `{estimation_id}` · state: **{result['state']}**")
    activity = result.get("activity") or []
    if activity:
        with st.expander(f"Agent activity · {len(activity)} events", expanded=True):
            for entry in activity:
                st.markdown(f"**{entry['label']}** — {entry['message']}")
    state = result["state"]
    if state == "running":
        st.info("Agents are working. This panel refreshes automatically.")
    elif state == "paused":
        gate = (result.get("pending_gate") or {}).get("gate")
        if gate == "structure_review":
            _gate_structure(endpoint, api_key, result)
        elif gate == "final_review":
            _gate_final(endpoint, api_key, result)
        else:
            st.error(f"The graph paused at an unsupported gate: {gate!r}.")
    elif state == "completed":
        _render_completed(endpoint, api_key, result)
    else:
        st.error("The graph failed. Review the activity feed and service logs, then retry.")


def render_graph_console(endpoint: str, api_key: str | None) -> None:
    st.subheader("LangGraph multi-agent estimate")
    if not api_key:
        st.error("Configure ESTIMATE_API_KEY to use the graph console.")
        return
    _render_catalog()

    if "graph_transcript" not in st.session_state:
        st.session_state.graph_transcript = _SAMPLE_PATH.read_text(encoding="utf-8")
    with st.form("graph_start_form"):
        transcript = st.text_area(
            "Meeting transcript",
            key="graph_transcript",
            height=280,
            max_chars=50_000,
            help="Paste a transcript or start with the complex Session 13 example.",
        )
        start = st.form_submit_button("Start estimation graph", type="primary")
    if start:
        text = transcript.strip()
        if not 100 <= len(text) <= 50_000:
            st.error("The transcript must contain between 100 and 50,000 characters.")
        else:
            result = _request(
                "POST",
                f"{endpoint}/stream",
                api_key,
                json={"transcript": text},
            )
            if result is not None:
                st.session_state["graph_run_id"] = result["estimation_id"]
                st.session_state["graph_run_state"] = "running"

    with st.expander("Open a saved graph run"):
        run_id = st.text_input("Estimation ID", key="graph_open_run_id")
        if st.button("Open run", key="graph_open_run"):
            if not run_id.strip():
                st.error("Enter an estimation ID.")
            else:
                result = _request(
                    "GET",
                    f"{endpoint}/{run_id.strip()}/state",
                    api_key,
                )
                if result is not None:
                    st.session_state["graph_run_id"] = run_id.strip()
                    st.session_state["graph_run_state"] = result["state"]

    active_id = st.session_state.get("graph_run_id")
    if active_id:
        _render_active_run(endpoint, api_key, active_id)
