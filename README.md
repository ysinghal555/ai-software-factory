# AI Software Factory

A local-first, model-agnostic factory. It takes a problem statement and an optional existing
repository, and delivers a working application that has been implemented, tested,
reviewed and independently validated. It runs with **no human in the loop** unless a
decision truly needs one.

## At a glance

| | |
|---|---|
| **What it is** | An autonomous "software team in a box": give it a problem statement, get back a tested, reviewed, pushed app. |
| **Who does the work** | Specialist AI agents (analyst, architect, engineers, reviewer, QA, security, validator) run as real OpenCode subagents on open-weight models (Nemotron 3.5 Super via NVIDIA NIM, with open fallbacks). |
| **What keeps it honest** | A deterministic Python state machine. No phase passes on the model's word: the factory runs the tests, the browser checks and the reviews itself. |
| **Start it** | `.\run-factory.ps1 -ProblemFile .\problem.md` (or `python factory/core/cli.py run "<problem>"`) |
| **Watch it** | Live progress board (heartbeat every 60 s), web console at `http://127.0.0.1:8765`, logs in `console/logs/` and `workspaces/<id>/.factory/logs/`, `cli.py status --project <id>` |
| **Output** | A new GitHub repo with one commit per verified step, plus requirements, architecture, test, security and validation reports. |
| **Secrets** | Only from environment variables; redacted from every log; every commit is secret-scanned. Copy `.env.example` to `.env`. |

**The model decides the engineering; code decides the process.** OpenCode agents write
requirements, designs, code and tests. A deterministic state machine
(`factory/core/lifecycle.py`) decides when a phase is done. It decides from real evidence:
files on disk, test runs the factory executes itself, review records and a real browser.

## Quick start

```powershell
python factory/core/cli.py init                         # readiness: agents, config, model, tools, GitHub
python factory/core/cli.py models check                 # prove the model can make tool calls
python factory/core/cli.py run "A web app to manage personal tasks ..."   # fully autonomous
python factory/core/cli.py status --project <id>
python factory/core/cli.py run --resume --project <id>  # resume after a crash or restart
```

Inside the OpenCode TUI, `/factory-build <problem>` drives the same state machine.

## Event run (progress board, push to main)

```powershell
copy .env.example .env          # fill in model, repo, board URL/token
python factory/core/cli.py board ping
.\run-factory.ps1 -ProblemFile .\problem.md
```

Heartbeat every minute from its own process, `done` at the end, commits and pushes to `main`
under the factory's git identity, picks up new GitHub issues, follows the UI kit's agent rules.
See [INSTRUCTION.md](INSTRUCTION.md).

## Web console

A one-page front door (Sunset UI, no login): pick a model, optionally paste a key, type a problem statement, Build.
It lists projects with phases, tasks, gates, tests, the live log and the final report, and takes change requests.

```powershell
.\console\start-console.ps1      # then open http://127.0.0.1:8765  (-Rebuild after UI changes)
```

| What | Where |
|---|---|
| Console / API docs | http://127.0.0.1:8765, http://127.0.0.1:8765/docs |
| Console code | `console/api/main.py` (tests `console/api/test_main.py`), `console/web/src/App.jsx` |
| Builds started from the console | `console/logs/<build id>.log` |
| Built projects | `workspaces/<id>/` (agent logs in `.factory/logs/`) |

One-time setup on a machine:

1. Python 3.12, Node 24, OpenCode CLI 2.5+; `pip install fastapi uvicorn httpx pytest` for the console.
2. Keys as user env vars, then a new terminal: `setx NVIDIA_API_KEY "nvapi-..."` (build.nvidia.com), `setx BUILDATHON_LLM_API_KEY "..."`.
3. Sunset UI registry (from the registry's setup page): `setx SUNSET_REGISTRY "https://<registry-host>/"`, and the
   token in `%USERPROFILE%\.npmrc`: `//<registry-host>/:_authToken=<token>`. `console/web/.npmrc` reads `SUNSET_REGISTRY`.
4. Check: `python factory/core/cli.py init`, `python -m pytest -q tests console/api`.

## How a run works

```
run -> Supervisor loop:  action = lifecycle.next(project)
          run       -> the factory executes its own command (task import, qa run, deliver)
          delegate  -> opencode run --agent <specialist> --model M  (explicit, self-contained instruction)
                       then the factory verifies the result itself
          self      -> orchestrator decision (e.g. project name)
       until DONE | BLOCKED | WAITING_HUMAN  (budgets + stall detection; never loops forever)
Heartbeat sidecar (separate process, every 60 s) -> Factory Floor
```

The 12 phases are: intake, discovery, analysis, challenge, architecture, planning,
implementation, review, qa, security_performance, validation, delivery.

| Gate | Evidence the factory checks itself |
|------|------------------------------------|
| analysis / challenge | `requirements.md` has an interface, classified REQ-ids, acceptance criteria, UI workflows and traceability. `scenarios.md` covers every REQ with positive, negative, boundary and failure cases. |
| architecture / planning | `architecture.md` has all 8 sections. `factory.json` holds the start and health commands. `tasks.json` covers every REQ and has no dependency cycles. |
| implementation | For each task: `task submit` makes the factory run the unit tests (0 collected counts as a failure). A code review is then recorded against an unchanged code fingerprint. **ACCEPT** commits and pushes the task. |
| review | A whole-project review returns ACCEPT. |
| qa | Unit tests, Playwright e2e tests, the static UI wiring check (dead buttons) and a browser crawler that clicks every control. Failures become defects, which are routed to the right engineer, fixed, then re-verified. |
| security_performance | A deterministic scan (secrets, hard-coded localhost URLs, injection patterns) plus the reviewer's `SECURITY_REVIEW.md`. |
| validation | The independent validator's `VALIDATION_REPORT.md` maps the problem statement and every REQ to executed evidence. |
| delivery | `deliver` is the **only** code path to `delivered`. Every gate is re-checked against the current code. |

If the code changes after QA, the project goes back to QA automatically.

## Models (any open model)

Pass `--model provider/model`, or set the `FACTORY_MODEL` env var, or edit `factory/config.json`.
Providers are registered in `opencode.jsonc`:

- NVIDIA NIM (`NVIDIA_API_KEY`)
- Buildathon (`BUILDATHON_LLM_API_KEY`)
- Ollama (local)
- any OpenAI-compatible server (`OPENAI_COMPAT_BASE_URL`, `OPENAI_COMPAT_API_KEY`)

`models check` proves a model makes real tool calls. Provider errors are retried with backoff, and after that the factory switches to `fallback_models`.

## Git: commits like a team

Each project gets a **new private GitHub repo** with a meaningful, validated name, created
through the `gh` keyring login. There's one commit per phase artifact, accepted task and
verified fix, each pushed as it happens. Every commit is secret-scanned first. Agents are
denied `git commit` and `git push`; only the factory commits, and only after verification.

## Factory Floor reporting

Set `FACTORY_FLOOR_URL` and `FACTORY_FLOOR_TOKEN` (env only). The factory sends:

- `pipeline` at start;
- `stage_change` on every phase change;
- a `heartbeat` every 60 s from a detached sidecar, with stage, status, now, progress, tests, agents, interventions, links and per-model usage;
- exactly one `done`.

Rules from the guide are enforced: 25 messages/min, 32 KB, `now` ≤ 200 chars, ≤ 5 links, a 5 s timeout, and the factory never crashes because of reporting.
`tests/mock_floor_server.py` is a local server that checks every rule.

## Audit

Everything is logged to a SHA-256 hash-chained JSONL, with secrets redacted:

- `factory/state/audit.jsonl` for the whole factory;
- `workspaces/<id>/.factory/logs/audit.jsonl` for each project.

Each project also keeps raw agent transcripts in `.factory/logs/opencode/` and test logs in `.factory/logs/tests/`.
Verify with `cli.py audit-log --verify --project <id>`, or run the full independent audit with `cli.py audit --project <id>`.

## Tests

```powershell
python -m pytest -q tests/ tests/unit/factory_tests.py
```

`tests/test_lifecycle.py` runs all 12 phases with a real browser and git remote. It
reproduces the unwired-button bug that escaped the old factory, and proves the bug is
caught, fixed and verified before delivery.
