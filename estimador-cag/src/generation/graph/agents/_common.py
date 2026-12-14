"""Pure helpers for module/task estimates and gate edits."""

from __future__ import annotations

import math

HOURS_PER_DAY = 8.0
LOW_RELIABILITY = 0.35


def engineer_effort_totals(total_hours: float) -> dict[str, float | int]:
    return {
        "total_engineer_hours": round(total_hours, 1),
        "total_engineer_days": round(total_hours / HOURS_PER_DAY),
    }


def modules_from_structure(structure: dict | None) -> list[dict]:
    modules = []
    for module in (structure or {}).get("modules") or []:
        modules.append(
            {
                "name": module.get("name"),
                "tasks": [
                    {"name": task.get("name"), "description": task.get("description")}
                    for task in (module.get("tasks") or [])
                    if task.get("name")
                ],
            }
        )
    return modules


def flag_reason(task_hours: dict) -> str | None:
    if not task_hours.get("has_match"):
        return "no historical analog under the distance threshold"
    if task_hours.get("hours_range") is not None:
        return "historical analogs contradict (a range, not a point)"
    reliability = task_hours.get("reliability")
    if reliability is not None and reliability < LOW_RELIABILITY:
        return f"low reliability ({reliability})"
    return None


def recompute_estimate_totals(modules: list[dict]) -> dict:
    total_hours = 0.0
    grounded = 0
    total_tasks = 0
    for module in modules or []:
        for task in module.get("tasks") or []:
            total_tasks += 1
            hours = task.get("estimated_hours")
            if hours is not None:
                total_hours += hours
                grounded += 1

    ratio = round(grounded / total_tasks, 3) if total_tasks else 0.0
    confidence = (
        "high"
        if total_tasks and grounded == total_tasks
        else ("low" if grounded == 0 else "medium")
    )
    return {
        **engineer_effort_totals(total_hours),
        "grounded_task_ratio": ratio,
        "confidence": confidence,
    }


def build_estimate(approved_modules: list[dict], task_hours: list[dict]) -> dict:
    by_key = {(item.get("module"), item.get("task")): item for item in task_hours}
    out_modules = []
    for module in approved_modules:
        tasks = []
        for task in module.get("tasks") or []:
            result = by_key.get((module.get("name"), task.get("name")))
            tasks.append(
                {
                    "name": task.get("name"),
                    "description": task.get("description"),
                    "estimated_hours": result.get("estimated_hours") if result else None,
                    "reliability": result.get("reliability") if result else None,
                    "has_match": bool(result and result.get("has_match")),
                    "hours_range": result.get("hours_range") if result else None,
                    "neighbors": result.get("neighbors") or [] if result else [],
                }
            )
        out_modules.append({"name": module.get("name"), "tasks": tasks})
    return {"modules": out_modules, **recompute_estimate_totals(out_modules)}


def apply_estimate_overrides(estimate: dict, overrides: dict) -> dict:
    """Apply gate-2 hours without allowing edits to the approved structure."""
    incoming = overrides.get("modules")
    if not isinstance(incoming, list):
        raise TypeError("Estimate overrides must include the approved modules.")
    current = estimate.get("modules") or []
    if len(incoming) != len(current):
        raise ValueError("Estimate override modules do not match the approved structure.")

    modules = []
    for original, edited in zip(current, incoming):
        if not isinstance(edited, dict) or edited.get("name") != original.get("name"):
            raise ValueError("Estimate override module names must match the approved structure.")
        original_tasks = original.get("tasks") or []
        edited_tasks = edited.get("tasks")
        if not isinstance(edited_tasks, list) or len(edited_tasks) != len(original_tasks):
            raise ValueError("Estimate override tasks do not match the approved structure.")
        tasks = []
        for task, edited_task in zip(original_tasks, edited_tasks):
            if not isinstance(edited_task, dict) or edited_task.get("name") != task.get("name"):
                raise ValueError("Estimate override task names must match the approved structure.")
            hours = edited_task.get("estimated_hours")
            if hours is not None and (
                isinstance(hours, bool)
                or not isinstance(hours, (int, float))
                or not math.isfinite(float(hours))
                or hours < 0
                or hours > 20_000
            ):
                raise ValueError("Task hours must be between 0 and 20000.")
            tasks.append({**task, "estimated_hours": hours})
        modules.append({**original, "tasks": tasks})

    return {**estimate, "modules": modules, **recompute_estimate_totals(modules)}
