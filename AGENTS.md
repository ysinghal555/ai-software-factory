# AI Software Factory — Project Instructions (AGENTS.md)

## Purpose

This repository contains the **Autonomous AI Software Factory** — a reusable, local-first, deterministic orchestration system that takes a problem statement and an existing (or new) codebase and delivers a fully implemented, tested, reviewed, and validated software solution.

The factory is itself a software project. It must be built to the same standards it enforces on application projects.

## Core Principles

1. **Discover before implementing.** Inspect the supplied repository and its standards (README, AGENTS.md, package manifests, tests, CI, lint config) before planning. Never replace an existing architecture without a documented reason.
2. **Deterministic orchestration.** The model makes engineering decisions; the orchestration engine controls workflow transitions, task states, dependencies, quality gates, retries, and reporting. A model saying "complete" is not enough — a task is complete only when deliverables and evidence exist.
3. **Agent contracts.** Every agent has a unique identity, purpose, responsibilities, boundaries, input, output, allowed tools, prohibited operations, and acceptance criteria.
4. **Real subagent execution.** Specialist work is delegated to real OpenCode subagents with explicit context, file ownership, and acceptance criteria. Child sessions do not share memory — pass all needed context.
5. **Self-testing.** The factory tests its own changes. Quality gates block incomplete work. Independent validation compares final output against the original problem statement.
6. **Change requests.** Mid-run requirements are absorbed via a Change Request Engine without restarting the project. Versioned requirements, impact analysis, task-graph updates, regression testing.
7. **Local-first, open-weight.** Runs on the local machine with the provided model (Nemotron 3.5 Super VL 120B A12B via NVIDIA NIM). No cloud DB, K8s, or remote orchestration. Remote reporting only via organizer-provided endpoint.
8. **Git safety.** Never commit or push without explicit authorization. Never destructive DB operations. Never leak secrets.
9. **Standards are conditional.** Potato (the organisation auth) and Sunset UI (the organisation UI) apply only when the project is a organisation-internal application. External/unknown projects discover and record their own standards.

## Directory Structure

```
ai-software-factory/
  AGENTS.md               <- this file (project constitution)
  README.md               <- startup & operational instructions
  opencode.jsonc          <- factory OpenCode config
  ENVIRONMENT_DISCOVERY.md <- Section 2 environment report
  .opencode/agents/*.md   <- agent definitions (orchestrator + specialists)
  .opencode/commands/*    <- slash commands (/factory-init, /factory-build, ...)
  .opencode/skills/       <- reusable skills
  factory/                <- orchestration engine source (Python)
  templates/              <- requirements, architecture, testing, reporting, validation templates
  tests/                  <- factory's own automated tests
  workspaces/             <- isolated per-project workspaces (gitignored state/logs)
  docs/                   <- architecture & decision records
```

## Factory Commands

| Command | Purpose |
|---------|---------|
| `/factory-init` | Validate factory readiness (config, model, agents, permissions, skills, commands, state, tooling) |
| `/factory-build <problem> [repo]` | Start a new project: run the full SDLC (intake → delivery) |
| `/factory-status` | Show active projects, phases, tasks, blockers, tests, defects, time, reporting status |
| `/factory-validate` | Run final requirement & quality validation against the problem statement |
| `/factory-report` | Generate the current structured progress report |
| `/factory-resume` | Recover and resume an interrupted project |
| `/factory-change <request>` | Introduce a change request into an active project |
| `/factory-audit` | Run an independent project audit |

## How to Run

Commands in `.opencode/commands/` drive the deterministic control plane `factory/core/cli.py`.

```
python factory/core/cli.py init
python factory/core/cli.py run "<problem>" [repo] [--model provider/model]   # fully autonomous
python factory/core/cli.py next --project <id>                               # single next action
```

## Git Safety

- `workspaces/`, `factory/state/` and logs are gitignored in this repository.
- **Factory repository:** do not commit or push without explicit user authorization.
- **Generated projects:** the user has authorized the factory to create one new *private*
  GitHub repository per project (owner in `factory/config.json`) and to commit and push
  after every verified step (phase artifact, accepted task, verified fix). Only the factory's
  publisher commits: agents are denied `git commit`/`git push`. Every commit is
  secret-scanned. The factory never force-pushes or rewrites history.
- Secrets come from environment variables only; they are redacted from every log.
- Event runs (`/factory-event`, started by `run-factory.ps1 -ProblemFile`) are authorized to commit and push to `main` of the target repo, only via `cli.py commit` / `cli.py ship`, under the factory's own git identity from `.env`.

## Standards Reference

- organisation-internal app → Potato authentication (<auth-docs-host>) + Sunset UI (<ui-kit-docs-host>), when applicable.
- External client app → detect client-specific standards; do not inject organisation libraries.
- Unknown project → discover, record uncertainty, ask only when a mandatory decision is missing.
