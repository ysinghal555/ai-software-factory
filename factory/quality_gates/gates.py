"""Quality gates.

A phase is complete only when its gate passes with evidence in state. Gates
are checked by the orchestration engine before advancing phases.
"""

from __future__ import annotations

from typing import Optional

from core.state import FactoryState  # noqa: E402


def gate_passed(state: FactoryState, project_id: str, phase: str, gate: str) -> bool:
    result = state.get_quality_gate(project_id, phase, gate)
    return bool(result and result.get("passed"))


def require_gate(state: FactoryState, project_id: str, phase: str, gate: str) -> bool:
    """Return True if gate passed; otherwise record and return False."""
    if gate_passed(state, project_id, phase, gate):
        return True
    state.record_event(project_id, "quality_gate_blocked", {
        "phase": phase, "gate": gate,
    })
    return False
