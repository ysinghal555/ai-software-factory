"""SQLite-backed persistent state for the AI Software Factory.

Provides transactional project/task/phase/event state. All writes go through a
single connection with commit boundaries so the orchestrator can recover and
resume interrupted workflows safely.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FactoryState:
    """Thread-unsafe but process-safe SQLite state store for one factory."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id    TEXT PRIMARY KEY,
                name          TEXT NOT NULL,
                problem_statement TEXT NOT NULL,
                status        TEXT NOT NULL DEFAULT 'intake',
                current_phase TEXT NOT NULL DEFAULT 'intake',
                repo_path     TEXT,
                workspace_path TEXT,
                created_at    TEXT NOT NULL,
                updated_at    TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS phases (
                project_id    TEXT NOT NULL,
                phase         TEXT NOT NULL,
                status        TEXT NOT NULL DEFAULT 'pending',
                started_at    TEXT,
                completed_at  TEXT,
                evidence      TEXT,
                PRIMARY KEY (project_id, phase),
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS tasks (
                task_id           TEXT PRIMARY KEY,
                project_id        TEXT NOT NULL,
                requirement_id    TEXT,
                description       TEXT NOT NULL,
                agent             TEXT NOT NULL,
                execution_mode    TEXT NOT NULL DEFAULT 'simulated',
                dependencies      TEXT DEFAULT '[]',  -- JSON list of task_ids
                file_ownership    TEXT DEFAULT '[]',  -- JSON list of file paths
                acceptance_criteria TEXT DEFAULT '[]',-- JSON list
                test_strategy     TEXT,
                status            TEXT NOT NULL DEFAULT 'pending',
                result            TEXT,               -- 'complete'/'rejected'/'rework'
                evidence          TEXT,
                started_at        TEXT,
                completed_at      TEXT,
                attempts          INTEGER DEFAULT 0,
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS events (
                event_id   TEXT PRIMARY KEY,
                project_id TEXT,
                timestamp  TEXT NOT NULL,
                type       TEXT NOT NULL,
                data       TEXT,  -- JSON
                acknowledged INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS change_requests (
                change_id          TEXT PRIMARY KEY,
                project_id         TEXT NOT NULL,
                description        TEXT NOT NULL,
                status             TEXT NOT NULL DEFAULT 'received',
                affected_requirements TEXT DEFAULT '[]',
                affected_components TEXT DEFAULT '[]',
                affected_files     TEXT DEFAULT '[]',
                impact             TEXT,
                created_at         TEXT NOT NULL,
                resolved_at        TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS quality_gate_results (
                project_id TEXT NOT NULL,
                phase      TEXT NOT NULL,
                gate       TEXT NOT NULL,
                passed     INTEGER NOT NULL DEFAULT 0,
                evidence   TEXT,
                checked_at TEXT NOT NULL,
                PRIMARY KEY (project_id, phase, gate),
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS test_results (
                result_id   TEXT PRIMARY KEY,
                project_id  TEXT NOT NULL,
                task_id     TEXT,
                suite       TEXT NOT NULL,
                passed      INTEGER NOT NULL DEFAULT 0,
                failed      INTEGER NOT NULL DEFAULT 0,
                output      TEXT,
                ran_at      TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS defects (
                defect_id    TEXT PRIMARY KEY,
                project_id   TEXT NOT NULL,
                task_id      TEXT,
                title        TEXT NOT NULL,
                severity     TEXT NOT NULL,
                status       TEXT NOT NULL DEFAULT 'open',
                root_cause   TEXT,
                created_at   TEXT NOT NULL,
                resolved_at  TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS interventions (
                intervention_id TEXT PRIMARY KEY,
                project_id      TEXT NOT NULL,
                timestamp       TEXT NOT NULL,
                reason          TEXT NOT NULL,
                blocking_task   TEXT,
                question        TEXT,
                response        TEXT,
                decision        TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
            );

            CREATE TABLE IF NOT EXISTS reviews (
                review_id   TEXT PRIMARY KEY,
                project_id  TEXT NOT NULL,
                task_id     TEXT,              -- NULL = whole-project review
                decision    TEXT NOT NULL,     -- ACCEPT / REJECT / REWORK
                notes       TEXT,
                reviewer    TEXT,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS git_commits (
                sha         TEXT NOT NULL,
                project_id  TEXT NOT NULL,
                task_id     TEXT,
                message     TEXT NOT NULL,
                files       TEXT DEFAULT '[]',
                pushed      INTEGER NOT NULL DEFAULT 0,
                created_at  TEXT NOT NULL,
                PRIMARY KEY (project_id, sha)
            );
            """
        )
        self.conn.commit()
        # Migration: add execution_mode column to existing tasks tables.
        self._migrate_tasks_execution_mode()
        self._migrate_columns()

    def _column_exists(self, table: str, column: str) -> bool:
        # Table name is an internal controlled identifier, not user input.
        row = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(r[1] == column for r in row)

    def _migrate_tasks_execution_mode(self) -> None:
        if not self._column_exists("tasks", "execution_mode"):
            self.conn.execute(
                "ALTER TABLE tasks ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'simulated'"
            )
            self.conn.commit()

    _EXTRA_COLUMNS = {
        "projects": {
            "slug": "TEXT",
            "description": "TEXT",
            "repo_url": "TEXT",
            "current_activity": "TEXT",
            "last_activity_at": "TEXT",
            "run_status": "TEXT DEFAULT 'working'",
            "floor_pipeline_sent": "INTEGER DEFAULT 0",
            "floor_done_sent": "INTEGER DEFAULT 0",
            "floor_endpoint": "TEXT",
            "in_place": "INTEGER DEFAULT 0",
            "usage_baseline": "TEXT",
            "usage_stream": "TEXT",
            "usage_last": "TEXT",
            "usage_last_v2": "TEXT",  # normalized names; replaces usage_last (polluted by dir-wide stats)
            "model": "TEXT",
            "is_ui": "INTEGER",
            "name_attempts": "INTEGER DEFAULT 0",
            "validation_attempts": "INTEGER DEFAULT 0",
        },
        "tasks": {
            "review_cycles": "INTEGER DEFAULT 0",
            "commit_sha": "TEXT",
        },
        "test_results": {
            "kind": "TEXT",
            "command": "TEXT",
            "exit_code": "INTEGER",
            "log_path": "TEXT",
        },
        "defects": {
            "fix_attempts": "INTEGER DEFAULT 0",
            "source": "TEXT",
        },
    }

    def _migrate_columns(self) -> None:
        for table, cols in self._EXTRA_COLUMNS.items():
            for col, ddl in cols.items():
                if not self._column_exists(table, col):
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        self.conn.commit()

    # ---- projects ----

    def create_project(
        self,
        project_id: str,
        name: str,
        problem_statement: str,
        workspace_path: str,
        repo_path: Optional[str] = None,
    ) -> None:
        now = _now_iso()
        self.conn.execute(
            """
            INSERT INTO projects
              (project_id, name, problem_statement, status, current_phase,
               repo_path, workspace_path, created_at, updated_at)
            VALUES (?, ?, ?, 'intake', 'intake', ?, ?, ?, ?)
            """,
            (project_id, name, problem_statement, repo_path, workspace_path,
             now, now),
        )
        # Initialize all lifecycle phases as pending.
        phases = [
            "intake", "discovery", "analysis", "challenge", "architecture",
            "planning", "implementation", "review", "qa", "security_performance",
            "validation", "delivery",
        ]
        for ph in phases:
            self.conn.execute(
                "INSERT OR IGNORE INTO phases (project_id, phase, status) VALUES (?, ?, 'pending')",
                (project_id, ph),
            )
        self.conn.commit()

    def get_project(self, project_id: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM projects WHERE project_id = ?", (project_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> List[dict]:
        rows = self.conn.execute(
            "SELECT * FROM projects ORDER BY updated_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def update_project(
        self,
        project_id: str,
        status: Optional[str] = None,
        current_phase: Optional[str] = None,
        _allow_delivery: bool = False,
        **kwargs: Any,
    ) -> None:
        """Update project fields.

        `status='delivered'` is refused unless `_allow_delivery=True`. Only the
        delivery gate (`cli.py deliver`, after `delivery_readiness()` passes)
        sets that flag, so no other code path can mark a project delivered.
        """
        if status == "delivered" and not _allow_delivery:
            raise PermissionError(
                "status='delivered' can only be set by the delivery gate "
                "(python factory/core/cli.py deliver)")
        fields = []
        params: List[Any] = []
        if status is not None:
            fields.append("status = ?"); params.append(status)
        if current_phase is not None:
            fields.append("current_phase = ?"); params.append(current_phase)
        for k, v in kwargs.items():
            fields.append(f"{k} = ?"); params.append(v)
        fields.append("updated_at = ?"); params.append(_now_iso())
        params.append(project_id)
        self.conn.execute(
            f"UPDATE projects SET {', '.join(fields)} WHERE project_id = ?",
            params,
        )
        self.conn.commit()

    # ---- phases ----

    def set_phase(self, project_id: str, phase: str, status: str,
                  evidence: Optional[str] = None) -> None:
        now = _now_iso()
        if status == "in_progress":
            self.conn.execute(
                "UPDATE phases SET status = 'in_progress', started_at = ? WHERE project_id = ? AND phase = ?",
                (now, project_id, phase),
            )
        elif status in ("completed", "failed", "blocked"):
            self.conn.execute(
                "UPDATE phases SET status = ?, completed_at = ?, evidence = ? WHERE project_id = ? AND phase = ?",
                (status, now, evidence, project_id, phase),
            )
        else:
            self.conn.execute(
                "UPDATE phases SET status = ? WHERE project_id = ? AND phase = ?",
                (status, project_id, phase),
            )
        self.conn.commit()
        # Update project current_phase to the phase we just advanced.
        if status == "in_progress":
            self.update_project(project_id, current_phase=phase)

    def get_phase(self, project_id: str, phase: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM phases WHERE project_id = ? AND phase = ?",
            (project_id, phase),
        ).fetchone()
        return dict(row) if row else None

    # ---- lifecycle invariants ----

    PHASE_ORDER = [
        "intake", "discovery", "analysis", "challenge", "architecture",
        "planning", "implementation", "review", "qa", "security_performance",
        "validation", "delivery",
    ]

    # phase -> set of phases that must be 'completed' before this phase can complete
    PHASE_PREREQUISITES = {
        "intake": set(),
        "discovery": {"intake"},
        "analysis": {"discovery"},
        "challenge": {"analysis"},
        "architecture": {"challenge"},
        "planning": {"architecture"},
        "implementation": {"planning"},
        "review": {"implementation"},
        "qa": {"review"},
        "security_performance": {"qa"},
        "validation": {"security_performance"},
        "delivery": {"validation"},
    }

    def validate_lifecycle_invariants(self, project_id: str) -> list[dict]:
        """Return a list of lifecycle invariant violations for a project.

        Each violation is a dict with keys: rule, phase, status, detail.
        An empty list means the lifecycle is consistent.
        """
        violations: list[dict] = []
        phases = {}
        for row in self.conn.execute(
            "SELECT phase, status FROM phases WHERE project_id = ?",
            (project_id,),
        ):
            phases[row["phase"]] = row["status"]

        project = self.get_project(project_id)
        if not project:
            violations.append({
                "rule": "project_exists",
                "phase": None,
                "status": None,
                "detail": f"project {project_id} not found",
            })
            return violations

        # Rule 1: Phase ordering — a phase cannot be completed unless all its
        # prerequisites are completed.
        for phase in self.PHASE_ORDER:
            pstatus = phases.get(phase)
            if pstatus == "completed":
                for prereq in self.PHASE_PREREQUISITES[phase]:
                    if phases.get(prereq) != "completed":
                        violations.append({
                            "rule": "phase_prerequisite",
                            "phase": phase,
                            "status": pstatus,
                            "detail": (
                                f"phase '{phase}' completed but prerequisite "
                                f"'{prereq}' is {phases.get(prereq) or 'not started'}"
                            ),
                        })

        # Rule 2: No phase should be completed out of order — if a later phase
        # is in_progress/completed, all earlier phases must be completed.
        completed_phases = {p for p, s in phases.items() if s == "completed"}
        for phase in self.PHASE_ORDER:
            pstatus = phases.get(phase)
            if pstatus in ("in_progress", "completed", "failed", "blocked"):
                for earlier in self.PHASE_ORDER:
                    if earlier == phase:
                        break
                    if phases.get(earlier) != "completed":
                        violations.append({
                            "rule": "phase_ordering",
                            "phase": phase,
                            "status": pstatus,
                            "detail": (
                                f"phase '{phase}' is {pstatus} but earlier "
                                f"phase '{earlier}' is {phases.get(earlier) or 'not started'}"
                            ),
                        })
                        break  # one violation per phase is enough

        # Rule 3: current_phase must be consistent with completed phases.
        # It must be either the last completed phase, or the phase immediately
        # after the last completed phase (in_progress), or the failed/blocked phase.
        last_completed = None
        for phase in self.PHASE_ORDER:
            if phases.get(phase) == "completed":
                last_completed = phase
        current = project.get("current_phase")
        if last_completed is None:
            if current != "intake":
                violations.append({
                    "rule": "current_phase_consistency",
                    "phase": current,
                    "status": project.get("status"),
                    "detail": (
                        f"no phases completed but current_phase is '{current}', "
                        f"expected 'intake'"
                    ),
                })
        else:
            idx = self.PHASE_ORDER.index(last_completed)
            allowed = {last_completed}
            if idx + 1 < len(self.PHASE_ORDER):
                allowed.add(self.PHASE_ORDER[idx + 1])
            if current not in allowed:
                violations.append({
                    "rule": "current_phase_consistency",
                    "phase": current,
                    "status": project.get("status"),
                    "detail": (
                        f"current_phase '{current}' inconsistent with last "
                        f"completed phase '{last_completed}' (allowed: {sorted(allowed)})"
                    ),
                })

        # Rule 4: A project cannot be 'delivered' unless ALL phases are completed
        # and current_phase is 'delivery'.
        if project.get("status") == "delivered":
            all_completed = all(
                phases.get(p) == "completed" for p in self.PHASE_ORDER
            )
            if not all_completed:
                incomplete = [p for p in self.PHASE_ORDER
                              if phases.get(p) != "completed"]
                violations.append({
                    "rule": "delivery_requires_all_phases",
                    "phase": "delivery",
                    "status": project.get("status"),
                    "detail": (
                        f"project status 'delivered' but incomplete phases: {incomplete}"
                    ),
                })
            if current != "delivery":
                violations.append({
                    "rule": "delivery_current_phase",
                    "phase": "delivery",
                    "status": project.get("status"),
                    "detail": (
                        f"project status 'delivered' but current_phase is '{current}', "
                        f"expected 'delivery'"
                    ),
                })

        # Rule 5: status must not be ahead of phase progress.
        status = project.get("status")
        if status == "delivered" and last_completed != "delivery":
            violations.append({
                "rule": "status_phase_mismatch",
                "phase": current,
                "status": status,
                "detail": (
                    f"status 'delivered' but last completed phase is "
                    f"'{last_completed}', expected 'delivery'"
                ),
            })

        return violations

    def lifecycle_is_consistent(self, project_id: str) -> bool:
        return len(self.validate_lifecycle_invariants(project_id)) == 0

    # ---- tasks ----

    def create_task(self, task: dict) -> None:
        self.conn.execute(
            """
            INSERT INTO tasks
              (task_id, project_id, requirement_id, description, agent,
               execution_mode, dependencies, file_ownership, acceptance_criteria,
               test_strategy, status, result, evidence, started_at, completed_at, attempts)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL, NULL, 0)
            """,
            (
                task["task_id"], task["project_id"], task.get("requirement_id"),
                task["description"], task["agent"],
                task.get("execution_mode", "simulated"),
                json.dumps(task.get("dependencies", [])),
                json.dumps(task.get("file_ownership", [])),
                json.dumps(task.get("acceptance_criteria", [])),
                task.get("test_strategy"),
            ),
        )
        self.conn.commit()

    def get_task(self, task_id: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        for k in ("dependencies", "file_ownership", "acceptance_criteria"):
            try:
                d[k] = json.loads(d[k] or "[]")
            except Exception:
                d[k] = []
        return d

    def list_tasks(self, project_id: str) -> List[dict]:
        rows = self.conn.execute(
            "SELECT * FROM tasks WHERE project_id = ? ORDER BY task_id",
            (project_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("dependencies", "file_ownership", "acceptance_criteria"):
                try:
                    d[k] = json.loads(d[k] or "[]")
                except Exception:
                    d[k] = []
            out.append(d)
        return out

    def ready_tasks(self, project_id: str) -> List[dict]:
        """Tasks whose dependencies are all complete and which are pending."""
        tasks = self.list_tasks(project_id)
        statuses = {t["task_id"]: t["status"] for t in tasks}
        ready = []
        for t in tasks:
            if t["status"] != "pending":
                continue
            deps = t.get("dependencies", [])
            if all(statuses.get(d) in ("complete", "deferred") for d in deps):
                ready.append(t)
        return ready

    def complete_task(self, task_id: str, result: str, evidence: Optional[str] = None) -> None:
        now = _now_iso()
        self.conn.execute(
            "UPDATE tasks SET status = 'complete', result = ?, evidence = ?, completed_at = ?, attempts = attempts + 1 WHERE task_id = ?",
            (result, evidence, now, task_id),
        )
        self.conn.commit()

    def fail_task(self, task_id: str, evidence: Optional[str] = None) -> None:
        now = _now_iso()
        self.conn.execute(
            "UPDATE tasks SET status = 'failed', result = 'failed', evidence = ?, completed_at = ?, attempts = attempts + 1 WHERE task_id = ?",
            (evidence, now, task_id),
        )
        self.conn.commit()

    def rework_task(self, task_id: str) -> None:
        """Reset a completed task to pending so it can be re-executed."""
        self.conn.execute(
            "UPDATE tasks SET status = 'pending', result = NULL, completed_at = NULL WHERE task_id = ?",
            (task_id,),
        )
        self.conn.commit()

    # ---- events ----

    def record_event(
        self,
        project_id: Optional[str],
        event_type: str,
        data: Optional[dict] = None,
        event_id: Optional[str] = None,
    ) -> str:
        import uuid
        eid = event_id or f"evt_{uuid.uuid4().hex[:12]}"
        self.conn.execute(
            "INSERT INTO events (event_id, project_id, timestamp, type, data, acknowledged) VALUES (?, ?, ?, ?, ?, 0)",
            (eid, project_id, _now_iso(), event_type, json.dumps(data or {})),
        )
        self.conn.commit()
        return eid

    def list_events(self, project_id: Optional[str] = None, limit: int = 100) -> List[dict]:
        if project_id:
            rows = self.conn.execute(
                "SELECT * FROM events WHERE project_id = ? ORDER BY timestamp DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM events ORDER BY timestamp DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- change requests ----

    def create_change_request(self, project_id: str, change_id: str,
                              description: str) -> None:
        self.conn.execute(
            "INSERT INTO change_requests (change_id, project_id, description, status, created_at) VALUES (?, ?, ?, 'received', ?)",
            (change_id, project_id, description, _now_iso()),
        )
        self.conn.commit()

    def update_change_request(self, change_id: str, **kwargs: Any) -> None:
        fields = []
        params: List[Any] = []
        for k, v in kwargs.items():
            fields.append(f"{k} = ?"); params.append(v)
        params.append(change_id)
        self.conn.execute(
            f"UPDATE change_requests SET {', '.join(fields)} WHERE change_id = ?",
            params,
        )
        self.conn.commit()

    # ---- quality gates ----

    def record_quality_gate(self, project_id: str, phase: str, gate: str,
                            passed: bool, evidence: Optional[str] = None) -> None:
        self.conn.execute(
            """
            INSERT INTO quality_gate_results (project_id, phase, gate, passed, evidence, checked_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id, phase, gate) DO UPDATE SET
              passed = excluded.passed, evidence = excluded.evidence, checked_at = excluded.checked_at
            """,
            (project_id, phase, gate, 1 if passed else 0, evidence, _now_iso()),
        )
        self.conn.commit()

    def get_quality_gate(self, project_id: str, phase: str, gate: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM quality_gate_results WHERE project_id = ? AND phase = ? AND gate = ?",
            (project_id, phase, gate),
        ).fetchone()
        return dict(row) if row else None

    # ---- test results ----

    def record_test_result(self, result_id: str, project_id: str, task_id: Optional[str],
                           suite: str, passed: int, failed: int,
                           output: Optional[str] = None, kind: Optional[str] = None,
                           command: Optional[str] = None, exit_code: Optional[int] = None,
                           log_path: Optional[str] = None) -> None:
        self.conn.execute(
            "INSERT INTO test_results (result_id, project_id, task_id, suite, passed, failed, output, ran_at,"
            " kind, command, exit_code, log_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (result_id, project_id, task_id, suite, passed, failed, output, _now_iso(),
             kind or suite, command, exit_code, log_path),
        )
        self.conn.commit()

    def latest_test_result(self, project_id: str, kind: str,
                           task_id: Optional[str] = None) -> Optional[dict]:
        if task_id:
            row = self.conn.execute(
                "SELECT * FROM test_results WHERE project_id = ? AND kind = ? AND task_id = ?"
                " ORDER BY ran_at DESC, rowid DESC LIMIT 1", (project_id, kind, task_id)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM test_results WHERE project_id = ? AND kind = ?"
                " ORDER BY ran_at DESC, rowid DESC LIMIT 1", (project_id, kind)).fetchone()
        return dict(row) if row else None

    # ---- defects ----

    def create_defect(self, defect_id: str, project_id: str, task_id: Optional[str],
                      title: str, severity: str, root_cause: Optional[str] = None) -> None:
        self.conn.execute(
            "INSERT INTO defects (defect_id, project_id, task_id, title, severity, status, root_cause, created_at) VALUES (?, ?, ?, ?, ?, 'open', ?, ?)",
            (defect_id, project_id, task_id, title, severity, root_cause, _now_iso()),
        )
        self.conn.commit()

    def resolve_defect(self, defect_id: str) -> None:
        self.conn.execute(
            "UPDATE defects SET status = 'resolved', resolved_at = ? WHERE defect_id = ?",
            (_now_iso(), defect_id),
        )
        self.conn.commit()

    # ---- interventions ----

    def record_intervention(self, intervention_id: str, project_id: str,
                            reason: str, blocking_task: Optional[str] = None,
                            question: Optional[str] = None,
                            response: Optional[str] = None,
                            decision: Optional[str] = None) -> None:
        self.conn.execute(
            "INSERT INTO interventions (intervention_id, project_id, timestamp, reason, blocking_task, question, response, decision) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (intervention_id, project_id, _now_iso(), reason, blocking_task,
             question, response, decision),
        )
        self.conn.commit()

    def count_interventions(self, project_id: str) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM interventions WHERE project_id = ?", (project_id,)
        ).fetchone()[0]

    # ---- task lifecycle (pending -> in_progress -> implemented -> complete) ----

    def start_task(self, task_id: str) -> None:
        self.conn.execute(
            "UPDATE tasks SET status = 'in_progress', started_at = COALESCE(started_at, ?) WHERE task_id = ?",
            (_now_iso(), task_id))
        self.conn.commit()

    def mark_implemented(self, task_id: str, evidence: str) -> None:
        self.conn.execute(
            "UPDATE tasks SET status = 'implemented', evidence = ? WHERE task_id = ?",
            (evidence, task_id))
        self.conn.commit()

    def set_task_field(self, task_id: str, **kwargs: Any) -> None:
        fields = ", ".join(f"{k} = ?" for k in kwargs)
        self.conn.execute(f"UPDATE tasks SET {fields} WHERE task_id = ?",
                          [*kwargs.values(), task_id])
        self.conn.commit()

    # ---- reviews ----

    def record_review(self, review_id: str, project_id: str, task_id: Optional[str],
                      decision: str, notes: Optional[str], reviewer: Optional[str]) -> None:
        self.conn.execute(
            "INSERT INTO reviews (review_id, project_id, task_id, decision, notes, reviewer, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (review_id, project_id, task_id, decision, notes, reviewer, _now_iso()))
        self.conn.commit()

    def latest_review(self, project_id: str, task_id: Optional[str]) -> Optional[dict]:
        if task_id is None:
            row = self.conn.execute(
                "SELECT * FROM reviews WHERE project_id = ? AND task_id IS NULL"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1", (project_id,)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM reviews WHERE project_id = ? AND task_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1", (project_id, task_id)).fetchone()
        return dict(row) if row else None

    # ---- git commits ----

    def record_commit(self, project_id: str, sha: str, message: str, files: List[str],
                      task_id: Optional[str] = None, pushed: bool = False) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO git_commits (sha, project_id, task_id, message, files, pushed, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sha, project_id, task_id, message, json.dumps(files), 1 if pushed else 0, _now_iso()))
        self.conn.commit()

    def mark_commits_pushed(self, project_id: str) -> None:
        self.conn.execute("UPDATE git_commits SET pushed = 1 WHERE project_id = ?", (project_id,))
        self.conn.commit()

    def list_commits(self, project_id: str) -> List[dict]:
        rows = self.conn.execute(
            "SELECT * FROM git_commits WHERE project_id = ? ORDER BY created_at", (project_id,)).fetchall()
        return [dict(r) for r in rows]

    # ---- activity (drives the heartbeat 'now' line) ----

    def set_activity(self, project_id: str, text: str, run_status: Optional[str] = None) -> None:
        now = _now_iso()
        if run_status:
            self.conn.execute(
                "UPDATE projects SET current_activity = ?, last_activity_at = ?, run_status = ? WHERE project_id = ?",
                (text[:200], now, run_status, project_id))
        else:
            self.conn.execute(
                "UPDATE projects SET current_activity = ?, last_activity_at = ? WHERE project_id = ?",
                (text[:200], now, project_id))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
