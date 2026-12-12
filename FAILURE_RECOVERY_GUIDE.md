# AI Software Factory — Failure Recovery Guide

**Date:** 2026-12-11  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`

This guide explains common failures, how the factory detects and records them, how to recover, and when to escalate.

---

## How the Factory Handles Failure (by design)

| Failure type | Detection | Recording | Recovery |
|--------------|-----------|-----------|----------|
| Phase raises exception | Engine `try/except` | `phase_failed` event; phase set to `failed` | Engine returns error; project blocked; use `resume` |
| Phase gate not satisfied | Engine checks gate result | `phase_blocked` event; phase set to `blocked` | Fix the gate evidence; resume from current phase |
| Task fails | `fail_task()` | `task_failed` event; task status `failed` | `Recovery.retryable()` (MAX_RETRIES=3); `reset_for_retry()` |
| Task exhausts retries | `retryable()` returns False | Task remains `failed` | Escalate; do not infinitely retry |
| Process interrupted | SQLite state persists on disk | Last committed state intact | `cmd_resume` restores latest valid state, reconciles tasks |
| Duplicate change request | Dedup by project+description | `change_request_resubmitted` event | No duplicate created; prior status preserved |
| Change already incorporated | `ChangeEngine.process` skips | `change_request_skipped_idempotent` event | No reprocessing |
| Remote reporting down | `_attempt_delivery` exception caught | Event remains `acknowledged=0` locally | `flush_pending()` retries with bounded exponential backoff; never blocks development |
| Lifecycle invariant violation | `validate_lifecycle_invariants()` | Violations returned; phase blocked | Project stays consistent; resume after fixing |

---

## Common Failures & Recovery Procedures

### 1. Agent timeout / unavailable session

**Detection:** Real OpenCode subagent delegation occurs within a live OpenCode session; if a subagent session becomes unavailable, the harness reports it. The CLI engine records `execution_mode='simulated'` honestly and does not claim actual agent execution.

**Recovery:** Re-run the phase within a live OpenCode session so the Orchestrator delegates to a real subagent. The standalone CLI cannot spawn subagents — this is a documented limitation, not a defect.

**Escalate:** If subagent sessions repeatedly fail across multiple attempts, escalate as a provider/harness blocker.

---

### 2. Agent returns empty or malformed output

**Detection:** Agent contracts define expected output; the reviewing agent (Code Reviewer / Independent Validator) inspects actual artifacts and can REJECT or return FAIL/BLOCKED. The factory never trusts a "complete" claim without evidence.

**Recovery:** Return task to `pending` via `rework_task()`; re-delegate to the implementing agent with corrected context. Re-run review + QA.

---

### 3. Application does not start / dependency installation fails

**Detection:** QA Engineer runs the project's actual test framework (e.g., `python -m unittest discover`). Non-zero exit code = failure. `cmd_audit` also runs the actual test suite via subprocess and checks exit code 0.

**Recovery:** Fix the application code; re-run tests. Do not install dependencies blindly — use the project's own manifest and only within the project workspace.

**Escalate:** If required runtime (Python/Node/.NET) or test framework is unavailable and cannot be installed, escalate as an environment blocker.

---

### 4. Test execution fails / regression tests fail

**Detection:** QA phase records `test_results` (passed/failed counts, output). `qa_pass` gate requires `failed == 0`. `cmd_validate` requires `tests_all_pass == true`. Failed tests → defects created → corrected → retested.

**Recovery:** Developer fixes the defect; QA re-runs affected tests + full regression suite. Regression confirmed when all previously-passing tests still pass.

**Evidence:** Controlled defect challenges have been executed (defect injected → detected by QA → corrected by Developer → regression confirmed), both in live_test_workspace and stress-test.

---

### 5. Invalid configuration / missing environment variables

**Detection:** `cmd_init` checks `NVIDIA_API_KEY` set (length reported, value never logged). Factory config (`opencode.jsonc`) presence checked. State DB accessibility checked.

**Recovery:** Set `NVIDIA_API_KEY` in the environment. Restart the session. Do not hardcode keys.

**Escalate:** If credentials are unavailable and required for model access, escalate as a credential blocker.

---

### 6. Invalid input

**Detection:** Application input validation (e.g., `ValidationError` vs `TaskNotFoundError` distinct exceptions). QA tests invalid-input cases. Factory audit checks secret exposure in event log.

**Recovery:** Correct the input; re-run validation.

---

### 7. Unexpected runtime exception

**Detection:** Engine `try/except` around each phase handler records `phase_failed` with the exception string. CLI `cmd_audit` runs checks and reports FAIL findings.

**Recovery:** Inspect the `phase_failed` event and exception. Fix the root cause; resume from the blocked phase via `cmd_resume`.

---

### 8. Quality gate rejection (QA / code reviewer / independent validator)

**Detection:** Gates return `passed = 0` with evidence. Review returns REJECT/REWORK with reasons. Validator returns FAIL/BLOCKED with gaps.

**Recovery:** Address the specific reasons recorded. Re-run the rejected phase. Re-review + re-validate. Never weaken quality gates to obtain a passing result.

---

### 9. Orchestration interrupted / process exits unexpectedly

**Detection:** SQLite state is transactional (WAL mode, foreign keys, commit boundaries). Last committed state is intact on disk.

**Recovery:**
```
python factory/core/cli.py resume --project proj_<id>
```
`cmd_resume` re-runs the lifecycle from `current_phase`. `Recovery.reconcile()` identifies failed + retryable tasks and pending dependents. Completed work is preserved; no task is repeated unnecessarily.

**Evidence:** `recovery.reconcile()` returns a report with total/complete/failed/pending counts and retryable_failed task IDs.

---

### 10. Duplicate change request

**Detection:** `cmd_change` looks up an existing non-terminal change request with the same project+description before creating a new one.

**Recovery:** The duplicate is recorded as a `change_request_resubmitted` event (audit trail preserved). No duplicate change row or task is created. If the prior change was `analyzed`/`incorporated` but not fully implemented, it is reprocessed.

---

### 11. Different change request during an active project

**Detection:** New change ID created; independent impact analysis and task added.

**Recovery:** Processed independently with its own change ID and task. Versioned requirements maintained (v1 baseline, v2+ with changes).

---

### 12. Previously completed work must not be unnecessarily repeated

**Detection:** `ready_tasks()` returns only pending tasks whose dependencies are complete. Completed tasks are not re-executed. `complete_task()` increments `attempts` but does not reset completed work.

**Recovery:** Resume skips completed tasks. Only pending/retryable tasks are executed.

---

### 13. Task state and project lifecycle inconsistent

**Detection:** `validate_lifecycle_invariants()` (5 rules: phase prerequisite, phase ordering, current_phase consistency, delivery completeness, status/phase mismatch). `cmd_audit` reports lifecycle consistency.

**Recovery:** The factory does not auto-"fix" inconsistent historical state — it reports violations honestly so the operator can decide. Do not modify historical records to appear consistent.

**Evidence:** Historical project `proj_36077fc154` (delivered but phase=planning) is correctly flagged with 8 lifecycle violations by `cmd_audit`.

---

## Database Recovery

- State DB: `factory\state\factory.db` (SQLite, WAL mode).
- Event log: `factory\state\events.jsonl` (JSONL, append-only).
- Back up before any risky operation: copy `factory\state\factory.db` and `factory\state\events.jsonl` to a safe local location.
- Never run `DROP` or `DELETE` on production data.
- Never delete historical records or reset the database.

---

## Safe Project Resumption

1. Identify the project ID: `python factory/core/cli.py status`
2. Resume: `python factory/core/cli.py resume --project proj_<id>`
3. Verify: `python factory/core/cli.py report --project proj_<id>`
4. Audit: `python factory/core/cli.py audit --project proj_<id>`

`resume` re-runs the lifecycle from `current_phase`; completed phases and tasks are not repeated.

---

## Duplicate Change Request Handling

1. Submit: `python factory/core/cli.py change "<request>" --project proj_<id>`
2. If a non-terminal change with the same project+description exists → recorded as resubmission, no duplicate.
3. If prior change was `analyzed`/`incorporated` → reprocessed.
4. Otherwise → new change ID created and processed.

Verified idempotent through actual database records.

---

## Escalation Procedure

Escalate to the human operator when:
1. A decision cannot safely be made by the factory (missing business-critical info, ambiguous requirement with materially different outcomes).
2. Required credentials are unavailable.
3. A destructive/irreversible action is outside authorized scope.
4. External approval is genuinely required.
5. An infrastructure or provider blocker is unresolvable after retry.

Record every intervention: timestamp, project ID, reason, blocking task, information requested, response, decision, impact. The factory can continue autonomously after the blocker is resolved.

---

## What NOT to Do

- Do not modify `factory/state/factory.db` directly.
- Do not delete historical project records to "clean up" inconsistencies.
- Do not reset the SQLite database.
- Do not weaken quality gates to obtain a passing result.
- Do not commit or push to git.
- Do not expose `NVIDIA_API_KEY` or reporter tokens in logs/reports.
- Do not install dependencies blindly.
- Do not estimate token usage or cost and present as measured data.
