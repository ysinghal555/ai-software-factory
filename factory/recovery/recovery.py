"""Failure recovery.

On agent/task failure: record, preserve completed work, identify failed +
dependent tasks, retry within limit, reassign when necessary, escalate only
when blocked. On process restart: restore latest valid state, verify artifacts,
reconcile active/interrupted tasks, resume safely.
"""

from __future__ import annotations

from typing import Optional

from core.state import FactoryState  # noqa: E402


class Recovery:
    MAX_RETRIES = 3

    def __init__(self, state: FactoryState):
        self.state = state

    def record_failure(self, project_id: str, task_id: str, error: str) -> None:
        self.state.fail_task(task_id, evidence=error)
        self.state.record_event(project_id, "task_failed", {
            "task_id": task_id, "error": error,
        })

    def retryable(self, task_id: str) -> bool:
        task = self.state.get_task(task_id)
        return bool(task and task.get("attempts", 0) < self.MAX_RETRIES)

    def failed_tasks(self, project_id: str):
        return [t for t in self.state.list_tasks(project_id) if t["status"] == "failed"]

    def dependent_pending(self, project_id: str, failed_task_id: str):
        """Pending tasks that depend on a failed task (blocked downstream)."""
        tasks = self.state.list_tasks(project_id)
        blocked = []
        for t in tasks:
            deps = t.get("dependencies", [])
            if failed_task_id in deps and t["status"] == "pending":
                blocked.append(t)
        return blocked

    def reset_for_retry(self, task_id: str) -> None:
        task = self.state.get_task(task_id)
        if task and task["status"] == "failed":
            # Requeue as pending so engine can pick it up.
            self.state.conn.execute(
                "UPDATE tasks SET status = 'pending', result = NULL, completed_at = NULL WHERE task_id = ?",
                (task_id,),
            )
            self.state.conn.commit()

    def reconcile(self, project_id: str) -> dict:
        """Reconcile active + interrupted tasks after a restart."""
        tasks = self.state.list_tasks(project_id)
        report = {
            "project_id": project_id,
            "total": len(tasks),
            "complete": sum(1 for t in tasks if t["status"] == "complete"),
            "failed": sum(1 for t in tasks if t["status"] == "failed"),
            "pending": sum(1 for t in tasks if t["status"] == "pending"),
            "retryable_failed": [],
        }
        for t in tasks:
            if t["status"] == "failed" and self.retryable(t["task_id"]):
                report["retryable_failed"].append(t["task_id"])
        return report
