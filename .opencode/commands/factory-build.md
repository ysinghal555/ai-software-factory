# /factory-build

Start a new software project from a problem statement and deliver a real,
working application through OpenCode subagent orchestration.

Usage: /factory-build <problem statement> [repository path]

## Responsibility (this command)

`/factory-build` is the entry point to **real orchestration**. It does NOT run
a simulated lifecycle. The Factory Orchestrator (the OpenCode conversation
model) performs the SDLC by delegating to live subagents; this command's CLI
equivalent (`python factory/core/cli.py build`) performs **project setup only**
(create project ID, isolated workspace, preserve the problem statement
verbatim, initialize phases). All engineering evidence is produced by real
subagents and recorded in SQLite.

## Expected orchestration flow (OpenCode session)

1. **Intake / setup** — Project ID, isolated workspace under `workspaces/`,
   original problem statement preserved verbatim in `PROBLEM_STATEMENT.txt`.
2. **Discovery** — Orchestrator delegates repository inspection; Business
   Analyst / Solution Architect produce `project-profile.json` and
   `project-standards.md` (conditional standards: Potato auth + Sunset UI only
   for organisation-internal apps).
3. **Analysis** — Business Analyst produces `requirements.md` with classified
   requirements (CONFIRMED/VERIFIED/INFERRED/PROPOSED/UNKNOWN/BLOCKED) and a
   traceability matrix.
4. **Challenge** — Positive / negative / boundary / invalid / permission /
   concurrency / recovery scenarios explored.
5. **Architecture** — Solution Architect produces `architecture.md` (simplest
   justified design following repo conventions) + task decomposition input.
6. **Planning** — Orchestrator creates a dependency-aware task graph in SQLite:
   task ID, requirement ID, description, agent, `execution_mode=REAL`,
   dependencies, file ownership, acceptance criteria, test strategy.
7. **Implementation** — Backend Engineer / Frontend Engineer subagents implement
   real source files + unit tests in the workspace, run tests, return diff
   summaries and test results. Each task completed only with REAL evidence.
8. **Review** — Code Reviewer subagent independently reviews each implemented
   task's diff → ACCEPT / REJECT / REWORK. REJECT/REWORK returns to the
   engineer (rework cycle).
9. **QA** — QA Engineer subagent runs the project's actual test command; records
   command, exit code, passed/failed counts, output as `test_results` evidence;
   creates defects for failures.
10. **Security/performance** — documented review with findings.
11. **Validation** — Independent Validator subagent compares the final
    implementation against the verbatim problem statement, requirements, and
    acceptance criteria; issues PASS / FAIL / BLOCKED verdict.
12. **Delivery** — `delivery.json` assembled (working app, tests, docs,
    traceability, validation report); `status='delivered'` only after all
    mandatory REAL gates pass.

## Execution modes (enforced)

- `REAL` — task executed by a live OpenCode subagent with evidence. Satisfies
  mandatory delivery gates.
- `SIMULATED` — planned but not executed by a real agent. Never satisfies a
  mandatory REAL delivery gate.
- `NOT_VERIFIED` — insufficient evidence.

A phase is complete only when its gate passes with REAL evidence persisted in
SQLite. Simulated execution cannot produce a false REAL delivery.

## Git safety

Does NOT commit or push to git. No remote operations.

## CLI equivalent (setup only)

`python factory/core/cli.py build "<problem>" [repo]`

Creates the project and returns "READY for orchestration." The remaining SDLC
is executed within an OpenCode session by the Factory Orchestrator delegating
live subagents.
