"""Factory Orchestrator — state-management helpers for real OpenCode delegation.

The OpenCode conversation (the Factory Orchestrator model) performs real
engineering by delegating to live subagents via the `subagent` tool. This
module wraps :class:`core.state.FactoryState` and provides the state-management
helpers the Orchestrator uses to track delegation, execution mode, evidence,
and quality gates.

This module does NOT create subagents itself (a Python subprocess cannot create
OpenCode subagents). It is the state-management layer used BY the Orchestrator
while it delegates to the Business Analyst, Solution Architect, Backend/Frontend
Engineer, Code Reviewer, QA Engineer, and Independent Validator subagents.

Execution modes (enforced at delivery gates):

    REAL          — task executed by a live OpenCode subagent; code written,
                    tests run, evidence recorded in SQLite. Satisfies REAL
                    delivery gates.
    SIMULATED     — task planned but not executed by a real agent (CLI
                    placeholder / fixture / dry-run). Never satisfies a
                    mandatory REAL delivery gate.
    NOT_VERIFIED  — insufficient evidence to classify.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.state import FactoryState  # noqa: E402

# Execution modes
REAL = "REAL"
SIMULATED = "SIMULATED"
NOT_VERIFIED = "NOT_VERIFIED"

VALID_EXECUTION_MODES = {REAL, SIMULATED, NOT_VERIFIED}

# Phase -> quality gate that must pass with REAL evidence before advancing.
PHASE_GATES = {
    "discovery": ["standards_discovered"],
    "analysis": ["requirements_complete"],
    "architecture": ["design_reviewed"],
    "implementation": ["tests_pass"],
    "review": ["review_accept"],
    "qa": ["qa_pass"],
    "validation": ["validation_pass"],
}

PHASE_ORDER = [
    "intake", "discovery", "analysis", "challenge", "architecture",
    "planning", "implementation", "review", "qa", "security_performance",
    "validation", "delivery",
]


class FactoryOrchestrator:
    """State-management helpers for the OpenCode Factory Orchestrator.

    Wraps FactoryState. All methods persist to SQLite; none invoke subagents.
    The calling conversation (Orchestrator model) is responsible for real
    subagent delegation and for inspecting agent output before marking work
    complete.
    """

    def __init__(self, state: FactoryState):
        self.state = state

    # ------------------------------------------------------------------ setup

    def setup_project(
        self,
        project_id: str,
        name: str,
        problem_statement: str,
        workspace_path: str,
        repo_path: Optional[str] = None,
    ) -> None:
        """Create a project, preserve the problem statement, and initialize
        all lifecycle phases as pending. Returns once setup is complete;
        real orchestration (subagent delegation) happens next in the
        OpenCode conversation.
        """
        self.state.create_project(
            project_id, name, problem_statement, workspace_path, repo_path
        )
        self.state.record_event(
            project_id, "project_started",
            {
                "project_id": project_id,
                "name": name,
                "problem_statement": problem_statement,
                "repo_path": repo_path,
                "workspace": workspace_path,
                "setup_mode": "real_orchestration_required",
            },
        )
        self.state.set_phase(
            project_id, "intake", "completed",
            evidence="workspace created, problem statement preserved verbatim",
        )
        self.state.record_event(
            project_id, "intake_completed",
            {"workspace": workspace_path, "problem_preserved": True},
        )

    # ------------------------------------------------------------------ tasks

    def register_task(
        self,
        project_id: str,
        task_id: str,
        requirement_id: Optional[str],
        description: str,
        agent: str,
        execution_mode: str = REAL,
        dependencies: Optional[List[str]] = None,
        file_ownership: Optional[List[str]] = None,
        acceptance_criteria: Optional[List[str]] = None,
        test_strategy: Optional[str] = None,
    ) -> None:
        """Register a task in the dependency-aware task graph.

        `execution_mode` must be one of REAL / SIMULATED / NOT_VERIFIED.
        Real engineering tasks delegated to live subagents use REAL.
        """
        if execution_mode not in VALID_EXECUTION_MODES:
            raise ValueError(
                f"invalid execution_mode '{execution_mode}'; "
                f"must be one of {sorted(VALID_EXECUTION_MODES)}"
            )
        self.state.create_task(
            {
                "task_id": task_id,
                "project_id": project_id,
                "requirement_id": requirement_id,
                "description": description,
                "agent": agent,
                "execution_mode": execution_mode,
                "dependencies": dependencies or [],
                "file_ownership": file_ownership or [],
                "acceptance_criteria": acceptance_criteria or [],
                "test_strategy": test_strategy,
            }
        )
        self.state.record_event(
            project_id, "task_registered",
            {
                "task_id": task_id, "agent": agent,
                "execution_mode": execution_mode,
                "requirement_id": requirement_id,
                "dependencies": dependencies or [],
                "file_ownership": file_ownership or [],
            },
        )

    def complete_task_with_evidence(
        self,
        task_id: str,
        result: str,
        evidence: Optional[str] = None,
        execution_mode: Optional[str] = None,
    ) -> None:
        """Mark a task complete with evidence and (optionally) record its
        execution mode. `result` should be 'complete' / 'rejected' / 'rework'.

        The Orchestrator calls this only after inspecting the subagent's
        output and confirming REAL engineering evidence exists.
        """
        self.state.complete_task(task_id, result, evidence=evidence)
        if execution_mode is not None:
            if execution_mode not in VALID_EXECUTION_MODES:
                raise ValueError(
                    f"invalid execution_mode '{execution_mode}'"
                )
            self.state.conn.execute(
                "UPDATE tasks SET execution_mode = ? WHERE task_id = ?",
                (execution_mode, task_id),
            )
            self.state.conn.commit()
        # Emit a completion event capturing the execution mode for audit.
        task = self.state.get_task(task_id)
        if task:
            self.state.record_event(
                task["project_id"], "task_completed",
                {
                    "task_id": task_id,
                    "agent": task.get("agent"),
                    "result": result,
                    "execution_mode": task.get("execution_mode"),
                    "evidence": evidence,
                },
            )

    def fail_task(self, task_id: str, error: str) -> None:
        """Record a task failure (preserves completed work elsewhere)."""
        task = self.state.get_task(task_id)
        self.state.fail_task(task_id, evidence=error)
        self.state.record_event(
            task["project_id"] if task else None, "task_failed",
            {"task_id": task_id, "error": error},
        )

    def rework_task(self, task_id: str) -> None:
        """Reset a completed/rejected task to pending for re-execution."""
        self.state.rework_task(task_id)
        task = self.state.get_task(task_id)
        self.state.record_event(
            task["project_id"] if task else None, "task_reworked",
            {"task_id": task_id},
        )

    def list_tasks(self, project_id: str) -> List[dict]:
        return self.state.list_tasks(project_id)

    def get_task(self, task_id: str) -> Optional[dict]:
        return self.state.get_task(task_id)

    def ready_tasks(self, project_id: str) -> List[dict]:
        return self.state.ready_tasks(project_id)

    def all_tasks_complete(self, project_id: str) -> bool:
        tasks = self.state.list_tasks(project_id)
        return bool(tasks) and all(
            t["status"] == "complete" for t in tasks
        )

    def all_tasks_real(self, project_id: str) -> bool:
        """True iff every task has execution_mode == REAL."""
        tasks = self.state.list_tasks(project_id)
        if not tasks:
            return False
        return all(t.get("execution_mode") == REAL for t in tasks)

    def non_real_tasks(self, project_id: str) -> List[dict]:
        """Tasks that are not REAL (SIMULATED or NOT_VERIFIED)."""
        return [
            t for t in self.state.list_tasks(project_id)
            if t.get("execution_mode") != REAL
        ]

    # ------------------------------------------------------------------ quality gates

    def record_gate(
        self,
        project_id: str,
        phase: str,
        gate: str,
        passed: bool,
        evidence: Optional[str] = None,
    ) -> None:
        """Record a quality-gate result. `evidence` should reference a REAL
        artifact (file path, test-result id, review event, validator verdict).
        """
        self.state.record_quality_gate(
            project_id, phase, gate, passed, evidence
        )
        self.state.record_event(
            project_id, "quality_gate_recorded",
            {
                "phase": phase, "gate": gate,
                "passed": passed, "evidence": evidence,
            },
        )

    def gate_passed(self, project_id: str, phase: str, gate: str) -> bool:
        result = self.state.get_quality_gate(project_id, phase, gate)
        return bool(result and result.get("passed"))

    def require_gate(self, project_id: str, phase: str, gate: str) -> bool:
        """Return True if the gate passed with evidence; otherwise record a
        block and return False. A gate with no record is not passed.
        """
        if self.gate_passed(project_id, phase, gate):
            return True
        self.state.record_event(
            project_id, "quality_gate_blocked",
            {"phase": phase, "gate": gate},
        )
        return False

    # ------------------------------------------------------------------ phases

    def set_phase(
        self,
        project_id: str,
        phase: str,
        status: str,
        evidence: Optional[str] = None,
    ) -> None:
        self.state.set_phase(project_id, phase, status, evidence=evidence)
        self.state.record_event(
            project_id, "phase_status_changed",
            {"phase": phase, "status": status, "evidence": evidence},
        )

    def lifecycle_consistent(self, project_id: str) -> bool:
        return self.state.lifecycle_is_consistent(project_id)

    def lifecycle_violations(self, project_id: str) -> List[dict]:
        return self.state.validate_lifecycle_invariants(project_id)

    # ------------------------------------------------------------------ delivery readiness

    def delivery_readiness(self, project_id: str) -> Dict[str, Any]:
        """Assess whether the project is ready for DELIVERY.

        Returns a dict with `ready` (bool), `checks`, and `blockers`.
        Delivery requires:
          - all phases complete (lifecycle consistent)
          - all tasks complete and execution_mode == REAL
          - all required quality gates passed
          - test execution evidence (passed > 0, failed == 0)
          - all complete tasks reviewed with ACCEPT
          - no critical/high open defects
        """
        checks: Dict[str, bool] = {}
        blockers: List[str] = []

        # Lifecycle consistency.
        consistent = self.lifecycle_consistent(project_id)
        checks["lifecycle_consistent"] = consistent
        if not consistent:
            blockers.append("lifecycle invariants not satisfied")

        # All phases complete.
        phases = {
            row["phase"]: row["status"]
            for row in self.state.conn.execute(
                "SELECT phase, status FROM phases WHERE project_id = ?",
                (project_id,),
            )
        }
        all_phases_complete = all(
            phases.get(p) == "completed" for p in PHASE_ORDER
        )
        checks["all_phases_complete"] = all_phases_complete
        if not all_phases_complete:
            incomplete = [
                p for p in PHASE_ORDER if phases.get(p) != "completed"
            ]
            blockers.append(f"incomplete phases: {incomplete}")

        # All tasks complete and REAL.
        tasks_complete = self.all_tasks_complete(project_id)
        checks["tasks_complete"] = tasks_complete
        if not tasks_complete:
            blockers.append("not all tasks complete")

        all_real = self.all_tasks_real(project_id)
        checks["all_tasks_real"] = all_real
        if not all_real:
            non_real = [t["task_id"] for t in self.non_real_tasks(project_id)]
            blockers.append(f"non-REAL tasks: {non_real}")

        # All required quality gates passed.
        all_gates = True
        missing_gates: List[str] = []
        for phase, gates in PHASE_GATES.items():
            for gate in gates:
                if not self.gate_passed(project_id, phase, gate):
                    all_gates = False
                    missing_gates.append(f"{phase}/{gate}")
        checks["all_quality_gates_pass"] = all_gates
        if not all_gates:
            blockers.append(f"missing/failed gates: {missing_gates}")

        # Test execution evidence.
        test_rows = self.state.conn.execute(
            "SELECT * FROM test_results WHERE project_id = ?",
            (project_id,),
        ).fetchall()
        total_passed = sum(r["passed"] for r in test_rows)
        total_failed = sum(r["failed"] for r in test_rows)
        tests_executed = len(test_rows) > 0
        tests_all_pass = tests_executed and total_passed > 0 and total_failed == 0
        checks["tests_executed"] = tests_executed
        checks["tests_all_pass"] = tests_all_pass
        if not tests_executed:
            blockers.append("no test execution evidence")
        elif not tests_all_pass:
            blockers.append(
                f"tests not all passing (passed={total_passed}, failed={total_failed})"
            )

        # All complete tasks reviewed with ACCEPT.
        events = self.state.list_events(project_id)
        review_events = [e for e in events if e["type"] == "task_reviewed"]
        import json
        accepted_task_ids = {
            json.loads(e["data"] or "{}").get("task_id")
            for e in review_events
            if "ACCEPT" in (json.loads(e["data"] or "{}").get("decision") or "")
        }
        complete_task_ids = {
            t["task_id"] for t in self.state.list_tasks(project_id)
            if t["status"] == "complete"
        }
        all_reviewed = bool(complete_task_ids) and complete_task_ids.issubset(
            accepted_task_ids
        )
        checks["all_tasks_reviewed"] = all_reviewed
        if not all_reviewed:
            unreviewed = complete_task_ids - accepted_task_ids
            blockers.append(f"tasks not reviewed/accepted: {sorted(unreviewed)}")

        # No critical/high open defects.
        defects = self.state.conn.execute(
            "SELECT * FROM defects WHERE project_id = ? AND status = 'open'",
            (project_id,),
        ).fetchall()
        critical_open = [
            d for d in defects if d.get("severity") in ("critical", "high")
        ]
        checks["no_critical_open_defects"] = len(critical_open) == 0
        if critical_open:
            blockers.append(f"{len(critical_open)} critical/high open defect(s)")

        ready = (
            consistent
            and all_phases_complete
            and tasks_complete
            and all_real
            and all_gates
            and tests_all_pass
            and all_reviewed
            and len(critical_open) == 0
        )

        return {
            "project_id": project_id,
            "ready": ready,
            "checks": checks,
            "blockers": blockers,
        }

    # ------------------------------------------------------------------ change requests

    def record_change_request(
        self,
        project_id: str,
        change_id: str,
        description: str,
    ) -> None:
        self.state.create_change_request(project_id, change_id, description)
        self.state.record_event(
            project_id, "change_request_received",
            {"change_id": change_id, "request": description},
        )
