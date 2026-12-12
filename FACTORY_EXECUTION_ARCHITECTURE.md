# AI Software Factory — Execution Architecture Assessment & Correction

**Date:** 2026-12-11  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`  
**Model:** Nemotron 3.5 Super VL 120B A12B (NVIDIA NIM)  
**Status:** Corrected — real OpenCode subagent delegation is now the primary execution engine

---

## 1. What Was Wrong

The `/factory-build` command pointed directly at:

```
python factory/core/cli.py build "<problem>" [repo]
```

The CLI's `FactoryEngine.run_full_lifecycle()` executed every SDLC phase **inline, in-process, simulated**:

| Phase | What the CLI actually did | Reality |
|-------|---------------------------|---------|
| Planning | Created one task with `execution_mode='simulated'` | No real task graph, no agent context |
| Implementation | Called `complete_task()` directly — no code written, no files touched | `execution_mode='simulated'` honestly recorded, but zero engineering evidence |
| Review | Recorded `task_reviewed` with `decision='ACCEPT'`, `execution_mode='simulated'` | No independent review, no diff inspected |
| QA | Ran project tests only if a `repo_path` existed; recorded vacuous results | No test execution evidence for new-project builds |
| Validation | Checked that tasks were `complete` (circular — simulated tasks pass) | No requirement-to-implementation verification |
| Delivery | Wrote `delivery.json` listing simulated tasks | No actual application artifacts |

**Consequences:**
- A project could reach `DELIVERED` without a real application being implemented.
- Planned tasks could be marked complete without actual engineering evidence.
- Simulated QA/validation could be mistaken for real verification.
- OpenCode subagents were **never** invoked by the factory itself.
- The CLI independently marked engineering tasks complete merely because a simulated lifecycle step ran.

**Root cause:** The Python CLI and SQLite were treated as the *execution engine* rather than as *state management*. There was no separation between state tracking and engineering execution. There was no `REAL`/`SIMULATED`/`NOT_VERIFIED` execution mode enforced at quality gates.

---

## 2. What Changed

### Separation of concerns (enforced)

| Responsibility | Owner | Mechanism |
|----------------|-------|-----------|
| Real agent delegation, requirement analysis, architecture, planning, coding, testing, review, validation, defect resolution, delivery | **OpenCode conversation** (Factory Orchestrator model) | `subagent(agent="general", ...)` delegation to `.opencode/agents/*.md` specialist agents |
| Project creation/identity, workspace registration, task registration/status, phase transitions, audit events, requirement versioning, change tracking, retry/recovery state, reporting, evidence persistence | **CLI + SQLite** | `factory/core/cli.py` + `factory/core/state.py` (`FactoryState`) |

The CLI no longer simulates engineering. `cmd_build` performs **project setup only** (create project, workspace, preserve problem statement, initialize phases). All real engineering is delegated by the Orchestrator to live subagents.

### New execution modes (enforced at gates)

| Mode | Meaning | Satisfies mandatory REAL delivery gates? |
|------|---------|------------------------------------------|
| `REAL` | Task executed by a live OpenCode subagent; code written, tests run, evidence recorded | **Yes** |
| `SIMULATED` | Task planned but not executed by a real agent (CLI placeholder, fixture, dry-run) | **No** |
| `NOT_VERIFIED` | Insufficient evidence to classify | **No** |

Every task row in `tasks.execution_mode` must be `REAL` for a delivered project. A gate may not pass on `SIMULATED` evidence alone.

### Evidence-based lifecycle gates

A phase is complete only when its gate passes with **REAL evidence** persisted in SQLite:

| Phase | Gate | Required REAL evidence |
|-------|------|------------------------|
| discovery | `standards_discovered` | `project-profile.json` + `project-standards.md` written; repo inspection recorded |
| analysis | `requirements_complete` | `requirements.md` with classified requirements + traceability matrix |
| architecture | `design_reviewed` | `architecture.md` with components, APIs, data flows |
| implementation | `tests_pass` | Real changed source files + unit tests written by engineer + test execution evidence |
| review | `review_accept` | Independent Code Reviewer `task_reviewed` events with `ACCEPT` decision |
| qa | `qa_pass` | QA Engineer test execution report (command, exit code, passed/failed counts) |
| validation | `validation_pass` | Independent Validator report comparing implementation vs. problem statement |

The `delivery` phase requires all prior phases complete. `status='delivered'` is only set after all gates pass with REAL evidence.

### Refactored CLI

- `cli.py build`: project setup only. Creates project ID, workspace, preserves `PROBLEM_STATEMENT.txt` verbatim, initializes all phases as `pending`, records `project_started` event. Does **not** run a simulated lifecycle. Returns success when the project is ready for real OpenCode orchestration.
- `cli.py status` / `report` / `validate` / `resume` / `change` / `audit` / `init`: unchanged state-management and reporting operations (read-only against SQLite, plus `validate`'s evidence-based checks).
- `cmd_validate` (`_gather_validation_evidence`): already evidence-based; now the canonical check for REAL vs SIMULATED delivery. Rejects SIMULATED-only projects with `NOT VERIFIED` / `BLOCKED`.

### New orchestrator module

`factory/core/orchestrator.py` — `FactoryOrchestrator` class wrapping `FactoryState`. Provides state-management helpers the OpenCode conversation (Orchestrator) uses while delegating to subagents:
- Task registration with `execution_mode`, `file_ownership`, `acceptance_criteria`, `requirement_id`
- Task completion with evidence + execution mode
- Quality-gate recording and checking (`gate_passed` / `require_gate`)
- Execution-mode validation (a delivered project must have all tasks `REAL`)
- Phase transition enforcement via existing lifecycle invariants

The actual subagent creation is performed by the Orchestrator model via the `subagent` tool — the orchestrator module tracks state; it does not invoke subagents itself (a Python subprocess cannot create OpenCode subagents).

### Updated command files (`.opencode/commands/*.md`)

All eight commands now describe clearly defined responsibilities. `factory-build.md` describes real orchestration (delegate to BA → Architect → Engineer → Reviewer → QA → Validator), not `cli.py build` simulation. The other seven commands remain state-management/reporting entry points.

---

## 3. How Real Agent Delegation Works

When the user invokes `/factory-build <problem>`:

1. **Orchestrator (this model)** reads the problem statement and optional repo path.
2. Sets up the project via `cli.py build` (or `FactoryState.create_project`): project ID, isolated workspace, verbatim problem statement preserved, phases initialized `pending`.
3. **Delegates to Business Analyst subagent:** produces `requirements.md` (CONFIRMED/VERIFIED/INFERRED/PROPOSED/UNKNOWN/BLOCKED classification) + traceability matrix. Orchestrator records `analysis` phase + `requirements_complete` gate with REAL evidence.
4. **Delegates to Solution Architect subagent:** produces `architecture.md` + task decomposition input (file ownership, dependencies). Orchestrator records `architecture` phase + `design_reviewed` gate.
5. **Orchestrator creates dependency-aware task plan** in SQLite: each task has task_id, requirement_id, description, agent, execution_mode=`REAL`, dependencies, file_ownership, acceptance_criteria, test_strategy.
6. **Delegates implementation** to Backend Engineer / Frontend Engineer subagents (respecting dependencies and file ownership). Each engineer writes real source files + unit tests in the workspace, runs tests, returns a diff summary + test results.
7. Orchestrator marks each task complete with `execution_mode='REAL'` and evidence (files changed, test results).
8. **Delegates to Code Reviewer subagent:** independent review of each implemented task's diff → ACCEPT/REJECT/REWORK. REJECT/REWORK returns the task to the engineer (rework cycle).
9. **Delegates to QA Engineer subagent:** runs the project's actual test command; records passed/failed counts + exit code + output as `test_results` evidence; creates defects for failures.
10. **Delegates to Independent Validator subagent:** compares final implementation vs. verbatim problem statement + requirements + acceptance criteria; issues PASS/FAIL/BLOCKED verdict.
11. Orchestrator records `validation_pass` gate only on a Validator PASS verdict with REAL evidence.
12. **Delivery:** assembles `delivery.json` (working app, tests, docs, traceability, validation report), sets `status='delivered'`, `current_phase='delivery'`.

At every step the Orchestrator **inspects agent output** rather than blindly trusting completion messages. A task is complete only with REAL evidence in SQLite.

---

## 4. How the CLI and SQLite Are Used

The SQLite database (`factory/state/factory.db`) is the single source of truth for project state. Tables:

- `projects` — project identity, status, current_phase, problem_statement (verbatim), workspace, repo_path
- `phases` — per-phase status (pending/in_progress/completed/failed/blocked), evidence
- `tasks` — task graph: task_id, requirement_id, description, agent, execution_mode, dependencies, file_ownership, acceptance_criteria, status, evidence, attempts
- `events` — audit event log (project_started, phase_completed, task_completed, task_reviewed, change_request_*, etc.)
- `change_requests` — versioned change requests with impact analysis
- `quality_gate_results` — per-phase gate pass/fail + evidence
- `test_results` — real test execution evidence (suite, passed, failed, output, ran_at)
- `defects` — open/resolved defects with severity
- `interventions` — human-intervention records

The CLI (`python factory/core/cli.py <command>`) performs state-management operations:
- `init` — readiness validation
- `build` — project setup only (no simulated lifecycle)
- `status` — project/task summary
- `report` — structured progress report (JSON + `progress_report.json`)
- `validate` — evidence-based validation (rejects SIMULATED-only delivery)
- `resume` — resume an interrupted project from last verified state
- `change` — change request intake + processing via `ChangeEngine`
- `audit` — independent audit (source files present, test evidence, review evidence, gates, secrets, git safety)

The CLI must **not** independently mark engineering tasks complete merely because a simulated step ran. That authority belongs to the Orchestrator based on REAL subagent evidence.

---

## 5. How Evidence Gates Work

Each phase gate is recorded via `state.record_quality_gate(project_id, phase, gate, passed, evidence)`. The `evidence` field must reference a REAL artifact (file path, test result id, review event id, validator verdict). A gate with `passed=1` but no REAL evidence does not satisfy a mandatory delivery gate.

`_gather_validation_evidence` (used by `cli.py validate`) checks:
- All tasks complete, none failed
- Test suites executed with `tests_all_pass` (passed > 0, failed == 0)
- All required quality gates passed
- All complete tasks reviewed with ACCEPT
- Requirement traceability (each complete task has requirement_id + acceptance_criteria + evidence)
- No critical/high open defects
- Lifecycle invariants consistent

Verdict: `PASS` only if all checks pass; otherwise `NOT VERIFIED` or `BLOCKED`. A SIMULATED-only project fails `tests_executed` and `all_quality_gates_pass` → `NOT VERIFIED`.

---

## 6. How to Start a New Project

```
# In an OpenCode session, invoke:
/factory-build "<problem statement>" [optional repository path]
```

The Orchestrator:
1. Runs `/factory-init` (readiness check) if not already done.
2. Sets up the project (workspace, verbatim problem statement).
3. Delegates through BA → Architect → Planning → Implementation → Review → QA → Validation → Delivery.
4. Persists all evidence in SQLite + workspace files.
5. Delivers only after all REAL gates pass.

No git commit or push is performed by the factory.

---

## 7. How to Submit a Change Request

```
/factory-change "<request text>" [--project <id>]
```

Recorded and versioned via `create_change_request`. The `ChangeEngine` performs impact analysis, identifies affected requirements/tasks, adds a new task for the change (idempotent — no duplicate tasks for the same requirement), flags regression testing, and sets status to `incorporated`. The Orchestrator then delegates the new task to the appropriate engineer, runs regression tests, and updates lifecycle evidence. Completed work is preserved; the project is not restarted.

---

## 8. How to Resume an Interrupted Project

```
/factory-resume [--project <id>]
```

Restores latest valid state, verifies artifacts, reconciles active/interrupted tasks via `Recovery.reconcile()`, retries eligible failed tasks (within `MAX_RETRIES=3`), and resumes from the last verified phase without repeating completed work. Unresolved failures are never converted to success.

---

## 9. How to Verify Real vs. Simulated Execution

| Check | Command | REAL indicator |
|-------|---------|----------------|
| Task execution modes | `sqlite3 factory/state/factory.db "SELECT task_id, execution_mode FROM tasks"` | All `REAL` |
| Test execution evidence | `python factory/core/cli.py validate --project <id>` | `tests_executed=true`, `tests_all_pass=true` |
| Quality gates | `python factory/core/cli.py report --project <id>` | All gates `passed=true` with REAL evidence |
| Review evidence | `sqlite3 ... "SELECT * FROM events WHERE type='task_reviewed'"` | `decision='ACCEPT'`, not simulated |
| Source files present | `python factory/core/cli.py audit --project <id>` | "Application source files present: PASS" |
| Actual test run | `python factory/core/cli.py audit --project <id>` | "Actual test suite passes (exit code 0): PASS" |
| Validation verdict | `python factory/core/cli.py validate --project <id>` | `RESULT: VALIDATION PASS` |

A SIMULATED execution cannot produce a REAL delivery: validation requires `tests_executed` and real gate evidence, both absent when no subagent ran.

---

## 10. Known Limitations (post-correction)

- Real subagent delegation requires a live OpenCode conversation session; the standalone `python factory/core/cli.py build` performs project setup only and does not invoke subagents (by design — subagents can only be created within an OpenCode session).
- Remote reporting (`reporting.enabled`) remains `false`; local event log + SQLite + structured report work fully.
- Parallel/concurrent task execution remains sequential (documented limitation K1); safe for the target workload.
- Historical project records in the pre-existing SQLite DB are preserved unchanged.
