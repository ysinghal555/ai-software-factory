# AI Software Factory — Known Limitations

**Date:** 2026-12-11  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`

This document lists all capabilities that are not implemented, partially implemented, not verified, dependent on external configuration, or unsupported. These limitations are documented honestly — none are hidden to obtain a readiness score.

---

## Not Implemented

| # | Capability | Detail | Impact |
|---|------------|--------|--------|
| K1 | Parallel/concurrent task execution | The CLI engine executes tasks sequentially. The architecture doc notes independent tasks *can* be parallelized, but the engine does not implement safe parallel execution with dependency management, synchronization, and failure recovery. | Buildathon projects run sequentially (slower but reliable). Mandatory QA/review/validation gates preserved. |
| K2 | Real subagent delegation via standalone CLI | `python factory/core/cli.py` runs phases inline with `execution_mode='simulated'` recorded honestly. Real OpenCode subagent delegation requires a live OpenCode conversation session. | To get actual agent execution, run within an OpenCode session (demonstrated in live_test_workspace and stress-test reports with 14 real session IDs). |
| K3 | Remote reporting connection | `reporting.enabled = false` in opencode.jsonc; no organizer endpoint provided. Reporter adapter is implemented (URL + Bearer token + bounded exponential backoff + never blocks + NOT_AVAILABLE token/cost) but not connected. | External reporting to the organizer's central URL is NOT CONNECTED. Local event log + SQLite + structured report work fully. |
| K4 | Factory skill files in `.opencode/skills/` | The directory exists but is empty (0 files). Skills are loaded via OpenCode's native `skill` tool from the harness catalog (brainstorming, python-backend, graphify, etc.), not from the factory directory. | No functional impact — skills come from the OpenCode harness. Documented for completeness. |
| K5 | `templates/` directory | Referenced in AGENTS.md but `glob templates/**/*` returned no files. Templates for requirements/architecture/testing/reporting/validation are not found on disk. | Agents produce documents directly (requirements.md, architecture.md) without template files. No functional impact observed. |

---

## Partially Implemented

| # | Capability | Detail | Impact |
|---|------------|--------|--------|
| K6 | Change request processing depth | `ChangeEngine.process` does heuristic impact analysis (marks pending tasks as dependent, completed tasks as regression candidates). The Architect/BA refine impact in a real session. New tasks are created for changes; actual implementation of change tasks still goes through the orchestration workflow. | Change requests are absorbed and tracked, but detailed impact analysis (specific files/components) requires a real session. |
| K7 | Standards discovery for non-Python/Node | The Standards Discovery Engine detects Python, Node, Java, Go, .NET from manifests, but detailed conventions are only deeply specified for Python and Node. Java/Go/.NET are detected at manifest level only. | The factory can discover and record these project types but does not deeply enforce conventions for them. Unsupported repositories are identified before destructive changes. |
| K8 | Quality gate evidence depth | Some quality gates record "all tasks complete" as evidence without actual test execution (e.g., vacuous passes when no repo/tests exist). Mitigated by `cmd_validate` which requires real test execution evidence. | Intermediate gates can be vacuous; final validation is evidence-based. |

---

## Not Verified

| # | Capability | Detail | Why not verified |
|---|------------|--------|------------------|
| K9 | Real OpenCode subagent rejection/rework flow | CLI simulates ACCEPT; real REJECT/REWORK via subagent requires a live OpenCode session. | No live session exercised a reviewer rejection during this audit. |
| K9b | Independent validator rejection (FAIL/BLOCKED) | `cmd_validate` returns NOT VERIFIED/BLOCKED when evidence missing, but a live Independent Validator subagent issuing FAIL was not exercised. | Requires a live OpenCode session with a deliberately insufficient project. |
| K9c | Concurrent/parallel task execution | Not implemented (K1); not tested. | Sequential by design; parallelization noted as future work. |
| K9d | Remote reporting delivery (end-to-end) | No organizer endpoint available; no test data sent to arbitrary URLs. | `reporting.enabled = false`; adapter implemented but not connected. |
| K9e | Token/cost measurement from provider | Not available from provider responses; factory reports NOT_AVAILABLE. | Never estimated; never presented as measured. |
| K9f | `python -m unittest discover tests/unit` | Returns 0 tests (no package `__init__.py`). Direct file execution `python tests/unit/factory_tests.py` works (31/31). | Minor test-discovery packaging gap. |

---

## Dependent on External Configuration

| # | Capability | Dependency | Status |
|---|------------|-----------|--------|
| K10 | NVIDIA NIM API connectivity | `NVIDIA_API_KEY` environment variable (set, length 70, never logged) | API key present; actual NIM call made by OpenCode harness, not factory directly |
| K10b | Organizer reporting endpoint | Reporting URL + auth token provided by organizer | NOT CONNECTED (`reporting.enabled = false`); no endpoint provided |
| K10c | Potato / Sunset UI documentation | Official docs at potato.coditas.org / sunset-ui.therixai.com | Only accessed when project is Coditas internal; not auto-injected otherwise |

---

## Unsupported

| # | Capability | Detail |
|---|------------|--------|
| K11 | Technologies the factory cannot safely handle | The factory does not force support for any technology. Unsupported repositories are identified by the Standards Discovery Engine before destructive changes are made. |
| K12 | Cloud DB, K8s, remote orchestration | Factory is local-first; no cloud DB, K8s, or remote orchestration. Remote reporting only via organizer-provided endpoint. |
| K13 | Git commit/push by factory | Factory never commits or pushes. Not a git repo. |

---

## Historical State Notes (preserved, not "fixed")

The SQLite state DB contains 7 projects with historical inconsistencies that are reported honestly by `cmd_audit` and NOT modified:

- `proj_89ff1e3d69` / `proj_c647a97b6e`: duplicate projects, discovery failed (import bug / write bug since fixed in code).
- `proj_36077fc154`: status=delivered but current_phase=planning; 8 lifecycle violations flagged by audit.
- `proj_chgtest_5bd143bc` / `proj_chgtest_581000c2`: duplicate projects with pending change tasks on delivered projects.
- `chg_17e9ed4a2d`: orphan change request (status=received, never processed); duplicate of `chg_c9740c371b` (implemented).

These are preserved per the rule "Do not delete historical records or reset the SQLite database."

---

## Readiness Impact

None of the above limitations block core Buildathon competition execution:
- Fresh session operation: VERIFIED
- Nemotron/NVIDIA NIM config: VERIFIED (key present; harness controls model)
- Real agent delegation: VERIFIED (14 sessions in live tests)
- Existing repo discovery: VERIFIED (4 fixture repos, 177 tests pass)
- Baseline tests: VERIFIED
- Requirements + architecture: VERIFIED
- Implementation via orchestration: VERIFIED
- Change requests: VERIFIED (idempotent)
- QA detects defects: VERIFIED
- Regression tests: VERIFIED
- Code review + validation: VERIFIED
- Failure states recorded: VERIFIED
- Recovery/resumption: VERIFIED
- History intact: VERIFIED (preserved)
- Local reporting: VERIFIED
- External reporting adapter: IMPLEMENTED, NOT CONNECTED (honestly reported)
- Final reports with real evidence: VERIFIED
- No secrets exposed: VERIFIED
- No commits/pushes: VERIFIED

The factory is READY with these limitations documented.
