# Session 14 — failure-mode reproductions

These minimal examples reproduce three common Supervisor/HITL mistakes. Each has a
test asserting the broken behavior and its fix:

| Module | Symptom | Fix |
|---|---|---|
| `routing_no_converge.py` | The router repeats completed agents until the step limit. | Reject agents already dispatched. |
| `state_clobber.py` | Parallel nodes write to the same channel without a reducer. | Add an accumulator reducer. |
| `interrupt_no_resume.py` | Resume targets a different checkpoint thread. | Reuse `s14:<estimation_id>` for both calls. |

Run the demonstrations with
`uv run pytest tests/test_supervisor_failure_modes.py -q`.
