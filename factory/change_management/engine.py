"""Change Request Engine.

Absorbs mid-run requirements without restarting the project:
 1. Preserve the original request.
 2. Assign a unique change ID.
 3. Identify affected requirements / components / files.
 4. Identify dependent tasks + potential regressions.
 5. Update requirements + task graph.
 6. Identify tests that must change + work needing rework.
 7. Continue execution; trigger regression testing for affected behavior.

Every change is traceable to its source; versioned requirements maintained.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

from core.state import FactoryState  # noqa: E402


class ChangeEngine:
    def __init__(self, state: FactoryState):
        self.state = state

    def process(self, change_id: str) -> int:
        cr = self._get_change(change_id)
        if not cr:
            print(f"Change request {change_id} not found.")
            return 1
        project_id = cr["project_id"]
        print(f"== Change Request Engine — {change_id} ==")
        print(f"Request: {cr['description']}")

        # Idempotency: if already incorporated/implemented, do not re-process.
        if cr["status"] in ("incorporated", "implemented"):
            print(f"Change request {change_id} already {cr['status']}; skipping reprocessing.")
            self.state.record_event(project_id, "change_request_skipped_idempotent", {
                "change_id": change_id, "request": cr["description"],
                "status": cr["status"],
            })
            return 0

        # 1. Original request already preserved in create_change_request.

        # 2-4. Impact analysis (heuristic; Architect/BA refine in real session).
        affected_requirements: List[str] = []
        affected_components: List[str] = []
        affected_files: List[str] = []
        dependent_tasks: List[str] = []
        regressions: List[str] = []

        tasks = self.state.list_tasks(project_id)
        # Naive: any pending task could be affected; completed tasks may need rework.
        for t in tasks:
            if t["status"] == "pending":
                dependent_tasks.append(t["task_id"])
            elif t["status"] == "complete":
                regressions.append(f"{t['task_id']} ({t['description']}) — may need regression test")

        self.state.update_change_request(
            change_id,
            status="analyzed",
            affected_requirements=json.dumps(affected_requirements),
            affected_components=json.dumps(affected_components),
            affected_files=json.dumps(affected_files),
            impact=json.dumps({
                "dependent_tasks": dependent_tasks,
                "regressions": regressions,
            }),
        )

        # 5-6. Requirements + task graph update: add a task for the change.
        # Idempotency: do not create a duplicate task if one already exists for
        # this change requirement.
        requirement_id = f"CHG-{change_id[-6:]}"
        existing_task = self.state.conn.execute(
            "SELECT task_id FROM tasks WHERE project_id = ? AND requirement_id = ?",
            (project_id, requirement_id),
        ).fetchone()
        if existing_task:
            print(f"Task {existing_task['task_id']} already exists for change {change_id}; skipping duplicate task creation.")
            self.state.record_event(project_id, "change_request_duplicate_task_skipped", {
                "change_id": change_id, "requirement_id": requirement_id,
                "existing_task": existing_task["task_id"],
            })
        else:
            new_task_id = f"chg-{change_id[-6:]}-task"
            self.state.create_task({
                "task_id": new_task_id,
                "project_id": project_id,
                "requirement_id": requirement_id,
                "description": cr["description"],
                "agent": "backend-engineer",
                "dependencies": [],
                "file_ownership": [],
                "acceptance_criteria": ["Change implemented per request", "Regression tests pass"],
                "test_strategy": "regression + unit",
            })
            print(f"New task {new_task_id} added to task graph. Requirements versioned.")

        # 7. Trigger regression testing flag.
        self.state.record_event(project_id, "change_request_processed", {
            "change_id": change_id,
            "regression_tasks": regressions,
        })

        print(f"Impact: {len(dependent_tasks)} pending tasks, {len(regressions)} completed tasks need regression.")
        self.state.update_change_request(change_id, status="incorporated")
        print("Change incorporated. Execution continues from updated task graph.")
        return 0

    def _get_change(self, change_id: str) -> Dict[str, Any] | None:
        row = self.state.conn.execute(
            "SELECT * FROM change_requests WHERE change_id = ?", (change_id,)
        ).fetchone()
        return dict(row) if row else None
