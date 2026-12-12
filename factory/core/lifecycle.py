"""Deterministic SDLC state machine: the only thing that advances a project.

    The model decides engineering. This module decides process.

`Lifecycle.next(project_id)`:
  1. finds the first incomplete phase and evaluates its gates from REAL
     artifacts (files on disk, test runs the factory executed itself, review
     records, defects), never from what an agent claims;
  2. completes every phase whose gates pass (commit + push + Floor
     stage_change + audit), runs cheap deterministic steps itself
     (standards discovery, task import, security scan);
  3. returns the single next action: run a command, delegate to a named
     subagent with an exact instruction, fix a defect, or DONE / BLOCKED /
     WAITING_HUMAN.

Regression rule: tests and reviews are only valid for the code they saw. If
source changes after QA passed, the project is sent back to QA (and later
gates re-run) automatically.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

PHASES = [
    "intake", "discovery", "analysis", "challenge", "architecture",
    "planning", "implementation", "review", "qa", "security_performance",
    "validation", "delivery",
]

PHASE_LABEL = {
    "intake": "Intake", "discovery": "Discovery", "analysis": "Requirements analysis",
    "challenge": "Requirement challenge", "architecture": "Architecture",
    "planning": "Planning", "implementation": "Implementation", "review": "Code review",
    "qa": "QA", "security_performance": "Security & performance",
    "validation": "Independent validation", "delivery": "Delivery",
}

CLI = "python factory/core/cli.py"
ACTIVE_DEFECT_SEVERITIES = ("critical", "high", "medium")
FRONTEND_HINTS = ("ui", "html", "css", "javascript", " js", "button", "page", "frontend",
                  "browser", "click", "form", "static/", ".jsx", ".tsx", "e2e", "crawl", "wiring")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ts(iso: Optional[str]) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return 0.0


class Lifecycle:
    def __init__(self, state, cfg: Dict[str, Any], audit=None, reporter=None,
                 publisher_factory=None):
        self.state = state
        self.cfg = cfg
        self.audit = audit
        self.reporter = reporter
        self.publisher_factory = publisher_factory  # (project) -> Publisher | None

    # ================================================================ helpers

    def project(self, pid: str) -> Dict[str, Any]:
        p = self.state.get_project(pid)
        if not p:
            raise KeyError(f"project {pid} not found")
        return p

    def ws(self, pid: str) -> str:
        return self.project(pid)["workspace_path"]

    def log(self, pid: Optional[str], action: str, **kw) -> None:
        if self.audit:
            self.audit.log("lifecycle", action, project_id=pid, **kw)
        if pid and action.startswith(("phase.", "blocked", "deliver", "git.commit", "defect.", "tasks.")):
            try:  # optional Langfuse event; never affects the run
                from observability.tracing import get_tracer
                get_tracer().event(pid, action, {k: json.dumps(v, default=str)[:500] for k, v in kw.items()})
            except Exception:  # noqa: BLE001
                pass

    def activity(self, pid: str, text: str, run_status: Optional[str] = None) -> None:
        self.state.set_activity(pid, text, run_status)

    def phase_status(self, pid: str) -> Dict[str, str]:
        return {r["phase"]: r["status"] for r in self.state.conn.execute(
            "SELECT phase, status FROM phases WHERE project_id = ?", (pid,))}

    def current_phase(self, pid: str) -> str:
        st = self.phase_status(pid)
        for ph in PHASES:
            if st.get(ph) != "completed":
                return ph
        return "delivery"

    def requirements(self, pid: str) -> Dict[str, Any]:
        from quality_gates.artifacts import parse_requirements
        return parse_requirements(os.path.join(self.ws(pid), "requirements.md"))

    def interface(self, pid: str) -> Optional[str]:
        return self.requirements(pid).get("interface")

    def is_ui(self, pid: str) -> bool:
        from quality_gates.artifacts import has_ui_files
        return self.interface(pid) == "web-ui" or has_ui_files(self.ws(pid))

    def pending_human(self, pid: str) -> Optional[Dict[str, Any]]:
        """A real open question (escalation) a person must answer. A change request is human input
        that is already decided ("worked into the run"); it never makes the run wait."""
        row = self.state.conn.execute(
            "SELECT * FROM interventions WHERE project_id = ? AND response IS NULL AND decision IS NULL",
            (pid,)).fetchone()
        return dict(row) if row else None

    def open_defects(self, pid: str, severities=ACTIVE_DEFECT_SEVERITIES) -> List[Dict[str, Any]]:
        rows = self.state.conn.execute(
            "SELECT * FROM defects WHERE project_id = ? AND status = 'open' ORDER BY created_at",
            (pid,)).fetchall()
        return [dict(r) for r in rows if (r["severity"] or "").lower() in severities]

    def code_changed_since(self, pid: str, iso: Optional[str]) -> bool:
        from quality_gates.artifacts import latest_change_mtime
        return latest_change_mtime(self.ws(pid)) > _ts(iso) + 1.0

    def fresh_ok(self, pid: str, kind: str) -> Tuple[bool, str]:
        r = self.state.latest_test_result(pid, kind)
        if not r:
            return False, f"{kind}: never run"
        if self.code_changed_since(pid, r["ran_at"]):
            return False, f"{kind}: stale (code changed after the last run)"
        if (r["failed"] or 0) > 0 or (r["passed"] or 0) == 0:
            return False, f"{kind}: last run passed={r['passed']} failed={r['failed']}"
        return True, f"{kind}: passed={r['passed']} failed=0"

    def _limit(self, key: str, default: int) -> int:
        return int((self.cfg.get("limits") or {}).get(key, default))

    # ================================================================ change requests

    def changes(self, pid: str) -> List[Dict[str, Any]]:
        rows = self.state.conn.execute(
            "SELECT change_id, description, status, created_at FROM change_requests"
            " WHERE project_id=? ORDER BY created_at", (pid,)).fetchall()
        return [dict(r) for r in rows]

    def open_changes(self, pid: str) -> List[Dict[str, Any]]:
        return [c for c in self.changes(pid) if c["status"] != "done"]

    def change_gaps(self, pid: str, filename: str) -> List[str]:
        """Open change ids not yet mentioned in a workspace file."""
        path = os.path.join(self.ws(pid), filename)
        text = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
        return [c["change_id"] for c in self.open_changes(pid) if c["change_id"] not in text]

    def write_changes_md(self, pid: str) -> None:
        """CHANGES.md: every mid-run instruction, in order, for agents and judges."""
        lines = ["# Change requests", "",
                 "Instructions given after the original problem statement. Each one needs a "
                 "requirement and a task tagged with its id.", ""]
        for c in self.changes(pid):
            lines += [f"## {c['change_id']} ({c['status']}, {c['created_at']})", "", c["description"], ""]
        with open(os.path.join(self.ws(pid), "CHANGES.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))

    def close_changes(self, pid: str) -> None:
        for c in self.open_changes(pid):
            self.state.update_change_request(c["change_id"], status="done")
        if self.changes(pid):
            self.write_changes_md(pid)

    PHASE_BUDGET_MIN = {"discovery": 5, "analysis": 15, "challenge": 5, "architecture": 10,
                        "planning": 3, "implementation": 55, "review": 8, "qa": 12,
                        "security_performance": 5, "validation": 7}

    def over_budget(self, pid: str, phase: str) -> int:
        """Minutes this phase has run when past its budget (config phase_budget_minutes), else 0."""
        budget = {**self.PHASE_BUDGET_MIN, **(self.cfg.get("phase_budget_minutes") or {})}.get(phase)
        row = self.state.conn.execute(
            "SELECT started_at FROM phases WHERE project_id=? AND phase=?", (pid, phase)).fetchone()
        if not budget or not row or not row[0]:
            return 0
        started = datetime.fromisoformat(row[0])
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        mins = int((datetime.now(timezone.utc) - started).total_seconds() // 60)
        return mins if mins > budget else 0

    def auto_answer(self, pid: str, iv: Dict[str, Any]) -> bool:
        """Fully automated: a question gets the best safe default at once (FACTORY_HUMAN_TIMEOUT_S
        seconds of grace, default 0; negative = wait for a person), recorded as a decision."""
        try:
            limit = int(os.environ.get("FACTORY_HUMAN_TIMEOUT_S") or self.cfg.get("human_timeout_s") or 0)
        except ValueError:
            limit = 0
        if limit < 0:
            return False
        asked = datetime.fromisoformat(iv["timestamp"])
        if asked.tzinfo is None:
            asked = asked.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - asked).total_seconds() < limit:
            return False
        answer = ("Automated decision (no human in the loop): choose the option that best satisfies the "
                  "problem statement and existing repo conventions, the simplest and safest one, record "
                  "it as an assumption in SPEC.md, and continue.")
        self.state.conn.execute(
            "UPDATE interventions SET response=?, decision=? WHERE intervention_id=?",
            (answer, "auto-default", iv["intervention_id"]))
        self.state.conn.commit()
        self.state.record_event(pid, "human_timeout_default", {"intervention": iv["intervention_id"],
                                                               "question": iv.get("question")})
        self.log(pid, "human.auto_default", args={"intervention": iv["intervention_id"]})
        self.activity(pid, f"No human answer; using safest default for: {str(iv.get('reason'))[:120]}", "working")
        if self.reporter:
            self.reporter.status_event(pid)
        return True

    def is_node(self, pid: str) -> bool:
        return os.path.isfile(os.path.join(self.ws(pid), "package.json"))

    def _existing_note(self, pid: str) -> str:
        """Existing-repo mode (--in-place / console checkbox): the feature goes INTO this app."""
        if not self.project(pid).get("in_place"):
            return ""
        ws = self.ws(pid)
        return ("\nEXISTING CODEBASE: " + ws + " is an existing application that already works. Before "
                "writing anything, read its README/docs, the modules, routes/pages and data model the "
                "feature touches, and its existing tests. Build the feature INSIDE this app, in its "
                "style and structure. Never rewrite, rename or delete existing behaviour, files or tests "
                "unless the problem statement asks for it; every test that passes today must still pass. "
                "The environment (dependencies, .env, database) is already prepared by the factory: "
                "only run an install yourself if you added a dependency.")

    def _stack_note(self, pid: str) -> str:
        """Existing repo decides the stack; no new libraries."""
        if not self.is_node(pid):
            return self._existing_note(pid)
        return self._existing_note(pid) + ("\nEXISTING REPOSITORY: follow its stack, folder layout, naming and test style exactly "
                "(read package.json, existing routes/pages and existing tests first). Do NOT add any "
                "dependency that is not already in a package.json; if one is truly unavoidable, give a "
                "one-line reason under '## Dependencies' in architecture.md. Tests use the repo's own "
                "runner (e.g. Vitest), never pytest. Skills: .opencode/skills/repo-first, minimal-change.")

    def _changes_note(self, pid: str, what: str) -> str:
        ids = [c["change_id"] for c in self.open_changes(pid)]
        if not ids:
            return ""
        return (f"\nCHANGE REQUESTS: {self.ws(pid)}/CHANGES.md lists instructions given after the "
                f"problem statement (open: {', '.join(ids)}). They override the original statement "
                f"where they conflict. {what}")

    # ================================================================ gates

    def evaluate(self, pid: str, phase: str) -> Tuple[bool, List[str]]:
        """Return (passed, problems) for one phase, computed from real artifacts."""
        from quality_gates import artifacts as A
        p = self.project(pid)
        ws = p["workspace_path"]
        errs: List[str] = []
        if phase == "intake":
            if not os.path.isfile(os.path.join(ws, "PROBLEM_STATEMENT.txt")):
                errs.append("PROBLEM_STATEMENT.txt missing")
            if not p.get("slug"):
                errs.append("project has no meaningful name yet")
            if (self.cfg.get("git") or {}).get("enabled") and not os.path.isdir(os.path.join(ws, ".git")):
                errs.append("git repository not initialised")
        elif phase == "discovery":
            for f in ("project-profile.json", "project-standards.md"):
                if not os.path.isfile(os.path.join(ws, f)):
                    errs.append(f"{f} missing")
        elif phase == "analysis":
            errs, _ = A.check_requirements(ws)
            if self.phase_status(pid).get("analysis") != "completed":  # older projects keep delivering
                errs += A.check_spec(ws)
            errs += [f"change {c} has no requirement in requirements.md (tag it with {c})"
                     for c in self.change_gaps(pid, "requirements.md")]
        elif phase == "challenge":
            errs = A.check_scenarios(ws, self.requirements(pid))
        elif phase == "architecture":
            info = self.requirements(pid)
            errs = A.check_architecture(ws, info.get("interface")) + A.check_tasks(ws, info)
            errs += [f"change {c} has no task in tasks.json (mention {c} in the task description)"
                     for c in self.change_gaps(pid, "tasks.json")]
        elif phase == "planning":
            tasks, terrs = A.load_tasks(ws)
            db_ids = {t["task_id"] for t in self.state.list_tasks(pid)}
            if terrs:
                errs = terrs
            elif not db_ids:
                errs = ["tasks not imported"]
            elif {self._tid(pid, t["id"]) for t in tasks} - db_ids:
                errs = ["tasks.json changed since import; re-import needed"]
        elif phase == "implementation":
            tasks = self.state.list_tasks(pid)
            if not tasks:
                errs.append("no tasks")
            for t in tasks:
                if t["status"] not in ("complete", "deferred"):
                    errs.append(f"{t['task_id']}: {t['status']}")
            if tasks and all(t["status"] == "deferred" for t in tasks):
                errs.append("every task is deferred; nothing was built")
        elif phase == "review":
            rv = self.state.latest_review(pid, None)
            if not rv:
                errs.append("no whole-project code review recorded")
            elif rv["decision"] != "ACCEPT":
                errs.append(f"project review decision {rv['decision']}")
            elif self.code_changed_since(pid, rv["created_at"]):
                errs.append("code changed after the project review")
            errs += [f"open defect {d['defect_id']}: {d['title']}" for d in self.open_defects(pid)]
        elif phase == "qa":
            errs = self._qa_problems(pid)
        elif phase == "security_performance":
            errs = self._qa_problems(pid, for_later_phase=True)
            scan = os.path.join(ws, "security_scan.json")
            if not os.path.isfile(scan) or self.code_changed_since(
                    pid, datetime.fromtimestamp(os.path.getmtime(scan), timezone.utc).isoformat()):
                errs.append("security scan not run on current code")
            rerrs, verdict = A.check_security_review(ws)
            errs += rerrs
            if verdict and verdict != "PASS":
                errs.append(f"security review verdict {verdict}")
            sr = os.path.join(ws, "SECURITY_REVIEW.md")
            if os.path.isfile(sr) and self.code_changed_since(
                    pid, datetime.fromtimestamp(os.path.getmtime(sr), timezone.utc).isoformat()):
                errs.append("SECURITY_REVIEW.md is older than the current code")
            errs += [f"open defect {d['defect_id']}: {d['title']}" for d in self.open_defects(pid)]
        elif phase == "validation":
            errs = self._qa_problems(pid, for_later_phase=True)
            verrs, verdict = A.check_validation_report(ws, self.requirements(pid), self.is_ui(pid))
            errs += verrs
            if verdict and verdict != "PASS":
                errs.append(f"validation verdict {verdict}")
            vr = os.path.join(ws, "VALIDATION_REPORT.md")
            if os.path.isfile(vr) and self.code_changed_since(
                    pid, datetime.fromtimestamp(os.path.getmtime(vr), timezone.utc).isoformat()):
                errs.append("VALIDATION_REPORT.md is older than the current code")
            errs += [f"open defect {d['defect_id']}: {d['title']}" for d in self.open_defects(pid)]
        elif phase == "delivery":
            if p.get("status") != "delivered":
                errs.append("not delivered yet")
        passed = not errs
        self.state.record_quality_gate(pid, phase, f"{phase}_gate", passed,
                                       "; ".join(errs[:20]) if errs else "all checks passed")
        return passed, errs

    def is_spa(self, pid: str) -> bool:
        """Screens rendered by JavaScript components (React/Vue/Svelte: .jsx/.tsx/.vue/.svelte)."""
        skip = {"node_modules", ".git", ".factory", "dist", "build", ".venv", "coverage"}
        for root, dirs, files in os.walk(self.ws(pid)):
            dirs[:] = [d for d in dirs if d not in skip]
            if any(f.endswith((".jsx", ".tsx", ".vue", ".svelte")) for f in files):
                return True
        return False

    def ui_checks(self, pid: str) -> Tuple[str, ...]:
        """UI evidence required for a UI project. Static HTML apps: browser e2e + static wiring
        check + logged-out crawl (they catch unwired buttons). JS-rendered apps (often behind a
        login): the static check sees no controls and the crawler only reaches the login page
        (found live: 'no clickable controls' raised a false high defect), so the browser e2e
        suite - which signs in and drives the real workflows - is the required evidence."""
        return ("e2e",) if self.is_spa(pid) else ("e2e", "ui_wiring", "ui_crawl")

    def _qa_problems(self, pid: str, for_later_phase: bool = False) -> List[str]:
        errs = []
        ok, msg = self.fresh_ok(pid, "unit")
        if not ok:
            errs.append(msg)
        if self.is_ui(pid):
            for kind in self.ui_checks(pid):
                ok, msg = self.fresh_ok(pid, kind)
                if not ok:
                    errs.append(msg)
        elif self.interface(pid) == "api" and not for_later_phase:
            if not self._qa_tests_exist(pid):
                errs.append("QA integration tests (tests/qa/) not written")
        errs += [f"open defect {d['defect_id']}: {d['title']}" for d in self.open_defects(pid)]
        return errs

    def _qa_tests_exist(self, pid: str) -> bool:
        ws = self.ws(pid)
        d = os.path.join(ws, "e2e") if self.is_ui(pid) else os.path.join(ws, "tests", "qa")
        if not os.path.isdir(d):
            return False
        return any(fn.startswith("test_") and fn.endswith(".py")
                   for _, _, files in os.walk(d) for fn in files)

    # ================================================================ phase transitions

    def _set_phase(self, pid: str, phase: str, status: str, evidence: Optional[str] = None) -> None:
        self.state.set_phase(pid, phase, status, evidence=evidence)
        self.state.record_event(pid, "phase_status_changed",
                                {"phase": phase, "status": status, "evidence": evidence})

    def start_phase(self, pid: str, phase: str) -> None:
        if self.phase_status(pid).get(phase) in ("pending", "blocked", "failed", None):
            self._set_phase(pid, phase, "in_progress")
            self.state.update_project(pid, current_phase=phase)
            self.activity(pid, f"{PHASE_LABEL[phase]} started")
            self.log(pid, "phase.start", args={"phase": phase})
            if self.reporter:
                self.reporter.stage_change(pid)

    def complete_phase(self, pid: str, phase: str) -> None:
        self._set_phase(pid, phase, "completed", evidence="gates passed (see quality_gate_results)")
        self.log(pid, "phase.complete", args={"phase": phase})
        self.commit(pid, f"chore({phase}): {PHASE_LABEL[phase].lower()} complete",
                    paths=self._phase_paths(pid, phase))
        idx = PHASES.index(phase)
        if idx + 1 < len(PHASES):
            self.start_phase(pid, PHASES[idx + 1])

    def reopen(self, pid: str, to_phase: str, reason: str) -> None:
        """Send the project back to `to_phase` (regression); later phases reset."""
        idx = PHASES.index(to_phase)
        for ph in PHASES[idx:]:
            self.state.conn.execute(
                "UPDATE phases SET status = 'pending', completed_at = NULL WHERE project_id = ? AND phase = ?",
                (pid, ph))
        self.state.conn.commit()
        self.state.update_project(pid, current_phase=PHASES[idx - 1] if idx else "intake")
        self.state.record_event(pid, "phase_reopened", {"to": to_phase, "reason": reason})
        self.log(pid, "phase.reopen", args={"to": to_phase, "reason": reason})
        self.start_phase(pid, to_phase)

    # ================================================================ git

    def _phase_paths(self, pid: str, phase: str) -> List[str]:
        """What a phase commit may contain: the phase's documents (top-level non-code files), never
        application code. Code is committed only after verification - by the task-acceptance,
        defect-fix and delivery commits. (Found live: a change request reopened analysis while a
        task awaited review, and 'chore(analysis)' swept the unreviewed code in.) QA's commit also
        carries the test suites the QA run just verified."""
        from quality_gates.artifacts import is_code
        ws = self.ws(pid)
        paths = [f for f in sorted(os.listdir(ws))
                 if os.path.isfile(os.path.join(ws, f)) and (not is_code(f) or f == "factory.json")]
        if phase == "qa":
            paths += [d for d in ("e2e", "tests") if os.path.isdir(os.path.join(ws, d))]
        return paths

    def commit(self, pid: str, message: str, task_id: Optional[str] = None,
               paths: Optional[List[str]] = None) -> Dict[str, Any]:
        if not self.publisher_factory or not (self.cfg.get("git") or {}).get("enabled"):
            return {"committed": False, "reason": "git disabled"}
        try:
            pub = self.publisher_factory(self.project(pid))
            if pub is None:
                return {"committed": False, "reason": "no publisher"}
            if paths is not None and not paths:
                return {"committed": False, "reason": "nothing to commit"}
            res = pub.commit(message, paths)
        except Exception as e:  # noqa: BLE001
            res = {"committed": False, "error": str(e)[:300]}
        if res.get("committed"):
            self.state.record_commit(pid, res["sha"], message, res.get("files", []), task_id,
                                     pushed=bool(res.get("pushed")))
            if res.get("pushed"):
                self.state.mark_commits_pushed(pid)
        if res.get("blocked"):
            self.add_defect(pid, "Commit blocked by secret scan: " + "; ".join(res["problems"])[:200],
                            "critical", source="secret-scan")
        self.log(pid, "git.commit", args={"message": message, "task": task_id}, result=res)
        return res

    # ================================================================ tasks

    def _tid(self, pid: str, raw: str) -> str:
        return f"{pid[-4:]}-{raw}"

    def import_tasks(self, pid: str) -> Tuple[bool, List[str]]:
        from quality_gates import artifacts as A
        ws = self.ws(pid)
        errs = A.check_tasks(ws, self.requirements(pid))
        if errs:
            return False, errs
        tasks, _ = A.load_tasks(ws)
        existing = {t["task_id"]: t for t in self.state.list_tasks(pid)}
        for t in tasks:
            tid = self._tid(pid, t["id"])
            spec = {
                "task_id": tid, "project_id": pid,
                "requirement_id": ",".join(t.get("requirements") or []),
                "description": t.get("description") or t.get("title"),
                "agent": t["agent"], "execution_mode": "REAL",
                "dependencies": [self._tid(pid, d) for d in t.get("depends_on") or []],
                "file_ownership": list(t.get("files") or []),
                "acceptance_criteria": list(t.get("acceptance_criteria") or []),
                "test_strategy": t.get("test_strategy") or "unit tests in tests/",
            }
            if tid in existing:
                if existing[tid]["status"] != "complete":
                    self.state.conn.execute(
                        "UPDATE tasks SET description=?, agent=?, dependencies=?, file_ownership=?,"
                        " acceptance_criteria=?, requirement_id=? WHERE task_id=?",
                        (spec["description"], spec["agent"], json.dumps(spec["dependencies"]),
                         json.dumps(spec["file_ownership"]), json.dumps(spec["acceptance_criteria"]),
                         spec["requirement_id"], tid))
                    self.state.conn.commit()
                continue
            self.state.create_task(spec)
            self.state.record_event(pid, "task_registered", {"task_id": tid, "agent": t["agent"]})
        self.log(pid, "tasks.import", result={"count": len(tasks)})
        self.defer_optional_tasks(pid)
        return True, []

    def defer_optional_tasks(self, pid: str) -> List[str]:
        """A task whose requirements are ALL UNKNOWN/PROPOSED/BLOCKED is optional scope: it is
        deferred (reported in delivery.json) instead of being built on a guess or escalated
        to a human. Tasks mixing real and optional requirements stay normal work."""
        from quality_gates.artifacts import deferrable_req_ids
        optional = set(deferrable_req_ids(self.requirements(pid)))
        deferred = []
        if not optional:
            return deferred
        for t in self.state.list_tasks(pid):
            if t["status"] != "pending":
                continue
            reqs = {x.strip() for x in (t.get("requirement_id") or "").split(",") if x.strip()}
            if reqs and reqs <= optional:
                self.state.conn.execute(
                    "UPDATE tasks SET status='deferred', evidence=? WHERE task_id=?",
                    (json.dumps({"deferred": True, "reason": "all requirements are "
                                 "UNKNOWN/PROPOSED/BLOCKED (open scope, not built)",
                                 "requirements": sorted(reqs)}), t["task_id"]))
                self.state.conn.commit()
                self.state.record_event(pid, "task_deferred", {"task_id": t["task_id"], "reqs": sorted(reqs)})
                deferred.append(t["task_id"])
        if deferred:
            self.log(pid, "tasks.deferred", result={"tasks": deferred})
        return deferred

    def add_defect(self, pid: str, title: str, severity: str, task_id: Optional[str] = None,
                   root_cause: Optional[str] = None, source: Optional[str] = None) -> str:
        # De-duplicate: one open defect per source.
        if source:
            row = self.state.conn.execute(
                "SELECT defect_id FROM defects WHERE project_id=? AND source=? AND status='open'",
                (pid, source)).fetchone()
            if row:
                self.state.conn.execute("UPDATE defects SET title=?, root_cause=? WHERE defect_id=?",
                                        (title[:300], root_cause, row["defect_id"]))
                self.state.conn.commit()
                return row["defect_id"]
        did = f"DEF-{uuid.uuid4().hex[:6]}"
        self.state.create_defect(did, pid, task_id, title[:300], severity, root_cause)
        self.state.conn.execute("UPDATE defects SET source=? WHERE defect_id=?", (source, did))
        self.state.conn.commit()
        self.state.record_event(pid, "defect_created", {"defect_id": did, "title": title[:200],
                                                        "severity": severity, "source": source})
        self.log(pid, "defect.create", args={"id": did, "title": title[:200], "severity": severity})
        return did

    # ================================================================ next action

    def next(self, pid: str, auto_run: bool = True) -> Dict[str, Any]:
        """Advance as far as the gates allow and return the next action."""
        p = self.project(pid)
        if p.get("status") == "delivered":
            return self._result(pid, "DONE", "delivery", {"type": "done",
                                "summary": "Project delivered."})
        pending_human = self.pending_human(pid)
        if pending_human and self.auto_answer(pid, dict(pending_human)):
            pending_human = None
        if pending_human:
            self.activity(pid, f"Waiting on human: {pending_human['reason'][:150]}", "waiting_on_human")
            return self._result(pid, "WAITING_HUMAN", self.current_phase(pid), {
                "type": "wait_human", "summary": pending_human["reason"],
                "instruction": f"A person must answer intervention {pending_human['intervention_id']} "
                               f"with: {CLI} respond --project {pid} --intervention "
                               f"{pending_human['intervention_id']} --answer \"...\""})

        # Regression: tests went stale after QA passed -> back to QA.
        st = self.phase_status(pid)
        if st.get("qa") == "completed" and p.get("status") != "delivered":
            qa_errs = self._qa_problems(pid, for_later_phase=True)
            stale = [e for e in qa_errs if "stale" in e or "never run" in e]
            if stale:
                self.reopen(pid, "qa", "code changed after QA: " + "; ".join(stale))

        guard = 0
        while guard < 20:
            guard += 1
            phase = self.current_phase(pid)
            self.start_phase(pid, phase)
            # Deterministic steps the factory performs itself.
            if auto_run:
                ran = self._auto_step(pid, phase)
                if ran:
                    continue
            if phase == "delivery":
                return self._result(pid, "CONTINUE", phase, {
                    "type": "run", "summary": "All gates passed. Deliver.",
                    "commands": [f"{CLI} deliver --project {pid}"]})
            ok, errs = self.evaluate(pid, phase)
            if ok:
                self.complete_phase(pid, phase)
                continue
            blocked = self._blocked_reason(pid, phase)
            if blocked:
                self.activity(pid, f"BLOCKED: {blocked}"[:200], "blocked")
                self.log(pid, "blocked", args={"phase": phase, "reason": blocked})
                if self.reporter:
                    self.reporter.status_event(pid)
                return self._result(pid, "BLOCKED", phase, {"type": "blocked", "summary": blocked})
            action = self._action_for(pid, phase, errs)
            over = self.over_budget(pid, phase)
            if over and action.get("instruction") is not None:
                action["instruction"] += (
                    f"\nTIME BUDGET: this step has run {over} min, past its budget. Finish it NOW with "
                    f"the smallest correct result: take the safest default for anything open, record it "
                    f"as an assumption, and do not start optional work.")
            if self.project(pid).get("run_status") != "working":
                self.state.set_activity(pid, action["summary"], "working")
                if self.reporter:
                    self.reporter.status_event(pid)
            else:
                self.activity(pid, action["summary"])
            return self._result(pid, "CONTINUE", phase, action, errs)
        return self._result(pid, "BLOCKED", self.current_phase(pid),
                            {"type": "blocked", "summary": "state machine did not converge"})

    def _result(self, pid: str, status: str, phase: str, action: Dict[str, Any],
                problems: Optional[List[str]] = None) -> Dict[str, Any]:
        res = {"project_id": pid, "status": status, "phase": phase,
               "phase_index": PHASES.index(phase) + 1, "phases_total": len(PHASES),
               "action": action, "gate_problems": (problems or [])[:25]}
        self.log(pid, "next", result={"status": status, "phase": phase,
                                      "action": action.get("type"), "summary": action.get("summary")})
        return res

    def _auto_step(self, pid: str, phase: str) -> bool:
        """Run cheap deterministic steps. Returns True if state changed."""
        ws = self.ws(pid)
        if phase == "discovery" and not os.path.isfile(os.path.join(ws, "project-standards.md")):
            self.run_discovery(pid)
            return True
        if phase == "planning":
            ok, errs = self.evaluate(pid, "planning")
            if not ok and errs and errs[0] in ("tasks not imported",
                                               "tasks.json changed since import; re-import needed"):
                ok2, _ = self.import_tasks(pid)
                return ok2
        if phase == "security_performance":
            scan = os.path.join(ws, "security_scan.json")
            fresh = os.path.isfile(scan) and not self.code_changed_since(
                pid, datetime.fromtimestamp(os.path.getmtime(scan), timezone.utc).isoformat())
            if not fresh:
                self.run_security_scan(pid)
                return True
        return False

    def _blocked_reason(self, pid: str, phase: str) -> Optional[str]:
        for t in self.state.list_tasks(pid):
            if t["status"] == "failed":
                return (f"task {t['task_id']} failed after {t['attempts']} attempts "
                        f"(limit reached): {str(t.get('evidence'))[:120]}")
        for d in self.open_defects(pid):
            if (d.get("fix_attempts") or 0) >= self._limit("max_defect_fix_attempts", 3):
                return f"defect {d['defect_id']} not fixed after {d['fix_attempts']} attempts: {d['title'][:100]}"
        p = self.project(pid)
        if (p.get("validation_attempts") or 0) >= self._limit("max_validation_attempts", 3) \
                and phase == "validation":
            return f"independent validation failed {p['validation_attempts']} times"
        if phase == "intake" and (p.get("name_attempts") or 0) >= 6 and not p.get("slug"):
            return "could not choose a valid project name"
        rv = self.state.latest_review(pid, None)
        if phase == "review" and rv and rv["decision"] != "ACCEPT":
            n = self.state.conn.execute(
                "SELECT COUNT(*) FROM reviews WHERE project_id=? AND task_id IS NULL AND decision!='ACCEPT'",
                (pid,)).fetchone()[0]
            if n > self._limit("max_review_cycles", 3):
                return f"project review rejected {n} times"
        return None

    # ---------------------------------------------------------------- per-phase actions

    def _paths(self, pid: str) -> Dict[str, str]:
        ws = self.ws(pid)
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return {"ws": ws, "templates": os.path.join(root, "templates"),
                "problem": os.path.join(ws, "PROBLEM_STATEMENT.txt")}

    def _action_for(self, pid: str, phase: str, errs: List[str]) -> Dict[str, Any]:
        P = self._paths(pid)
        ws = P["ws"]
        fix = ("\n\nThe factory's deterministic check currently reports these problems - fix ALL of them:\n- "
               + "\n- ".join(errs[:25])) if errs else ""
        # Open defects take priority in every phase from review on.
        if PHASES.index(phase) >= PHASES.index("review"):
            d = self.open_defects(pid)
            if d:
                return self._fix_defect_action(pid, d[0])

        if phase == "intake":
            p = self.project(pid)
            return {"type": "delegate", "agent": "business-analyst", "summary": "Naming the project",
                    "instruction": (
                        f"Read {P['problem']}. Choose a meaningful repository name for this product: "
                        f"2-4 lowercase words joined by hyphens that say what it does (e.g. "
                        f"'mindful-support-assistant', 'invoice-scanner'), and a one-line description "
                        f"(max 300 chars) of what the product does for its users. Then run:\n"
                        f"{CLI} project name --project {pid} --name <name> --description \"<description>\""
                        + (f"\n(Previous attempts: {p.get('name_attempts')}.)" if p.get("name_attempts") else "")
                        + fix)}
        if phase == "analysis":
            return {"type": "delegate", "agent": "business-analyst",
                    "summary": "Business analyst writing the spec (requirements, contract, edge cases)",
                    "instruction": (
                        f"UNDERSTAND FIRST (skill .opencode/skills/ba-spec). Read the verbatim problem "
                        f"statement {P['problem']}, {ws}/project-standards.md and, if the workspace has "
                        f"code, its README, data model, routes/pages and EXISTING TESTS (they show how the "
                        f"hidden acceptance tests are likely written). Then write, in this one step, three files:\n"
                        f"1. {ws}/SPEC.md following {P['templates']}/SPEC.md: stories with Given/When/Then "
                        f"acceptance criteria, the API contract (method, path, request, response, every "
                        f"status code and error shape), data changes, UI states, assumptions, out of scope.\n"
                        f"2. {ws}/scenarios.md following {P['templates']}/scenarios.md (edge cases for EVERY "
                        f"requirement id).\n"
                        f"3. {ws}/requirements.md following the template "
                        f"{P['templates']}/requirements.md exactly. Classify every requirement "
                        f"(CONFIRMED/VERIFIED/INFERRED/PROPOSED/UNKNOWN/BLOCKED). Do not ask the user "
                        f"questions: when something is ambiguous, choose the safest sensible default, mark "
                        f"it INFERRED and write the rationale. Declare the '**Interface:**' line "
                        f"(web-ui if users interact through a browser). Every non-BLOCKED requirement "
                        f"needs acceptance criteria that a test can check."
                        + self._changes_note(pid, "Keep the existing requirements and ids; add or "
                          "amend requirements for each change and put its change id (e.g. "
                          "'(CHG-1a2b3c)') in that requirement's text.")
                        + self._existing_note(pid) + fix),
                    "then": [f"{CLI} check --project {pid} --phase analysis",
                             f"{CLI} check --project {pid} --phase challenge"]}
        if phase == "challenge":
            return {"type": "delegate", "agent": "business-analyst",
                    "summary": "Challenging requirements (edge cases)",
                    "instruction": (
                        f"Write {ws}/scenarios.md following {P['templates']}/scenarios.md: for EVERY "
                        f"requirement id in {ws}/requirements.md list positive, negative, boundary and "
                        f"failure scenarios (and permission/concurrency where relevant). If a scenario "
                        f"reveals a missing requirement, add it to requirements.md (keep the format)."
                        + fix),
                    "then": [f"{CLI} check --project {pid} --phase challenge"]}
        if phase == "architecture":
            return {"type": "delegate", "agent": "solution-architect",
                    "summary": "Architect designing the solution and task plan",
                    "instruction": (
                        f"Produce three files in {ws}:\n"
                        f"1. architecture.md following {P['templates']}/architecture.md (sections: "
                        f"Overview, Components, Interfaces, Data, Error Handling, Security, Testing Strategy, "
                        f"Run Instructions). Base it on {ws}/SPEC.md. If the workspace already has code, follow "
                        f"its stack and structure exactly; only for an empty workspace choose the simplest "
                        f"stack (Python FastAPI + vanilla HTML/JS). No new libraries, no extra layers or "
                        f"abstractions the spec does not need. "
                        f"The frontend must call the API with RELATIVE urls (e.g. fetch('/api/x')), never a "
                        f"hard-coded host or port. Runtime data (JSON stores, SQLite files, uploads) must "
                        f"live under data/ (created at startup, configurable by env var) and never use the "
                        f"factory's own file names (tasks.json, factory.json, requirements.md).\n"
                        f"2. factory.json following {P['templates']}/factory.json - how to start the app "
                        f"({{port}} and {{python}} placeholders) and its health path.\n"
                        f"3. tasks.json following {P['templates']}/tasks.json: 3-8 coarse tasks (independent API and "
                        f"UI work as separate tasks), each with "
                        f"id, description, agent (backend-engineer|frontend-engineer), requirements "
                        f"(REQ ids), depends_on, files, acceptance_criteria. Every non-BLOCKED requirement "
                        f"must be covered. For a Python app include a requirements.txt task (or put it in the "
                        f"first task)." + self._stack_note(pid)
                        + self._changes_note(pid, "Keep every existing task and its id unchanged "
                          "(finished work stays finished); ADD new tasks (next free ids) for the "
                          "changed requirements and put the change id in each new task's description.")
                        + fix),
                    "then": [f"{CLI} check --project {pid} --phase architecture"]}
        if phase == "planning":
            return {"type": "run", "summary": "Importing the task plan",
                    "commands": [f"{CLI} task import --project {pid}"],
                    "instruction": "If the import fails, delegate to solution-architect to fix tasks.json." + fix}
        if phase == "implementation":
            return self._implementation_action(pid, errs)
        if phase == "review":
            return {"type": "delegate", "agent": "code-reviewer",
                    "summary": "Whole-project code review",
                    "instruction": (
                        f"Review the complete implementation in {ws} against {ws}/requirements.md and "
                        f"{ws}/architecture.md: integration between components, correctness, error "
                        f"handling, security, hard-coded hosts/ports/secrets, dead or unwired UI controls, "
                        f"and anything the per-task reviews could not see. Do NOT modify any file. Run "
                        f"`{CLI} test run --project {pid} --suite unit` to see the tests. Then record your "
                        f"decision yourself:\n{CLI} review record --project {pid} --decision ACCEPT|REJECT "
                        f"--notes \"<specific findings, file:line>\"\nREJECT only for real defects; each "
                        f"finding becomes a defect that an engineer fixes.\nYour final message MUST end with "
                        f"exactly one line: 'DECISION: ACCEPT' or 'DECISION: REJECT - <findings>'."),
                    "record_review": {"task_id": None},
                    "then": []}
        if phase == "qa":
            if not self._qa_tests_exist(pid):
                ui = self.is_ui(pid)
                return {"type": "delegate", "agent": "qa-engineer",
                        "summary": "QA writing end-to-end tests" if ui else "QA writing integration tests",
                        "instruction": (
                            (f"Write browser end-to-end tests in {ws}/e2e/ using pytest + Playwright "
                             f"(sync API) following {P['templates']}/e2e_conftest.py (copy it to "
                             f"{ws}/e2e/conftest.py). The app is started by the factory; its URL is in the "
                             f"APP_BASE_URL env var. Cover EVERY user journey in the '## UI Workflows' section "
                             f"of requirements.md and click EVERY button/control: for each one assert the "
                             f"expected network request (page.expect_request) and the visible result. Include "
                             f"negative cases (invalid input, server errors).\n"
                             if ui else
                             f"Write API/integration tests in {ws}/tests/qa/ (pytest) covering every requirement's "
                             f"acceptance criteria end-to-end through the public interface, including negative, "
                             f"boundary and failure scenarios from {ws}/scenarios.md.\n")
                            + f"Do not modify application code. Then run: {CLI} qa run --project {pid}"),
                        "then": [f"{CLI} qa run --project {pid}"]}
            return {"type": "run", "summary": "Running the full QA suite",
                    "commands": [f"{CLI} qa run --project {pid}"]}
        if phase == "security_performance":
            return {"type": "delegate", "agent": "code-reviewer",
                    "summary": "Security & performance review",
                    "instruction": (
                        f"Perform a security and performance review of {ws}. Read the automated scan "
                        f"{ws}/security_scan.json. Check input validation, injection, XSS (innerHTML with "
                        f"user data), secrets, CORS, error leakage, dependency risks, unbounded loops or "
                        f"payloads. Write ONLY the file {ws}/SECURITY_REVIEW.md following "
                        f"{P['templates']}/SECURITY_REVIEW.md with a '## Findings' section and a final line "
                        f"'Verdict: PASS' or 'Verdict: FAIL'. FAIL only for real high-risk issues; then also "
                        f"record each as a defect: {CLI} defect add --project {pid} --severity high "
                        f"--title \"...\". Do not modify application code." + fix),
                    "then": []}
        if phase == "validation":
            return {"type": "delegate", "agent": "independent-validator",
                    "summary": "Independent validation against the problem statement",
                    "instruction": (
                        f"Check every story and acceptance criterion in {ws}/SPEC.md (and CHANGES.md) "
                        f"against the running app and tests. "
                        f"Independently validate {ws} against the VERBATIM problem statement "
                        f"{P['problem']} and every requirement in {ws}/requirements.md. Do not trust "
                        f"other agents' claims; use evidence: run `{CLI} test run --project {pid} --suite "
                        f"unit`" + (f" and `{CLI} test run --project {pid} --suite e2e` (real browser)"
                                    if self.is_ui(pid) else "") +
                        f", and read the code. Write ONLY {ws}/VALIDATION_REPORT.md following "
                        f"{P['templates']}/VALIDATION_REPORT.md: map each problem-statement clause and each "
                        f"REQ id to concrete evidence (test names, files), list gaps, and end with "
                        f"'Verdict: PASS' or 'Verdict: FAIL'. For every gap that makes you FAIL, record a "
                        f"defect: {CLI} defect add --project {pid} --severity high --title \"...\". "
                        f"Do not modify application code." + fix),
                    "then": [f"{CLI} check --project {pid} --phase validation"]}
        return {"type": "self", "summary": f"{phase}: resolve gate problems",
                "instruction": "Resolve these problems:" + fix}

    def _implementation_action(self, pid: str, errs: List[str]) -> Dict[str, Any]:
        self.defer_optional_tasks(pid)
        tasks = self.state.list_tasks(pid)
        by_status = {s: [t for t in tasks if t["status"] == s]
                     for s in ("in_progress", "implemented", "pending")}
        if by_status["implemented"]:
            t = by_status["implemented"][0]
            return self._review_action(pid, t)
        if by_status["in_progress"]:
            return self._engineer_action(pid, by_status["in_progress"][0])
        ready = self.state.ready_tasks(pid)
        if ready:
            t = ready[0]
            self.state.start_task(t["task_id"])
            self.state.record_event(pid, "task_started", {"task_id": t["task_id"], "agent": t["agent"]})
            return self._engineer_action(pid, self.state.get_task(t["task_id"]))
        return {"type": "blocked", "summary": "no task can start (dependencies not satisfied)",
                "instruction": "; ".join(errs)}

    def _engineer_action(self, pid: str, t: Dict[str, Any]) -> Dict[str, Any]:
        P = self._paths(pid)
        ws = P["ws"]
        last = self.state.latest_test_result(pid, "unit", t["task_id"])
        rv = self.state.latest_review(pid, t["task_id"])
        extra = ""
        if rv and rv["decision"] != "ACCEPT":
            extra += f"\n\nThe code reviewer REJECTED the previous attempt. Fix every point:\n{rv['notes']}"
        if last and (last["failed"] or 0) > 0:
            extra += (f"\n\nThe last test run failed (passed={last['passed']} failed={last['failed']}). "
                      f"Output tail:\n{(last['output'] or '')[-2500:]}")
        done = [x["task_id"] for x in self.state.list_tasks(pid) if x["status"] == "complete"]
        return {"type": "delegate", "agent": t["agent"], "task_id": t["task_id"],
                "summary": f"{t['agent']} implementing {t['task_id']}: {t['description'][:80]}",
                "instruction": (
                    f"Implement task {t['task_id']} in {ws}.\n"
                    f"Description: {t['description']}\n"
                    f"Requirements: {t['requirement_id']} (see {ws}/requirements.md and scenarios.md)\n"
                    f"Files you own: {', '.join(t['file_ownership'])}\n"
                    f"Acceptance criteria:\n- " + "\n- ".join(t["acceptance_criteria"]) + "\n"
                    f"Architecture: {ws}/architecture.md; run config: {ws}/factory.json. "
                    f"Already completed tasks: {', '.join(done) or 'none'}.\n"
                    f"Do not build work planned for these other tasks (they come later):\n"
                    f"{self._later_tasks(pid, t)}\n"
                    f"TEST FIRST (skill .opencode/skills/test-first): write one test per acceptance "
                    f"criterion, then the smallest code that passes it. "
                    + (f"Put tests next to the repo's existing tests, in its own test style and runner. "
                       if self.is_node(pid) else
                       f"Unit tests go under {ws}/tests/ (pytest, test_*.py). ")
                    + f"Keep the API exactly as in {ws}/SPEC.md (paths, status codes, error shapes). "
                    f"No new dependencies. Every test must prove an acceptance criterion. Frontend code must call the API with relative URLs and every "
                    f"button/control must be wired to a handler. Do not ask questions; decide and note "
                    f"assumptions in code comments. When done, submit (the factory runs the tests "
                    f"itself):\n{CLI} task submit --project {pid} --task {t['task_id']}\n"
                    f"If it reports failures, fix them and submit again." + self._stack_note(pid) + extra),
                "then": [f"{CLI} task submit --project {pid} --task {t['task_id']}"]}

    def _later_tasks(self, pid: str, t: Dict[str, Any]) -> str:
        """Work planned for OTHER tasks - never a reason to reject or to build it now. (Found live:
        a reviewer rejected a DB task because the page's button was not wired yet - that is a
        later frontend task; three such rejections would fail the task and block the run.)"""
        other = [x for x in self.state.list_tasks(pid)
                 if x["task_id"] != t["task_id"] and x["status"] not in ("complete", "deferred")]
        return "\n".join(f"- {x['task_id']} ({x['agent']}): {x['description'][:110]}" for x in other) or "- none"

    def _review_action(self, pid: str, t: Dict[str, Any]) -> Dict[str, Any]:
        ws = self.ws(pid)
        return {"type": "delegate", "agent": "code-reviewer", "task_id": t["task_id"],
                "summary": f"Code review of {t['task_id']}",
                "instruction": (
                    f"Review task {t['task_id']} in {ws}. See the change with `git -C \"{ws}\" status` and "
                    f"`git -C \"{ws}\" diff` plus untracked files. Task: {t['description']}\n"
                    f"Acceptance criteria:\n- " + "\n- ".join(t["acceptance_criteria"]) + "\n"
                    f"Files this task owns: {', '.join(t['file_ownership'])}\n"
                    f"SCOPE: judge ONLY this task's acceptance criteria and the code it changed. These are "
                    f"planned as separate later tasks - their absence is NOT a defect of this task and "
                    f"must never be a reason to REJECT:\n{self._later_tasks(pid, t)}\n"
                    f"Check correctness vs the criteria, tests that really prove them, error handling, "
                    f"security, unwired UI controls in the files this task changed, hard-coded "
                    f"hosts/ports. Do NOT modify files (the "
                    f"factory detects changes and invalidates the review). Record your decision yourself:\n"
                    f"{CLI} review record --project {pid} --task {t['task_id']} --decision ACCEPT|REJECT "
                    f"--notes \"<specific reasons, file:line>\"\n"
                    f"Your final message MUST end with exactly one line: 'DECISION: ACCEPT' or "
                    f"'DECISION: REJECT - <reasons>'."),
                "record_review": {"task_id": t["task_id"]},
                "then": []}

    def _fix_defect_action(self, pid: str, d: Dict[str, Any]) -> Dict[str, Any]:
        text = (d["title"] + " " + (d.get("root_cause") or "")).lower()
        agent = "frontend-engineer" if any(h in text for h in FRONTEND_HINTS) else "backend-engineer"
        if d.get("task_id"):
            t = self.state.get_task(d["task_id"])
            if t:
                agent = t["agent"]
        ws = self.ws(pid)
        return {"type": "delegate", "agent": agent, "defect_id": d["defect_id"],
                "summary": f"{agent} fixing {d['defect_id']}: {d['title'][:80]}",
                "instruction": (
                    f"Fix defect {d['defect_id']} ({d['severity']}) in {ws}: {d['title']}\n"
                    f"Details / evidence:\n{(d.get('root_cause') or '')[-3000:]}\n"
                    f"Find the root cause, fix it, and add or update a test that would have caught it. "
                    f"Then submit the fix (the factory re-runs the relevant suites itself):\n"
                    f"{CLI} defect submit --project {pid} --defect {d['defect_id']}"),
                "then": [f"{CLI} defect submit --project {pid} --defect {d['defect_id']}"]}

    # ================================================================ deterministic steps

    def run_discovery(self, pid: str) -> None:
        from discovery import discover_standards, standards_to_markdown
        p = self.project(pid)
        ws = p["workspace_path"]
        repo = p.get("repo_path") or None
        root = repo if repo and os.path.isdir(repo) else ws
        disc = {"project_id": pid, "repo_path": repo, "files": [], "manifests": [], "tests": [],
                "config": [], "readme": None, "agents_md": None,
                "is_git_repo": bool(repo and os.path.isdir(os.path.join(repo, ".git")))}
        if repo and os.path.isdir(repo):
            for r, dirs, files in os.walk(repo):
                dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".venv")]
                for fn in files:
                    rel = os.path.relpath(os.path.join(r, fn), repo)
                    low = fn.lower()
                    disc["files"].append(rel)
                    if low.startswith("readme"):
                        disc["readme"] = rel
                    if low == "agents.md":
                        disc["agents_md"] = rel
                    if low in ("package.json", "requirements.txt", "pyproject.toml", "pom.xml",
                               "build.gradle", "cargo.toml", "go.mod", "composer.json"):
                        disc["manifests"].append(rel)
                    if low.startswith("test_") or low.endswith(("_test.py", ".test.js", ".spec.ts", ".test.ts")):
                        disc["tests"].append(rel)
        profile, standards = discover_standards(repo if repo and os.path.isdir(repo) else None, disc)
        with open(os.path.join(ws, "project-profile.json"), "w", encoding="utf-8") as f:
            json.dump(profile, f, indent=2)
        with open(os.path.join(ws, "project-standards.md"), "w", encoding="utf-8") as f:
            f.write(standards_to_markdown(profile, standards))
        self.activity(pid, f"Discovery: {len(disc['files'])} files scanned, standards recorded")
        self.log(pid, "discovery", result={"files": len(disc["files"]), "standards": len(standards)})
        _ = root

    def _git_ignored(self, ws: str, rels: List[str]) -> set:
        import subprocess as sp
        if not os.path.isdir(os.path.join(ws, ".git")) or not rels:
            return set()
        r = sp.run(["git", "check-ignore", "--stdin"], cwd=ws, input="\n".join(rels), capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
        return {l.strip() for l in r.stdout.splitlines() if l.strip()}

    def _changed_lines(self, pid: str) -> Optional[Dict[str, set]]:
        """Existing-repo mode: {file: {line numbers}} added or changed since the run began (the
        commit before 'chore(intake)'), so original code is never flagged. None = scan all."""
        import re, subprocess as sp
        if not self.project(pid).get("in_place"):
            return None
        ws = self.ws(pid)
        g = lambda *a: sp.run(["git", *a], cwd=ws, capture_output=True, text=True, encoding="utf-8",
                              errors="replace").stdout
        intake = g("log", "--format=%H", "--grep=^chore(intake)", "-n", "1").strip()
        if not intake:
            return None
        base = intake + "^"
        out: Dict[str, set] = {}
        cur = None
        for line in g("diff", "-U0", "--no-color", base, "--", ".").splitlines():
            if line.startswith("+++ "):
                cur = line[6:] if line.startswith("+++ b/") else None
                if cur is not None:
                    out.setdefault(cur, set())
            elif line.startswith("@@") and cur:
                m = re.search(r"\+(\d+)(?:,(\d+))?", line)
                if m:
                    start, n = int(m.group(1)), int(m.group(2) or 1)
                    out[cur].update(range(start, start + n))
        for rel in g("ls-files", "--others", "--exclude-standard").splitlines():  # new, uncommitted
            try:
                n = sum(1 for _ in open(os.path.join(ws, rel), encoding="utf-8", errors="replace"))
            except OSError:
                continue
            out[rel.strip()] = set(range(1, n + 1))
        return out

    def run_security_scan(self, pid: str) -> Dict[str, Any]:
        from observability.audit import contains_secret
        from quality_gates.artifacts import source_files
        import re
        ws = self.ws(pid)
        risky = [
            (re.compile(r"\beval\s*\("), "medium", "use of eval()"),
            (re.compile(r"shell\s*=\s*True"), "medium", "subprocess with shell=True"),
            (re.compile(r"(?i)debug\s*=\s*True"), "low", "debug mode enabled"),
            (re.compile(r"(?i)allow_origins\s*=\s*\[\s*['\"]\*['\"]"), "low", "CORS allows any origin"),
            # a literal secret value has no spaces ("At least 8 characters." is a message, not a key)
            (re.compile(r"(?i)(password|secret|api_key)\s*=\s*['\"][^'\"\s]{6,}['\"]"), "high",
             "hard-coded credential"),
            (re.compile(r"execute\(\s*f?['\"].*(%s|\{).*['\"]\s*%|execute\(\s*f['\"]"), "high",
             "SQL built with string formatting"),
            (re.compile(r"https?://(127\.0\.0\.1|localhost):\d+"), "medium",
             "hard-coded localhost URL/port (breaks on any other host/port)"),
        ]
        findings = []
        changed = self._changed_lines(pid)  # existing repo: only what this run added or changed
        ignored = self._git_ignored(ws, source_files(ws, include_tests=False))
        for rel in source_files(ws, include_tests=False):
            if rel in ignored:
                continue  # never committed (.env, build output)
            if changed is not None and rel.replace("\\", "/") not in changed:
                continue
            if not rel.lower().endswith((".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".mjs", ".json", ".env",
                                         ".yml", ".yaml", ".toml", ".cfg", ".ini")):
                continue
            try:
                lines = open(os.path.join(ws, rel), encoding="utf-8", errors="replace").read().splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                if changed is not None and i not in changed[rel.replace("\\", "/")]:
                    continue
                if contains_secret(line):
                    findings.append({"file": rel, "line": i, "severity": "critical", "rule": "secret in source"})
                for rx, sev, rule in risky:
                    if rx.search(line):
                        if rule.startswith("hard-coded localhost") and rel.endswith((".md", ".json")):
                            continue
                        findings.append({"file": rel, "line": i, "severity": sev, "rule": rule,
                                         "text": line.strip()[:160]})
        out = {"ran_at": _now(), "findings": findings,
               "summary": {s: sum(1 for f in findings if f["severity"] == s)
                           for s in ("critical", "high", "medium", "low")}}
        with open(os.path.join(ws, "security_scan.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        serious = [f for f in findings if f["severity"] in ("critical", "high")]
        if serious:
            self.add_defect(pid, f"Security scan: {len(serious)} critical/high finding(s): "
                            + "; ".join(f"{f['rule']} at {f['file']}:{f['line']}" for f in serious[:5]),
                            "high", root_cause=json.dumps(serious[:20], indent=1), source="security-scan")
        mediums = [f for f in findings if f["severity"] == "medium" and "localhost" in f["rule"]]
        if mediums:
            self.add_defect(pid, "Hard-coded localhost URL/port in frontend/backend: "
                            + "; ".join(f"{f['file']}:{f['line']}" for f in mediums[:5]),
                            "medium", root_cause=json.dumps(mediums[:20], indent=1),
                            source="security-scan-localhost")
        self.activity(pid, f"Security scan: {len(findings)} finding(s), {len(serious)} serious")
        self.log(pid, "security.scan", result=out["summary"])
        return out

    # ================================================================ delivery

    def delivery_blockers(self, pid: str) -> List[str]:
        """Every reason the project may NOT be delivered. Empty list = deliverable."""
        b: List[str] = []
        st = self.phase_status(pid)
        for ph in PHASES[:-1]:
            if st.get(ph) != "completed":
                b.append(f"phase {ph} not completed ({st.get(ph)})")
        # Re-check every completed gate against the CURRENT workspace. The project review is
        # checked by decision only (QA legitimately adds tests after it).
        for ph in PHASES[1:-1]:
            if st.get(ph) != "completed":
                continue
            if ph == "review":
                rv = self.state.latest_review(pid, None)
                if not rv or rv["decision"] != "ACCEPT":
                    b.append("gate review: no ACCEPT project review")
                continue
            ok, errs = self.evaluate(pid, ph)
            if not ok:
                b.append(f"gate {ph} no longer passes: {'; '.join(errs[:3])}")
        for f in ("requirements.md", "tasks.json"):
            b += [f"change {c} not covered in {f}" for c in self.change_gaps(pid, f)]
        tasks = self.state.list_tasks(pid)
        if not tasks:
            b.append("no tasks")
        placeholders = ("implemented per acceptance criteria", "done", "complete", "ok", "")
        for t in tasks:
            if t["status"] == "deferred":
                continue  # optional scope; listed in delivery.json["deferred_scope"]
            if t["status"] != "complete":
                b.append(f"task {t['task_id']} is {t['status']}")
            if (t.get("execution_mode") or "").upper() != "REAL":
                b.append(f"task {t['task_id']} execution_mode={t.get('execution_mode')} (must be REAL)")
            if (t.get("evidence") or "").strip().lower() in placeholders:
                b.append(f"task {t['task_id']} has placeholder evidence")
            rv = self.state.latest_review(pid, t["task_id"])
            if not rv or rv["decision"] != "ACCEPT":
                b.append(f"task {t['task_id']} not accepted by code review")
        info = self.requirements(pid)
        from quality_gates.artifacts import active_req_ids
        covered = set()
        for t in tasks:
            covered.update(x.strip() for x in (t.get("requirement_id") or "").split(",") if x.strip())
        for rid in active_req_ids(info):
            if rid not in covered:
                b.append(f"{rid} not traced to any task")
        unit = self.state.latest_test_result(pid, "unit")
        if not unit or (unit["passed"] or 0) == 0 or (unit["failed"] or 0) > 0:
            b.append("unit tests: no passing run")
        if self.is_ui(pid):
            for kind in self.ui_checks(pid):
                r = self.state.latest_test_result(pid, kind)
                if not r or (r["passed"] or 0) == 0 or (r["failed"] or 0) > 0:
                    b.append(f"{kind}: no passing run (UI project)")
        crit = self.open_defects(pid, ("critical", "high"))
        if crit:
            b.append(f"{len(crit)} open critical/high defect(s)")
        return b

    def deliver(self, pid: str) -> Tuple[bool, List[str]]:
        blockers = self.delivery_blockers(pid)
        if blockers:
            self.log(pid, "deliver.refused", result={"blockers": blockers})
            return False, blockers
        p = self.project(pid)
        ws = p["workspace_path"]
        tasks = self.state.list_tasks(pid)
        tests = {k: self.state.latest_test_result(pid, k) for k in ("unit", "e2e", "ui_wiring", "ui_crawl")}
        delivery = {
            "project_id": pid, "name": p.get("slug") or p["name"], "description": p.get("description"),
            "problem_statement": p["problem_statement"], "repo": p.get("repo_url"),
            "delivered_at": _now(),
            "tasks": [{k: t[k] for k in ("task_id", "requirement_id", "description", "agent", "status",
                                         "execution_mode", "evidence", "attempts")} for t in tasks],
            "tests": {k: ({"passed": v["passed"], "failed": v["failed"], "command": v.get("command"),
                           "ran_at": v["ran_at"]} if v else None) for k, v in tests.items()},
            "deferred_scope": [{"task_id": t["task_id"], "requirements": t["requirement_id"],
                                "description": t["description"]} for t in tasks if t["status"] == "deferred"],
            "commits": len(self.state.list_commits(pid)),
            "human_interventions": self.state.count_interventions(pid),
            "artifacts": [f for f in ("requirements.md", "scenarios.md", "architecture.md", "tasks.json",
                                      "factory.json", "SECURITY_REVIEW.md", "VALIDATION_REPORT.md",
                                      "README.md") if os.path.isfile(os.path.join(ws, f))],
        }
        with open(os.path.join(ws, "delivery.json"), "w", encoding="utf-8") as f:
            json.dump(delivery, f, indent=2)
        self._set_phase(pid, "delivery", "completed", evidence="delivery_blockers() empty")
        self.close_changes(pid)
        self.state.update_project(pid, status="delivered", current_phase="delivery",
                                  _allow_delivery=True)
        unit = tests["unit"] or {}
        e2e = tests["e2e"]
        built = [t for t in tasks if t["status"] != "deferred"]
        msg = (f"{p.get('slug') or p['name']} delivered: {len(built)}/{len(built)} tasks"
               + (f" ({len(tasks) - len(built)} optional deferred)" if len(built) != len(tasks) else "") + ", "
               f"unit {unit.get('passed', 0)}/{unit.get('passed', 0) + unit.get('failed', 0)} passing"
               + (f", e2e {e2e['passed']}/{e2e['passed'] + e2e['failed']} passing" if e2e else ""))
        self.state.set_activity(pid, msg, "done")
        self.commit(pid, "chore(delivery): delivery manifest")
        self.state.record_event(pid, "project_delivered", {"message": msg})
        self.log(pid, "deliver", result={"message": msg})
        if self.reporter:
            self.reporter.done(pid, msg)
        return True, []
