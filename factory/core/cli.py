"""Command-line entry point for the AI Software Factory.

Implements /factory-init, /factory-build, /factory-status, /factory-validate,
/factory-report, /factory-resume, /factory-change, /factory-audit.

State-management responsibilities (CLI + SQLite):
  - project creation / identity, workspace registration
  - task registration and status, phase transitions
  - audit events, requirement versioning, change-request tracking
  - retry and recovery state, reporting, evidence persistence

Engineering execution (real agent delegation) is performed by the OpenCode
conversation (the Factory Orchestrator model) via the `subagent` tool, NOT by
this CLI. This CLI must NOT independently mark engineering tasks complete
merely because a simulated lifecycle step ran. No command commits or pushes to
git.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone

# Allow running both as `python factory/core/cli.py` and from installed package.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.state import FactoryState  # noqa: E402
from core.orchestrator import FactoryOrchestrator  # noqa: E402


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_name(problem: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in problem.strip())[:40]
    return slug.strip("-") or "project"


def cmd_init(args: argparse.Namespace, state: FactoryState) -> int:
    """Validate factory readiness."""
    print("== Factory Init — Readiness Validation ==")
    checks: list[tuple[str, bool, str]] = []

    # Configuration
    cfg_path = os.path.join(os.getcwd(), "opencode.jsonc")
    cfg_ok = os.path.exists(cfg_path)
    checks.append(("Factory config (opencode.jsonc)", cfg_ok, cfg_path))

    # Agents
    agents_dir = os.path.join(os.getcwd(), ".opencode", "agents")
    agent_files = [f for f in os.listdir(agents_dir) if f.endswith(".md")] if os.path.isdir(agents_dir) else []
    checks.append(("Agents directory", os.path.isdir(agents_dir), agents_dir))
    checks.append(("Orchestrator agent present", "factory-orchestrator.md" in agent_files, ", ".join(agent_files)))

    # Commands
    cmds_dir = os.path.join(os.getcwd(), ".opencode", "commands")
    cmd_files = [f for f in os.listdir(cmds_dir)] if os.path.isdir(cmds_dir) else []
    required = ["factory-init", "factory-build", "factory-status", "factory-validate",
                "factory-report", "factory-resume", "factory-change", "factory-audit"]
    checks.append(("Commands directory", os.path.isdir(cmds_dir), cmds_dir))
    missing = [c for c in required if not any(f.startswith(c) for f in cmd_files)]
    checks.append(("All required commands present", len(missing) == 0,
                   f"missing: {missing}" if missing else f"{len(cmd_files)} commands"))

    # State
    state_ok = True
    try:
        projects = state.list_projects()
        state_detail = f"{len(projects)} projects tracked"
    except Exception as exc:  # noqa: BLE001
        state_ok = False
        state_detail = str(exc)
    checks.append(("State DB accessible", state_ok, state.detail if False else state_detail))

    # Model / API key
    api_key = os.environ.get("NVIDIA_API_KEY", "")
    checks.append(("NVIDIA_API_KEY set", bool(api_key), f"length {len(api_key)}" if api_key else "NOT SET"))

    # Python engine importable
    checks.append(("Orchestration engine importable", True, "factory.core.state"))

    all_ok = all(ok for _, ok, _ in checks)
    print()
    for name, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    print()
    if all_ok:
        print("RESULT: Factory is READY.")
        state.record_event(None, "factory_init", {"status": "ready", "checks": len(checks)})
        return 0
    print("RESULT: Factory is NOT READY — fix the FAIL items above.")
    state.record_event(None, "factory_init", {"status": "not_ready", "checks": len(checks)})
    return 1


def cmd_build(args: argparse.Namespace, state: FactoryState) -> int:
    """Start a new project: project setup only.

    Creates the project ID, isolated workspace, and preserves the original
    problem statement verbatim. All lifecycle phases are initialized as
    pending. Real engineering (Business Analyst → Solution Architect →
    Engineer → Code Reviewer → QA Engineer → Independent Validator) is
    delegated by the OpenCode conversation (the Factory Orchestrator model)
    via live subagents; this CLI does NOT simulate implementation.

    Usage: python factory/core/cli.py build "<problem>" [repo]
    """
    problem = args.problem
    repo_path = args.repo
    project_id = f"proj_{uuid.uuid4().hex[:10]}"
    name = _project_name(problem)
    workspace = os.path.join(os.getcwd(), "workspaces", project_id)
    os.makedirs(workspace, exist_ok=True)

    orchestrator = FactoryOrchestrator(state)
    orchestrator.setup_project(
        project_id, name, problem, workspace, repo_path=repo_path
    )

    print(f"== Factory Build — Project {project_id} (setup complete) ==")
    print(f"Name: {name}")
    print(f"Problem: {problem}")
    print(f"Workspace: {workspace}")
    print(f"Repo: {repo_path or '(none — new project)'}")
    print()
    print("Phase intake: completed (workspace + problem statement preserved).")
    print()
    print("REAL OpenCode orchestration is required to deliver this project.")
    print("The Factory Orchestrator delegates to live subagents:")
    print("  Business Analyst -> Solution Architect -> Planning ->")
    print("  Backend/Frontend Engineer -> Code Reviewer -> QA Engineer ->")
    print("  Independent Validator -> Delivery")
    print()
    print("Run the remaining SDLC within an OpenCode session (the Orchestrator")
    print("delegates subagents and records REAL evidence in SQLite).")
    print(f"Project {project_id} is READY for orchestration.")
    return 0


def cmd_status(args: argparse.Namespace, state: FactoryState) -> int:
    projects = state.list_projects()
    if not projects:
        print("No projects tracked.")
        return 0
    for p in projects:
        print(f"Project {p['project_id']} — {p['name']}")
        print(f"  status: {p['status']}  phase: {p['current_phase']}")
        print(f"  problem: {p['problem_statement'][:80]}{'...' if len(p['problem_statement'])>80 else ''}")
        tasks = state.list_tasks(p["project_id"])
        complete = sum(1 for t in tasks if t["status"] == "complete")
        failed = sum(1 for t in tasks if t["status"] == "failed")
        pending = sum(1 for t in tasks if t["status"] == "pending")
        print(f"  tasks: {len(tasks)} total | complete={complete} failed={failed} pending={pending}")
        events = state.list_events(p["project_id"], limit=5)
        print(f"  recent events: {len(events)}")
        print()
    return 0


def cmd_report(args: argparse.Namespace, state: FactoryState) -> int:
    project_id = args.project
    if not project_id:
        projects = state.list_projects()
        project_id = projects[0]["project_id"] if projects else None
    if not project_id:
        print("No project found. Specify --project or create one with /factory-build.")
        return 1
    p = state.get_project(project_id)
    tasks = state.list_tasks(project_id)
    events = state.list_events(project_id, limit=20)
    gates = []
    for ph in ["discovery", "analysis", "architecture", "implementation", "review", "qa", "validation"]:
        for gate in ["standards_discovered", "requirements_complete", "tests_pass", "review_accept", "validation_pass"]:
            g = state.get_quality_gate(project_id, ph, gate)
            if g:
                gates.append(g)
    report = {
        "project_id": project_id,
        "name": p["name"],
        "status": p["status"],
        "current_phase": p["current_phase"],
        "problem_statement": p["problem_statement"],
        "task_counts": {
            "total": len(tasks),
            "complete": sum(1 for t in tasks if t["status"] == "complete"),
            "failed": sum(1 for t in tasks if t["status"] == "failed"),
            "pending": sum(1 for t in tasks if t["status"] == "pending"),
        },
        "quality_gates": gates,
        "recent_events": events[:10],
    }
    print(json.dumps(report, indent=2))
    out_path = os.path.join(os.getcwd(), "workspaces", project_id, "progress_report.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nReport also written to {out_path}")
    return 0


def _gather_validation_evidence(state: FactoryState, project_id: str) -> dict:
    """Collect all evidence needed for evidence-based validation.

    Returns a dict with checks and an overall verdict.
    """
    p = state.get_project(project_id)
    tasks = state.list_tasks(project_id)
    events = state.list_events(project_id)

    incomplete = [t for t in tasks if t["status"] != "complete"]
    failed = [t for t in tasks if t["status"] == "failed"]

    # Test execution evidence: look at test_results records.
    test_results = state.conn.execute(
        "SELECT * FROM test_results WHERE project_id = ? ORDER BY ran_at",
        (project_id,),
    ).fetchall()
    test_suites = [dict(r) for r in test_results]
    total_passed = sum(r["passed"] for r in test_suites)
    total_failed = sum(r["failed"] for r in test_suites)
    tests_executed = len(test_suites) > 0
    tests_all_pass = total_failed == 0 and total_passed > 0

    # Quality gate evidence: all required gates for all phases must pass.
    required_gates = {
        "discovery": ["standards_discovered"],
        "analysis": ["requirements_complete"],
        "architecture": ["design_reviewed"],
        "implementation": ["tests_pass"],
        "review": ["review_accept"],
        "qa": ["qa_pass"],
        "validation": ["validation_pass"],
    }
    gate_checks = []
    all_gates_pass = True
    for phase, gates in required_gates.items():
        for gate in gates:
            g = state.get_quality_gate(project_id, phase, gate)
            passed = bool(g and g["passed"])
            gate_checks.append({
                "phase": phase, "gate": gate, "passed": passed,
                "evidence": g["evidence"] if g else None,
            })
            if not passed:
                all_gates_pass = False

    # Code review evidence: task_reviewed events with ACCEPT for each complete task.
    review_events = [e for e in events if e["type"] == "task_reviewed"]
    reviewed_task_ids = {
        json.loads(e["data"] or "{}").get("task_id")
        for e in review_events
        if "ACCEPT" in (json.loads(e["data"] or "{}").get("decision") or "")
    }
    complete_task_ids = {t["task_id"] for t in tasks if t["status"] == "complete"}
    all_reviewed = complete_task_ids.issubset(reviewed_task_ids) if complete_task_ids else False

    # Requirement traceability: each complete task has a requirement_id and acceptance criteria.
    traceability = []
    traceability_ok = True
    for t in tasks:
        if t["status"] == "complete":
            has_req = bool(t.get("requirement_id"))
            has_criteria = bool(t.get("acceptance_criteria"))
            has_evidence = bool(t.get("evidence"))
            if not (has_req and has_criteria and has_evidence):
                traceability_ok = False
            traceability.append({
                "task_id": t["task_id"],
                "requirement_id": t.get("requirement_id"),
                "has_acceptance_criteria": has_criteria,
                "has_evidence": has_evidence,
            })

    # Defect evidence: no unresolved critical/high defects.
    defects = state.conn.execute(
        "SELECT * FROM defects WHERE project_id = ? AND status = 'open'",
        (project_id,),
    ).fetchall()
    open_defects = [dict(d) for d in defects]
    critical_open = [d for d in open_defects if d.get("severity") in ("critical", "high")]
    no_critical_defects = len(critical_open) == 0

    # Lifecycle consistency.
    lifecycle_consistent = state.lifecycle_is_consistent(project_id)
    lifecycle_violations = state.validate_lifecycle_invariants(project_id)

    # Overall verdict.
    checks = {
        "tasks_complete": len(incomplete) == 0 and len(failed) == 0,
        "tests_executed": tests_executed,
        "tests_all_pass": tests_all_pass,
        "all_quality_gates_pass": all_gates_pass,
        "all_tasks_reviewed": all_reviewed,
        "requirement_traceability": traceability_ok,
        "no_critical_open_defects": no_critical_defects,
        "lifecycle_consistent": lifecycle_consistent,
    }
    all_pass = all(checks.values())

    if not checks["tasks_complete"]:
        verdict = "BLOCKED"
    elif not all_pass:
        verdict = "NOT VERIFIED"
    else:
        verdict = "PASS"

    return {
        "project_id": project_id,
        "verdict": verdict,
        "checks": checks,
        "task_counts": {
            "total": len(tasks),
            "complete": len(complete_task_ids),
            "incomplete": len(incomplete),
            "failed": len(failed),
        },
        "test_execution": {
            "suites_run": len(test_suites),
            "total_passed": total_passed,
            "total_failed": total_failed,
            "tests_executed": tests_executed,
            "tests_all_pass": tests_all_pass,
            "suites": test_suites,
        },
        "quality_gates": gate_checks,
        "all_gates_pass": all_gates_pass,
        "review": {
            "complete_tasks": len(complete_task_ids),
            "reviewed_accepted": len(reviewed_task_ids),
            "all_reviewed": all_reviewed,
        },
        "traceability": traceability,
        "traceability_ok": traceability_ok,
        "defects": {
            "open": len(open_defects),
            "critical_open": len(critical_open),
            "no_critical_open": no_critical_defects,
        },
        "lifecycle": {
            "consistent": lifecycle_consistent,
            "violations": lifecycle_violations,
        },
    }


def cmd_validate(args: argparse.Namespace, state: FactoryState) -> int:
    project_id = args.project
    if not project_id:
        projects = state.list_projects()
        project_id = projects[0]["project_id"] if projects else None
    if not project_id:
        print("No project to validate.")
        return 1
    p = state.get_project(project_id)

    evidence = _gather_validation_evidence(state, project_id)

    print(f"== Evidence-Based Validation — Project {project_id} ==")
    print(f"Problem: {p['problem_statement']}")
    print(f"Status: {p['status']}  Phase: {p['current_phase']}")
    print()
    print("Validation checks:")
    for name, ok in evidence["checks"].items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print()
    tc = evidence["task_counts"]
    print(f"Tasks: {tc['total']} total, {tc['complete']} complete, "
          f"{tc['incomplete']} incomplete, {tc['failed']} failed")
    te = evidence["test_execution"]
    print(f"Test execution: {te['suites_run']} suite(s) run, "
          f"{te['total_passed']} passed, {te['total_failed']} failed")
    print(f"Quality gates: {'all pass' if evidence['all_gates_pass'] else 'some missing/failed'}")
    print(f"Review: {evidence['review']['reviewed_accepted']}/{evidence['review']['complete_tasks']} tasks accepted")
    print(f"Traceability: {'ok' if evidence['traceability_ok'] else 'incomplete'}")
    print(f"Defects: {evidence['defects']['open']} open, {evidence['defects']['critical_open']} critical/high open")
    print(f"Lifecycle: {'consistent' if evidence['lifecycle']['consistent'] else 'INCONSISTENT'}")
    for v in evidence["lifecycle"]["violations"]:
        print(f"  - {v['detail']}")
    print()
    verdict = evidence["verdict"]
    print(f"RESULT: VALIDATION {verdict}")
    if verdict == "PASS":
        state.record_quality_gate(project_id, "validation", "final_validation", True,
                                  "evidence-based validation passed")
    else:
        state.record_quality_gate(project_id, "validation", "final_validation", False,
                                  f"validation {verdict}: missing evidence")
    state.record_event(project_id, "validation_completed", {
        "verdict": verdict, "checks": evidence["checks"],
    })
    return 0 if verdict == "PASS" else 1


def cmd_resume(args: argparse.Namespace, state: FactoryState) -> int:
    """Report state and reconcile an interrupted project.

    Restores the latest valid state, verifies artifacts, reconciles active and
    interrupted tasks via the Recovery engine, identifies retryable failed
    tasks (within MAX_RETRIES), and reports what must be done next. Real
    execution resumes in an OpenCode session where the Factory Orchestrator
    can re-delegate eligible failed/pending subagents.

    This command does NOT simulate engineering. Unresolved failures are never
    converted to success.
    """
    project_id = args.project
    if not project_id:
        projects = state.list_projects()
        project_id = projects[0]["project_id"] if projects else None
    if not project_id:
        print("No project to resume.")
        return 1
    p = state.get_project(project_id)
    print(f"== Factory Resume — Project {project_id} ==")
    print(f"Name: {p['name']}")
    print(f"Status: {p['status']}  Phase: {p['current_phase']}")
    print(f"Problem: {p['problem_statement'][:80]}{'...' if len(p['problem_statement'])>80 else ''}")
    print()

    # Reconcile active/interrupted tasks.
    from recovery.recovery import Recovery  # noqa: E402
    rec = Recovery(state)
    report = rec.reconcile(project_id)
    print("Task reconciliation:")
    print(f"  total={report['total']} complete={report['complete']} "
          f"failed={report['failed']} pending={report['pending']}")
    if report["retryable_failed"]:
        print(f"  retryable failed tasks: {report['retryable_failed']}")
    else:
        print("  no retryable failed tasks")

    # Lifecycle consistency.
    violations = state.validate_lifecycle_invariants(project_id)
    print()
    if violations:
        print("Lifecycle violations:")
        for v in violations:
            print(f"  - [{v['rule']}] {v['detail']}")
        print()
        print("RESULT: RESUME BLOCKED — resolve lifecycle violations before "
              "re-delegating subagents.")
        return 1

    print("Lifecycle: consistent.")
    if report["failed"] > 0 and not report["retryable_failed"]:
        print("RESULT: RESUME BLOCKED — failed tasks have exhausted retries; "
              "manual intervention required.")
        return 1
    if report["failed"] > 0 and report["retryable_failed"]:
        print("RESULT: RESUME READY — re-delegate retryable failed tasks in an "
              "OpenCode session.")
        return 0
    print("RESULT: RESUME READY — no failed tasks; continue from last verified "
          "phase in an OpenCode session.")
    return 0


def cmd_change(args: argparse.Namespace, state: FactoryState) -> int:
    project_id = args.project
    if not project_id:
        projects = state.list_projects()
        project_id = projects[0]["project_id"] if projects else None
    if not project_id:
        print("No project for change request.")
        return 1

    # Idempotency: look for an existing non-terminal change request with the
    # same description for this project. If found, treat this as a resubmission
    # (preserve audit trail) rather than creating a duplicate.
    existing = state.conn.execute(
        """
        SELECT change_id, status, description, created_at
        FROM change_requests
        WHERE project_id = ? AND description = ?
          AND status NOT IN ('implemented', 'rejected', 'withdrawn')
        ORDER BY created_at ASC
        LIMIT 1
        """,
        (project_id, args.request),
    ).fetchone()

    if existing:
        change_id = existing["change_id"]
        prior_status = existing["status"]
        # Record resubmission in the event log (audit trail of repeated submission).
        state.record_event(project_id, "change_request_resubmitted", {
            "change_id": change_id, "request": args.request,
            "prior_status": prior_status,
        })
        print(f"Change request {change_id} already exists (status={prior_status}).")
        print(f"Request: {args.request}")
        print("Recorded as resubmission; no duplicate change created.")
        if prior_status in ("analyzed", "incorporated"):
            print("Prior change was analyzed but not fully implemented; reprocessing.")
            from change_management import ChangeEngine  # noqa: E402
            ce = ChangeEngine(state)
            return ce.process(change_id)
        return 0

    change_id = f"chg_{uuid.uuid4().hex[:10]}"
    state.create_change_request(project_id, change_id, args.request)
    state.record_event(project_id, "change_request_received", {
        "change_id": change_id, "request": args.request,
    })
    print(f"Change request {change_id} recorded for project {project_id}.")
    print(f"Request: {args.request}")
    print("Impact analysis and task-graph update handled by the orchestration engine.")
    from change_management import ChangeEngine  # noqa: E402
    ce = ChangeEngine(state)
    return ce.process(change_id)


def cmd_audit(args: argparse.Namespace, state: FactoryState) -> int:
    project_id = args.project
    if not project_id:
        projects = state.list_projects()
        project_id = projects[0]["project_id"] if projects else None
    if not project_id:
        print("No project to audit.")
        return 1
    p = state.get_project(project_id)
    tasks = state.list_tasks(project_id)
    events = state.list_events(project_id)
    workspace = p.get("workspace_path")
    repo_path = p.get("repo_path")

    print(f"== Independent Audit — Project {project_id} ==")
    print(f"Name: {p['name']}")
    print(f"Status: {p['status']}  Phase: {p['current_phase']}")
    print(f"Workspace: {workspace}")
    print(f"Repo: {repo_path or '(none — new project)'}")
    print()

    findings: list[tuple[str, str, str]] = []  # (check, result, detail)

    def add(check: str, result: str, detail: str = "") -> None:
        findings.append((check, result, detail))
        print(f"  [{result}] {check}" + (f" — {detail}" if detail else ""))

    # ---- 1. Lifecycle consistency ----
    violations = state.validate_lifecycle_invariants(project_id)
    if not violations:
        add("Lifecycle consistency", "PASS", "all phase invariants satisfied")
    else:
        add("Lifecycle consistency", "FAIL", f"{len(violations)} violation(s)")
        for v in violations:
            print(f"      - {v['detail']}")

    # ---- 2. Actual application source files ----
    has_source = False
    if workspace and os.path.isdir(workspace):
        # Any non-metadata source file counts.
        for root, dirs, files in os.walk(workspace):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".venv")]
            for fn in files:
                if fn.lower().endswith((".py", ".js", ".ts", ".java", ".go", ".cs", ".rb", ".php")):
                    has_source = True
                    break
            if has_source:
                break
    if has_source:
        add("Application source files present", "PASS", workspace)
    else:
        add("Application source files present", "FAIL", "no source files found in workspace")

    # ---- 3. Requirements document ----
    req_path = os.path.join(workspace, "requirements.md") if workspace else None
    has_requirements = bool(req_path and os.path.exists(req_path))
    if has_requirements:
        add("Requirements document", "PASS", "requirements.md present")
    else:
        add("Requirements document", "FAIL", "requirements.md missing")

    # ---- 4. Task acceptance criteria ----
    tasks_missing_criteria = [
        t for t in tasks if not t.get("acceptance_criteria")
    ]
    if not tasks_missing_criteria:
        add("Task acceptance criteria", "PASS", f"{len(tasks)} task(s) all have criteria")
    else:
        add("Task acceptance criteria", "FAIL",
            f"{len(tasks_missing_criteria)} task(s) missing criteria")

    # ---- 5. Test execution evidence ----
    test_results = state.conn.execute(
        "SELECT * FROM test_results WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    test_suites = [dict(r) for r in test_results]
    total_passed = sum(r["passed"] for r in test_suites)
    total_failed = sum(r["failed"] for r in test_suites)
    if test_suites and total_failed == 0:
        add("Test execution evidence", "PASS",
            f"{len(test_suites)} suite(s), {total_passed} passed, {total_failed} failed")
    elif test_suites and total_failed > 0:
        add("Test execution evidence", "FAIL",
            f"{total_failed} test failure(s) recorded")
    else:
        add("Test execution evidence", "FAIL", "no test results recorded")

    # Also verify the project's own test suite actually passes (exit code).
    actual_tests_pass = False
    actual_exit_code = None
    actual_framework = None
    if repo_path and os.path.isdir(repo_path):
        import subprocess
        for cmd, fw in [
            (["python", "-m", "unittest", "discover"], "unittest"),
            (["python", "-m", "pytest", "-q"], "pytest"),
        ]:
            try:
                res = subprocess.run(cmd, cwd=repo_path, capture_output=True,
                                     text=True, timeout=120)
                actual_exit_code = res.returncode
                actual_framework = fw
                if res.returncode == 0:
                    actual_tests_pass = True
                break
            except FileNotFoundError:
                continue
    if actual_tests_pass:
        add("Actual test suite passes (exit code 0)", "PASS",
            f"{actual_framework}, exit code {actual_exit_code}")
    elif actual_exit_code is not None:
        add("Actual test suite passes (exit code 0)", "FAIL",
            f"{actual_framework}, exit code {actual_exit_code}")
    else:
        add("Actual test suite passes (exit code 0)", "NOT RUN",
            "no test runner found or no repo")

    # ---- 6. Code review evidence ----
    review_events = [e for e in events if e["type"] == "task_reviewed"]
    accepted = [e for e in review_events if "ACCEPT" in
                (json.loads(e["data"] or "{}").get("decision") or "")]
    complete_tasks = [t for t in tasks if t["status"] == "complete"]
    if complete_tasks and len(accepted) == len(complete_tasks):
        add("Code review evidence", "PASS",
            f"{len(accepted)}/{len(complete_tasks)} tasks accepted")
    elif complete_tasks:
        add("Code review evidence", "FAIL",
            f"{len(accepted)}/{len(complete_tasks)} tasks accepted")
    else:
        add("Code review evidence", "NOT RUN", "no complete tasks to review")

    # ---- 7. Quality gate records ----
    required_gates = {
        "discovery": ["standards_discovered"],
        "analysis": ["requirements_complete"],
        "architecture": ["design_reviewed"],
        "implementation": ["tests_pass"],
        "review": ["review_accept"],
        "qa": ["qa_pass"],
        "validation": ["validation_pass"],
    }
    missing_gates = []
    for phase, gates in required_gates.items():
        for gate in gates:
            g = state.get_quality_gate(project_id, phase, gate)
            if not g or not g["passed"]:
                missing_gates.append(f"{phase}/{gate}")
    if not missing_gates:
        add("Quality gate records", "PASS", "all required gates passed")
    else:
        add("Quality gate records", "FAIL", f"missing/failed: {', '.join(missing_gates)}")

    # ---- 8. Change request history ----
    changes = state.conn.execute(
        "SELECT change_id, status, description, created_at FROM change_requests WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    if changes:
        statuses = [c["status"] for c in changes]
        add("Change request history", "PASS",
            f"{len(changes)} change(s): {', '.join(statuses)}")
    else:
        add("Change request history", "PASS", "no change requests (acceptable)")

    # ---- 9. Git safety ----
    # Factory must not have committed or pushed. Check for .git in workspace/repo.
    git_present = bool(repo_path and os.path.exists(os.path.join(repo_path, ".git")))
    # The factory itself never runs git commit/push. Verify no evidence of factory-driven push.
    push_events = [e for e in events if "push" in (e["type"] or "").lower()]
    if not push_events:
        add("Git safety — no remote push by factory", "PASS", "no push events recorded")
    else:
        add("Git safety — no remote push by factory", "FAIL", "push event(s) recorded")
    if git_present:
        print("  [INFO] Git repo present at source (factory did not initialize/commit/push it)")

    # ---- 10. Secret exposure ----
    secret_leak = False
    for e in events:
        data = e["data"] or ""
        for token in ("NVIDIA_API_KEY", "API_KEY", "secret", "token", "password"):
            if token.lower() in data.lower():
                secret_leak = True
                break
        if secret_leak:
            break
    if not secret_leak:
        add("Secret exposure", "PASS", "no credentials in event log")
    else:
        add("Secret exposure", "FAIL", "possible credential in event log")

    # ---- 11. Change request idempotency (no duplicate tasks) ----
    # Check that no two tasks share the same requirement_id from a change request.
    req_counts = {}
    for t in tasks:
        rid = t.get("requirement_id")
        if rid:
            req_counts[rid] = req_counts.get(rid, 0) + 1
    dup_reqs = {rid: c for rid, c in req_counts.items() if c > 1 and str(rid).startswith("CHG-")}
    if not dup_reqs:
        add("Change idempotency — no duplicate tasks", "PASS", "no duplicate change tasks")
    else:
        add("Change idempotency — no duplicate tasks", "FAIL",
            f"duplicate requirement_id(s): {', '.join(dup_reqs)}")

    # ---- Summary ----
    print()
    fails = [f for f in findings if f[1] == "FAIL"]
    not_runs = [f for f in findings if f[1] == "NOT RUN"]
    print(f"Audit summary: {len(findings)} checks, {len(fails)} FAIL, {len(not_runs)} NOT RUN")
    if fails:
        print("RESULT: AUDIT FAILED — remediate FAIL items above.")
        return 1
    print("RESULT: AUDIT PASSED — all checks satisfied.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory", description="AI Software Factory")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--project", help="Project ID (defaults to latest)")

    p_init = sub.add_parser("init", help="Validate factory readiness")
    p_build = sub.add_parser("build", help="Start a new project from a problem statement")
    p_build.add_argument("problem", help="Problem statement")
    p_build.add_argument("repo", nargs="?", default=None, help="Optional existing repository path")
    p_status = sub.add_parser("status", help="Show project status")
    add_common(p_status)
    p_report = sub.add_parser("report", help="Generate progress report")
    add_common(p_report)
    p_validate = sub.add_parser("validate", help="Run final validation")
    add_common(p_validate)
    p_resume = sub.add_parser("resume", help="Resume an interrupted project")
    add_common(p_resume)
    p_change = sub.add_parser("change", help="Introduce a change request")
    p_change.add_argument("request", help="Change request text")
    add_common(p_change)
    p_audit = sub.add_parser("audit", help="Run independent audit")
    add_common(p_audit)

    # Event-day commands: board reporting, git, checks, issues, UI kit, trail
    from floor import commands as floor_commands  # noqa: E402

    floor_commands.register(sub)

    args = parser.parse_args(argv)
    if args.command in floor_commands.COMMANDS:
        return floor_commands.dispatch(args)
    db_path = os.path.join(os.getcwd(), "factory", "state", "factory.db")
    state = FactoryState(db_path)

    try:
        if args.command == "init":
            return cmd_init(args, state)
        if args.command == "build":
            return cmd_build(args, state)
        if args.command == "status":
            return cmd_status(args, state)
        if args.command == "report":
            return cmd_report(args, state)
        if args.command == "validate":
            return cmd_validate(args, state)
        if args.command == "resume":
            return cmd_resume(args, state)
        if args.command == "change":
            return cmd_change(args, state)
        if args.command == "audit":
            return cmd_audit(args, state)
    finally:
        state.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
