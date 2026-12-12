# AI Software Factory

A reusable, production-oriented, autonomous AI software factory built on OpenCode.

## What it does

Accepts a problem statement and an (optional) existing codebase, then autonomously executes the full software development lifecycle:

1. Intake — project ID, isolated workspace
2. Codebase discovery — inspect architecture, deps, tests, standards
3. Business analysis — requirements document (CONFIRMED/VERIFIED/INFERRED/PROPOSED/UNKNOWN/BLOCKED)
4. Requirement challenge — positive/negative/boundary/failure scenarios
5. Architecture — simplest justified design following repo conventions
6. Implementation planning — dependency-aware task graph with file ownership & acceptance criteria
7. Implementation — incremental, test-driven, evidence-recorded changes
8. Code review — independent reviewer rejects defective changes
9. QA — unit, integration, API, user-journey, negative, boundary, concurrency tests
10. Security & performance review
11. Independent validation — compares final output vs. problem statement & acceptance criteria
12. Delivery — working app, tests, docs, defect report, traceability, validation report

## Key capabilities

- **Deterministic orchestration** (state + task graph in SQLite)
- **Project Standards Discovery Engine** (project-profile.json + project-standards.md)
- **Conditional standards** (Potato auth, Sunset UI only for organisation-internal apps)
- **Change Request Engine** (mid-run changes, versioned requirements, regression testing)
- **Observability & reporting** (local event log + pluggable remote adapter)
- **Quality gates** that block incomplete work
- **Failure recovery** (resume interrupted workflows)
- **Factory self-tests** (unit + real OpenCode integration tests)

## Event run (progress board, push to main)

```powershell
copy .env.example .env          # fill in model, repo, board URL/token
python factory/core/cli.py board ping
.\run-factory.ps1 -ProblemFile .\problem.md
```

Heartbeat every minute from its own process, `done` at the end, commits and pushes to `main`
under the factory's git identity, picks up new GitHub issues, follows the UI kit's agent rules.
See [INSTRUCTION.md](INSTRUCTION.md).

## How to start (web console)

From `ai-software-factory/`:

```powershell
.\console\start-console.ps1
```

Open http://127.0.0.1:8765, pick a model, optionally enter an API key, type a problem statement and press **Build**.
After changing anything in `console/web`, start it with `-Rebuild`.

Without the console, the same build from a terminal:

```powershell
.\run-factory.ps1 "/factory-build <problem statement>"
```

## Local setup (what was done to make it runnable)

Done once on this machine (2026-12-12). Repeat on a new machine.

1. **Prerequisites:** Python 3.12, Node 24, OpenCode CLI (`opencode --version` → 2.5.x). The factory itself needs no pip packages; the console API uses `fastapi`, `uvicorn`, `httpx`, `pytest`.
2. **NVIDIA key and model** as Windows user environment variables (key from build.nvidia.com):
   ```powershell
   setx NVIDIA_API_KEY "nvapi-..."
   setx NVIDIA_MODEL "nvidia/nemotron-3.5-super-vl-120b-a12b"
   ```
   Open a new terminal afterwards. `run-factory.ps1` and the console also read these when the terminal is older than the variables.
3. **Model id for OpenCode** is `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` (provider `nvidia` + NVIDIA's own id). `run-factory.ps1` builds it from `NVIDIA_MODEL`; the short form fails with "Model unavailable".
4. **OpenCode runs with `--standalone`.** The shared background service started before the key existed and returned HTTP 401.
5. **Sunset UI registry token** in `%USERPROFILE%\.npmrc` (token from the npm.therixai.com setup page; it lasts 30 days):
   ```
   @coditas-ai:registry=https://npm.therixai.com/
   //npm.therixai.com/:_authToken=<token>
   ```
6. **Check:**
   ```powershell
   python factory/core/cli.py init           # ends with "Factory is READY."
   python tests/unit/factory_tests.py        # factory self-tests
   cd console/api; python -m pytest -q       # console API tests
   ```

## Where to check what

| What | Where |
|---|---|
| Web console | http://127.0.0.1:8765 |
| Console API (JSON) | http://127.0.0.1:8765/api/projects, `/api/models`, `/api/builds` |
| Console API docs | http://127.0.0.1:8765/docs |
| Projects the factory built | `workspaces\<project id>\` (code, `requirements.md`, `architecture.md`, `delivery.json`) |
| Factory state (projects, tasks, gates, tests) | `factory\state\factory.db`; `python factory/core/cli.py status` |
| Logs of builds started from the console | `console\logs\<build id>.log` |
| Logs of `run-factory.ps1` runs | `factory\state\logs\` |
| OpenCode's own log | `%USERPROFILE%\.local\share\opencode\log\opencode.log` |
| Agents and slash commands | `.opencode\agents\`, `.opencode\commands\` |
| Console code | `console\api\main.py`, `console\web\src\App.jsx` |
| Sunset UI rules | `console\web\node_modules\@coditas-ai\sunset-ui\llms.txt` |
| Model keys / NVIDIA account | https://build.nvidia.com |
| Sunset UI registry token | https://npm.therixai.com |
| Upstream repo | https://github.com/ysinghal555/ai-software-factory |

## Quick start (CLI)

`cli.py build` only sets up a project (ID, workspace); the real work happens in OpenCode via `run-factory.ps1` or the console.

From `ai-software-factory/`:

```powershell
# 1. Validate factory readiness
python factory/core/cli.py init

# 2. Build a new project from a problem statement
python factory/core/cli.py build "Your problem statement here" ./workspaces/my-app

# 3. Check status
python factory/core/cli.py status

# 4. Generate a report
python factory/core/cli.py report
```

Or use the OpenCode slash commands in `.opencode/commands/`.

## Environment

- Model: Nemotron 3.5 Super VL 120B A12B via NVIDIA NIM (NVIDIA_API_KEY required)
- Node 24, Python 3.12, .NET 10 available
- Local-first; no cloud DB/K8s/remote orchestration required

See `ENVIRONMENT_DISCOVERY.md` for the full environment report.
