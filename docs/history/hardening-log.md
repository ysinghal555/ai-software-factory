# Factory hardening log (12 Dec 2026)

Every row is backed by a command that was actually run. Anything not run is marked **NOT VERIFIED**.

## Root cause of the escaped bug (proj_79c4fdb7a0, "I understand and acknowledge" did nothing)

| Finding | Evidence |
|---|---|
| Delivered by the dead simulated `engine.py`: 1 task `execution_mode=simulated`, evidence "implemented per acceptance criteria", QA gate passed on `passed=0 failed=0` | DB query on `factory/state/factory.db` |
| No UI testing existed at all; QA ran backend pytest only | workspace `tests/` |
| All 8 agents had no frontmatter, so they resolved as `primary` with `*: allow` | `opencode debug agents` |
| Second real defect in that app: `app.js` hard-codes `API_BASE = 'http://127.0.0.1:8000/api'` | found by the new browser crawler (ERR_CONNECTION_REFUSED on any other port) |

## Layer 1: automated tests (`python -m pytest -q tests/ tests/unit/factory_tests.py`)

| Check | Result |
|---|---|
| 25 new tests + 31 legacy tests | **56 passed** |
| `test_lifecycle`: all 12 phases with a real browser, pytest and a git bare remote; the unwired button is reintroduced | PASS. The static wiring check names `addBtn`, the crawler fails, the e2e test fails (1 failed). The defect is routed to frontend-engineer, the fix is verified and resolved, then delivered |
| Regression: code changed after QA sends the project back to QA | PASS |
| Reviewer edits code, so its review is invalidated (fingerprint guard) | PASS |
| Early `deliver` refused; invalid name refused; incomplete requirements refused with exact problems fed back | PASS |
| Factory Floor: pipeline first, ≥11 stage_change, exactly 1 `done`, nothing after it, every body ≤ 32 KB, the token never in the outbox | PASS |
| Commits: ≥10 incremental, all pushed (intake, phases, `feat(T*)`, `fix(DEF-*)`, delivery) | PASS |
| Audit chain verifies; tampering or deleting a line is detected; secrets redacted | PASS |
| Supervisor: 429 is retried, then the fallback model is used; stall leads to BLOCKED; naming falls back to a keyword slug | PASS |
| Legacy test that asserted PASS for a *simulated* task with evidence "done" was inverted: now refused | PASS |

## Layer 2: live environment checks

| Check | Command | Result |
|---|---|---|
| Readiness | `cli.py init` | 12/12 PASS |
| Agents: orchestrator primary (question denied), 7 subagents; reviewer and validator edit-scoped; QA tests-only; git commit/push denied (incl. `git -C … commit`) | `opencode debug agents` | PASS |
| `opencode.jsonc` has only valid keys; NVIDIA, Buildathon, Ollama and OpenAI-compatible providers resolve | `opencode debug config`, `opencode models` | PASS |
| Tool calling: Nemotron 3.5 Super | `cli.py models check --model nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | ok, 1 tool call, 7.0 s |
| Tool calling: second open model (Buildathon `qwen3-coder-next`) | `cli.py models check --model buildathon/qwen3-coder-next` | ok, 1 tool call, 12.3 s |
| Retro-audit of the old false delivery | `cli.py readiness/audit --project proj_79c4fdb7a0` | refused with 15 blockers; audit flags "marked delivered but delivery gates fail" |
| Defect found by the retro-audit: the factory's per-project audit file collided with the app's own `logs/audit.jsonl` | `audit-log --verify` | fixed: factory files moved to `.factory/` (commit 9abc467) |

## Layer 3: live autonomous runs

| Run | Result |
|---|---|
| 1. Todo web app, Nemotron Super, headless | Private repo `ysinghal555/personal-task-manager` created with a generated name and description. **Defect found live:** the orchestrator persona, given one step, ran the whole lifecycle itself. Fixed in db42f25; the run was killed mid-analysis and resumed (crash/resume test). See below. |
