# Phase 1 — Factory Discovery Report

**Date:** 2026-12-11  
**Harness:** OpenCode  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`  
**Model:** Nemotron 3.5 Super VL 120B A12B (NVIDIA NIM)  
**Git:** Not a git repository (no commits/pushes possible) — confirmed

---

## 1. Directory Structure (verified)

```
ai-software-factory/
  AGENTS.md               <- project constitution (read)
  README.md               <- startup & operational instructions (read)
  opencode.jsonc          <- factory OpenCode config (read)
  ENVIRONMENT_DISCOVERY.md <- environment report (read)
  AUDIT_FINAL_REPORT.md   <- prior audit (read; NOT assumed accurate)
  AUDIT_REMEDIATION_PLAN.md <- prior remediation plan (read; NOT assumed accurate)
  PHASE1_DISCOVERY_REPORT.md <- this report
  docs/architecture.md    <- architecture decision record (read)
  .opencode/
    agents/               <- 8 agent definitions (all read)
      backend-engineer.md, business-analyst.md, code-reviewer.md,
      factory-orchestrator.md, frontend-engineer.md, independent-validator.md,
      qa-engineer.md, solution-architect.md
    commands/             <- 8 slash commands (all read)
      factory-audit, factory-build, factory-change, factory-init,
      factory-report, factory-resume, factory-status, factory-validate
    skills/               <- EMPTY (0 entries)
  factory/
    core/
      cli.py              <- 8 commands + evidence-based validation (read)
      engine.py           <- deterministic lifecycle engine (read)
      state.py            <- SQLite state store (read)
    change_management/
      engine.py           <- Change Request Engine (read)
    discovery/
      standards.py        <- Project Standards Discovery Engine (read)
    observability/
      reporter.py         <- local JSONL + pluggable remote adapter (read)
    quality_gates/
      gates.py            <- gate_passed / require_gate (read)
    recovery/
      recovery.py         <- failure recovery / reconcile (read)
    state/
      factory.db          <- SQLite state (7 projects, 108 events, inspected)
  templates/              <- NOT FOUND by glob (referenced in AGENTS.md but empty/missing)
  tests/
    unit/
      factory_tests.py    <- 31 tests, all PASS (verified by execution)
  workspaces/             <- 5 project workspaces (inspected)
  live_test_workspace/    <- disposable live-test workspace (inspected)
  simulation/
    fixture-app/          <- real Python repo + unittest suite (inspected)
    existing-repo/        <- Inventory Management CLI + 32 tests (inspected)
```

Note: `templates/` directory is referenced in AGENTS.md but `glob templates/**/*` returned "No files found" — templates may not exist on disk.

---

## 2. Factory Init — 8/8 PASS

| Check | Result | Detail |
|-------|--------|--------|
| Factory config (opencode.jsonc) | PASS | present |
| Agents directory | PASS | 8 agent .md files |
| Orchestrator agent present | PASS | factory-orchestrator.md |
| Commands directory | PASS | present |
| All required commands present | PASS | 8 commands |
| State DB accessible | PASS | 7 projects tracked |
| NVIDIA_API_KEY set | PASS | length 70 |
| Orchestration engine importable | PASS | factory.core.state |

**RESULT: Factory is READY.**

---

## 3. Factory Self-Tests — 31/31 PASS

`python tests/unit/factory_tests.py` — Ran 31 tests, OK, exit code 0.

Test areas covered: state management, task lifecycle, dependencies, phase transitions, events, quality gates, defects, change requests, recovery, standards discovery (Python/unknown), observability (local recording, token not leaked, report structure), lifecycle invariants, idempotent change requests, evidence-based validation.

**Note:** `python -m unittest discover tests/unit` runs 0 tests (no `__init__.py` making `tests/` a discoverable package, and `tests/unit` lacks `__init__.py`). Direct file execution `python tests/unit/factory_tests.py` works. Minor test-discovery gap.

---

## 4. Model / NVIDIA NIM Configuration (opencode.jsonc)

| Field | Value | Issue? |
|-------|-------|--------|
| `factory.model` | `nvidia/nemotron-3.5-super-vl-120b-a12b** | **YES** — not listed in provider models |
| `factory.provider` | `nvidia-nim` | OK |
| `provider.nvidia.options.baseURL` | `https://integrate.api.nvidia.com/v1` | OK |
| `provider.nvidia.options.apiKey` | `{env:NVIDIA_API_KEY}` | OK (secret protected) |
| `provider.nvidia.models` | lightning-30b, ultra-550b | configured model missing from list |
| `reporting.enabled` | `false` | remote reporting not connected |
| `reporting.interval_seconds` | 60 | OK |
| `reporting.local_event_log` | `true` | OK |
| `reporting.retry_backoff` | `bounded_exponential` | OK |

**Issue #1 (Configuration inconsistency):** `factory.model` is `nvidia/nemotron-3.5-super-vl-120b-a12b`, but `provider.nvidia.models` only lists `nvidia/nemotron-3.5-lightning-30b-a3b` and `nvidia/nemotron-3-ultra-550b-a55b`. The model actually in use (per harness) is Nemotron 3.5 Super VL 120B A12B, which is not declared in the provider models map. Per instructions: do not change model configuration unless an actual issue is identified. This is a declared-model mismatch worth documenting; the model selection is controlled by the harness/session, not this config (per ENVIRONMENT_DISCOVERY.md).

---

## 5. Historical Project State (from factory.db — 7 projects, NOT modified)

| Project | Problem | Status | Phase | Finding |
|---------|---------|--------|-------|---------|
| `proj_89ff1e3d69` | CLI todo (new) | intake | discovery | discovery FAILED ("No module named 'core.discovery'"); intake completed but discovery failed — lifecycle inconsistent |
| `proj_c647a97b6e` | CLI todo (new) | intake | discovery | discovery FAILED ("write() argument must be str, not list"); lifecycle inconsistent |
| `proj_8fac483727` | CLI todo (new) | delivered | delivery | Consistent delivered project; new project (no repo); qa_pass gate vacuous (0 tests run) |
| `proj_36077fc154` | Priority levels (fixture-app) | delivered | **planning** | **INCONSISTENT:** status=delivered but current_phase=planning; audit detects violations |
| `proj_chgtest_5bd143bc` | Base feature: add task list | delivered | delivery | Has PENDING change task `chg-eaa59f-task` — delivered with unfinished work |
| `proj_chgtest_581000c2` | Base feature: add task list | delivered | delivery | Has PENDING change tasks `chg-18bced-task`, `chg-aa357e-task` — delivered with unfinished work |
| `proj_0a7bbd621d` | CLI calculator (fixture-app) | delivered | delivery | Consistent |

**Duplicate projects:** proj_89ff1e3d69 and proj_c647a97b6e are duplicates (same problem statement). proj_chgtest_5bd143bc and proj_chgtest_581000c2 are duplicates.

**Orphan change request:** `chg_17e9ed4a2d` status=`received` (never processed), description="Add due dates to tasks" — duplicate of `chg_c9740c371b` which is `implemented`. First submission crashed leaving orphan; second succeeded.

---

## 6. Quality Gate Concerns (vacuous passes)

- `proj_8fac483727` (new project, no repo): `qa_pass` gate = passed with `passed=0 failed=0`, evidence "all tasks complete". No actual tests were executed (no repo). This is a **vacuous pass** — the gate passes without any test evidence.
- Same project: `tests_pass` gate = passed with evidence "all tasks complete" — but no tests exist for a new project with no repo.

**Reliability risk:** Quality gates can pass without actual test execution when there are no tasks/repo.

---

## 7. Execution Mode — Simulated vs Delegated

- The CLI engine (`factory/core/cli.py` + `engine.py`) runs all phases **inline** with `execution_mode='simulated'` recorded honestly on every task.
- The engine does NOT spawn OpenCode subagents. Real subagent delegation occurs only within an OpenCode conversation session (demonstrated by `live_test_workspace/FINAL_EXECUTION_REPORT.md` with 7 real session IDs and `live_test_workspace/stress-test/FINAL_EXECUTION_REPORT.md` with 7 real session IDs).
- Agent contracts exist (8 agents) but are not invoked by the standalone CLI.

---

## 8. Reporting

- `reporting.enabled = false` in opencode.jsonc.
- `Reporter` class supports: local JSONL + SQLite event log, pluggable remote adapter (URL + Bearer token), bounded exponential backoff retry, never blocks development when remote down, `token_usage`/`cost` reported as `NOT_AVAILABLE` unless evidence-based.
- Remote reporting adapter is implemented but NOT connected to an organizer endpoint (no endpoint provided). Status: **NOT CONNECTED**.

---

## 9. Change Request Engine

- Idempotent: dedups by project+description; duplicate submissions recorded as `change_request_resubmitted` events.
- `ChangeEngine.process` skips reprocessing if already `incorporated`/`implemented`.
- Duplicate task generation prevented: checks existing task by `requirement_id` before creating.
- Verified in prior controlled scenario (duplicate prevention + independent processing both PASS).

---

## 10. Doc/Code Inconsistency (live_test_workspace)

`live_test_workspace/architecture.md` describes a **flat** structure:
- `task_manager.py`, `models.py`, `storage.py`, `cli.py` at top level

But actual code on disk uses a **`task_manager/` package**:
- `task_manager/__init__.py`, `task_manager/exceptions.py`, `task_manager/models.py`, `task_manager/storage.py`, `task_manager/service.py`
- `cli.py` imports `from task_manager import (...)`

**Documentation contradicts observed implementation.** The architecture.md describes files that do not exist (`task_manager.py`, `models.py`, `storage.py` at top level) and omits files that do exist (`task_manager/service.py`, `task_manager/exceptions.py`).

---

## 11. Existing Fixture Repositories

| Fixture | Type | Tests | Baseline |
|---------|------|-------|----------|
| `simulation/fixture-app` | Task Manager (Python) | 10 unittest tests | 10/10 pass, exit code 0 |
| `simulation/existing-repo` | Inventory Management CLI (Python) | 32 unittest tests | 32/32 pass, exit code 0 |
| `live_test_workspace/stress-test/repo-copy/` | Disposable copy of existing-repo + stock adjustment + audit trail + CSV export | 60 tests | 60/60 pass, exit code 0 |

Environment: Python 3.12.10 available, `unittest` stdlib, `pytest` NOT installed, Node 24 available, .NET 10 available. No PostgreSQL/MySQL locally.

---

## 12. Identified Issues / Risks (Phase 1)

| ID | Issue | Severity | Evidence |
|----|-------|----------|----------|
| P1-1 | opencode.jsonc: configured model not in provider.models list | Medium | opencode.jsonc lines 7 vs 23-26 |
| P1-2 | reporting.enabled = false (remote reporting not connected) | Low | opencode.jsonc line 36 |
| P1-3 | Historical lifecycle inconsistencies (delivered/wrong phase, pending tasks on delivered projects) | Medium | factory.db projects table |
| P1-4 | Orphan change request `chg_17e9ed4a2d` (received, never processed) | Low | factory.db change_requests |
| P1-5 | Duplicate projects (89ff/c647, 5bd143bc/581000c2) | Low | factory.db projects table |
| P1-6 | Vacuous quality gate passes (no tests run but gate passed) | Medium | factory.db quality_gate_results (proj_8fac483727 qa_pass 0/0) |
| P1-7 | CLI engine = simulated execution only; no real subagent delegation through CLI | Medium | engine.py execution_mode='simulated' on all tasks |
| P1-8 | live_test_workspace/architecture.md contradicts actual file structure | Low | architecture.md vs disk files |
| P1-9 | templates/ directory referenced in AGENTS.md but not found on disk | Low | glob returned no files |
| P1-10 | unittest `discover` finds 0 tests (no package __init__.py) | Low | `python -m unittest discover tests/unit` = 0 tests |

---

## 13. Phase 1 Conclusion

The factory is substantially implemented: init 8/8 PASS, 31/31 self-tests PASS, agent contracts and commands defined, SQLite state with lifecycle invariants, change request engine with idempotency, observability/reporter with non-blocking remote adapter, evidence-based validation, independent audit.

**However**, several issues require attention before declaring Buildathon readiness:
- Historical project state inconsistencies (must be preserved, not "fixed" to look clean — report honestly)
- Model declaration mismatch in opencode.jsonc
- Remote reporting not connected (expected — no organizer endpoint yet)
- Vacuous quality gate passes
- CLI engine simulates execution (real delegation requires live OpenCode session)

No modifications have been made yet. Proceeding to Phase 2 (fresh-start execution verification).
