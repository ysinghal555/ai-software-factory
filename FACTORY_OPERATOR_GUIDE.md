# AI Software Factory — Operator Guide

**Date:** 2026-12-11  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`  
**Model:** Nemotron 3.5 Super VL 120B A12B (NVIDIA NIM)  
**Platform:** Windows (PowerShell)

This guide explains how to operate the factory. All commands are Windows CMD/PowerShell compatible and run from the factory root directory.

---

## Prerequisites

| Item | Requirement | Verified |
|------|-------------|----------|
| Python | 3.12.10 | Yes (`...\AppData\Local\Programs\Python\Python312\python.exe`) |
| Node.js | v24 (optional, for Node projects) | Yes (`C:\Program Files\nodejs\node.exe`) |
| .NET | 10 (optional, for .NET projects) | Yes (`C:\Program Files\dotnet\dotnet.exe`) |
| `NVIDIA_API_KEY` | Set in environment (length 70) | Yes |
| `unittest` | Python stdlib (zero install) | Yes |
| `pytest` | Not installed (not required) | Not needed |

No `pip install` is required for the factory itself. Project test frameworks use Python stdlib `unittest` where applicable.

---

## Environment Setup

1. Open PowerShell or Windows CMD in the factory root:
   ```
   cd C:\Users\yash.singhal_coditas\ai-software-factory
   ```

2. Confirm `NVIDIA_API_KEY` is set (do NOT print the value):
   ```
   powershell -Command "if ($env:NVIDIA_API_KEY) { 'NVIDIA_API_KEY is set (' + $env:NVIDIA_API_KEY.Length + ' chars)' } else { 'NVIDIA_API_KEY NOT SET' }"
   ```

3. Confirm Python is available:
   ```
   python --version
   ```

---

## Model Configuration

- Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`
- Provider: NVIDIA NIM (`nvidia-nim`)
- Base URL: `https://integrate.api.nvidia.com/v1`
- API key: read from `NVIDIA_API_KEY` environment variable

Model selection is controlled by the OpenCode harness/session at runtime — not by editing `opencode.jsonc`. Do not change `opencode.jsonc` unless an actual configuration issue is identified.

The `opencode.jsonc` declares `provider.nvidia.models` as `nemotron-3.5-lightning-30b-a3b` and `nemotron-3-ultra-550b-a55b`; the `factory.model` field is `nemotron-3.5-super-vl-120b-a12b`. This is a declaration mismatch documented in `KNOWN_LIMITATIONS.md` but does not block operation because the harness controls the active model.

---

## Starting OpenCode

Start an OpenCode conversation session from the factory root. The factory operates within an OpenCode session; the standalone CLI (`python factory/core/cli.py`) runs phases inline with simulated execution honestly labeled, while real agent delegation occurs within a live OpenCode conversation session.

No separate "start factory" command is required — OpenCode loads the factory configuration from `opencode.jsonc` and agent/command definitions from `.opencode/`.

---

## Starting a New Project

### Option A — OpenCode slash command
```
/factory-build <problem statement> [repository path]
```

### Option B — Python CLI
```
python factory/core/cli.py build "<problem statement>" [repository path]
```

Examples:
```
python factory/core/cli.py build "Add a user login flow" ./workspaces/my-app
python factory/core/cli.py build "Create a CLI todo list with add, list, complete"
```

What happens:
1. A project ID (`proj_<hex>`) and isolated workspace under `workspaces/` are created.
2. The original problem statement is preserved verbatim in `PROBLEM_STATEMENT.txt`.
3. The full SDLC runs: intake → discovery → analysis → challenge → architecture → planning → implementation → review → QA → security/performance → validation → delivery.
4. Each phase has a quality gate that must pass with evidence before advancing.
5. No git commit or push is performed.

---

## Providing a Problem Statement and Repository

- **Problem statement:** A free-text description of what to build. Pass it as the `<problem>` argument.
- **Existing repository (optional):** Pass a repository path as the second argument. The factory will discover the codebase (languages, frameworks, manifests, tests, config), identify coding conventions, and run baseline tests before implementation. If no repo is provided, a new project is created.

The factory supports existing Python repositories (stdlib `unittest`) best. JavaScript/TypeScript, Java, Go, and .NET are detected by the Standards Discovery Engine but the factory does not force support for technologies it cannot safely handle; unsupported repositories are identified before destructive changes.

---

## Monitoring Progress

### Check status of all projects
```
python factory/core/cli.py status
```
Or for a specific project:
```
python factory/core/cli.py status --project proj_<id>
```

### Generate a structured progress report
```
python factory/core/cli.py report --project proj_<id>
```
Output is printed as JSON and also written to `workspaces\proj_<id>\progress_report.json`.

The report includes: project ID, name, status, current phase, problem statement, task counts (total/complete/failed/pending), quality gates, and recent events.

### Run an independent audit
```
python factory/core/cli.py audit --project proj_<id>
```
12 checks: lifecycle consistency, source files, requirements, acceptance criteria, test evidence, actual test suite (exit code), code review, quality gates, change history, git safety, secret exposure, change idempotency.

---

## Submitting a Change Request

### OpenCode slash command
```
/factory-change <request text>
```

### Python CLI
```
python factory/core/cli.py change "<request text>" [--project proj_<id>]
```

What happens:
1. The original request is preserved verbatim with a unique change ID (`chg_<hex>`).
2. Idempotency: if a non-terminal change request with the same project+description already exists, it is treated as a resubmission (audit trail recorded as `change_request_resubmitted`); no duplicate change is created.
3. The Change Request Engine performs impact analysis (affected requirements/components/files/dependent tasks/regressions), updates requirements + task graph, and triggers regression testing.
4. Duplicate task creation is prevented (checks existing task by `requirement_id`).
5. Change statuses: `received` → `analyzed` → `incorporated`/`implemented`.

Duplicate change requests are idempotent — verified through actual database records.

---

## Reviewing Delivery

### Validate a project (evidence-based)
```
python factory/core/cli.py validate --project proj_<id>
```
Requires: tasks complete, test execution evidence, all quality gates passed, all tasks code-reviewed, requirement traceability, no critical open defects, lifecycle consistency. Verdict: PASS / NOT VERIFIED / BLOCKED (never fabricated).

### Retrieve delivery artifacts
In the project workspace (`workspaces\proj_<id>\`):
- `PROBLEM_STATEMENT.txt` — original problem statement
- `project-profile.json` — discovered repository profile
- `project-standards.md` — discovered standards
- `requirements.md` — classified requirements
- `architecture.md` — technical design
- `delivery.json` — final delivery summary
- `progress_report.json` — structured progress report

### Test evidence
Actual test execution is performed against the project repository using the project's test framework (e.g., `python -m unittest discover tests -v`). Exit codes and test counts are recorded in the SQLite state (`test_results` table) and preserved as evidence.

---

## Retrieving Final Reports

| Report | Command / Location |
|--------|-------------------|
| Buildathon Readiness Report | `BUILDATHON_READINESS_REPORT.md` (factory root) |
| Factory Operator Guide | `FACTORY_OPERATOR_GUIDE.md` (factory root) |
| Failure Recovery Guide | `FAILURE_RECOVERY_GUIDE.md` (factory root) |
| Known Limitations | `KNOWN_LIMITATIONS.md` (factory root) |
| Final Verification Results | `FINAL_VERIFICATION_RESULTS.md` (factory root) |
| Phase 1 Discovery Report | `PHASE1_DISCOVERY_REPORT.md` (factory root) |
| Project progress report | `workspaces\proj_<id>\progress_report.json` |
| Factory state database | `factory\state\factory.db` (SQLite; do not modify directly) |
| Local event log | `factory\state\events.jsonl` (JSONL) |

---

## Safety Rules (never violated)

- No `git commit` or `git push` without explicit user authorization. (Not a git repo; no remote.)
- No destructive database commands (`DROP`, `DELETE` on production data).
- No secrets/tokens written to logs or reports.
- No blind dependency installation.
- Potato auth / Sunset UI applied ONLY to Coditas internal applications; never auto-injected into external/unknown projects.

---

## Windows CMD Command Quick Reference

```cmd
cd /d C:\Users\yash.singhal_coditas\ai-software-factory
python factory/core/cli.py init
python factory/core/cli.py build "Your problem statement" ./workspaces/my-app
python factory/core/cli.py status
python factory/core/cli.py report --project proj_<id>
python factory/core/cli.py validate --project proj_<id>
python factory/core/cli.py resume --project proj_<id>
python factory/core/cli.py change "Your change request" --project proj_<id>
python factory/core/cli.py audit --project proj_<id>
python tests/unit\factory_tests.py
```

---

## Escalation

Escalate to the human operator only for genuine blockers:
- Missing business-critical information.
- Unavailable required credentials.
- Destructive or irreversible action outside authorized scope.
- Ambiguous requirement with materially different outcomes.
- External approval genuinely required.
- Unresolvable infrastructure or provider blocker.

Every intervention is recorded with timestamp, project ID, reason, blocking task, information requested, resolution, and impact on execution.
