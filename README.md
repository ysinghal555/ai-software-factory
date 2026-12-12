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
- **Conditional standards** (Potato auth, Sunset UI only for Coditas internal apps)
- **Change Request Engine** (mid-run changes, versioned requirements, regression testing)
- **Observability & reporting** (local event log + pluggable remote adapter)
- **Quality gates** that block incomplete work
- **Failure recovery** (resume interrupted workflows)
- **Factory self-tests** (unit + real OpenCode integration tests)

## Quick start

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
