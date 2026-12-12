# Architecture Decision Record — AI Software Factory

## Overview

The AI Software Factory is a deterministic, local-first orchestration system built on OpenCode. It transforms a problem statement + (optional) existing codebase into a fully implemented, tested, reviewed, validated solution.

## Deterministic Orchestration

The model makes engineering decisions; the orchestration engine controls everything else.

- **State**: SQLite (`factory/state/factory.db`) — transactional, WAL mode, foreign keys.
- **Tables**: projects, phases, tasks, events, change_requests, quality_gate_results, test_results, defects, interventions.
- **Phase model**: intake → discovery → analysis → challenge → architecture → planning → implementation → review → QA → security/performance → validation → delivery. Each phase has a quality gate that must pass with evidence before advancing.
- **Task graph**: dependency-aware. A task is "ready" only when all dependencies are complete. Ready tasks are executed in order; independent tasks can be parallelized.
- **Evidence required**: A task/model claiming "complete" is NOT enough. Completion requires evidence recorded in state.

## Agent Organization

`.opencode/agents/*.md` — each agent has identity, purpose, responsibilities, boundaries, input, output, allowed tools, prohibited operations, acceptance criteria, reporting format.

- factory-orchestrator (primary) — owns the full lifecycle; delegates to specialists.
- business-analyst — requirements (CONFIRMED/VERIFIED/INFERRED/PROPOSED/UNKNOWN/BLOCKED).
- solution-architect — simplest justified design following repo conventions.
- backend-engineer / frontend-engineer — incremental implementation, file ownership.
- qa-engineer — runs project's real test framework.
- code-reviewer — independent review, accepts/rejects/reworks.
- independent-validator — final comparison vs problem statement + acceptance criteria.

Child subagents receive explicit context + file ownership; they do not share memory.

## Standards Discovery (conditional)

`factory/discovery/standards.py` produces project-profile.json + project-standards.md. Each standard has standard_id, description, evidence_source, applicability, verification_status, enforcement_mechanism.

- Potato auth + Sunset UI apply ONLY to organisation-internal applications.
- External/unknown projects: detect own standards, record uncertainty, never auto-inject organisation libs.

## Change Request Engine

`factory/change_management/engine.py` — absorbs mid-run changes: unique change ID, impact analysis (requirements/components/files/dependent tasks/regressions), versioned requirements, task-graph update, regression testing. Never restarts completed work blindly.

## Observability & Reporting

`factory/observability/reporter.py` — local JSONL + SQLite event log; pluggable remote adapter (organizer endpoint + token). Never blocks development if remote down; bounded exponential backoff retry; duplicate-safe event IDs; token never logged; token_usage/cost reported as NOT_AVAILABLE unless evidence-based.

## Safety

- No commit/push without explicit authorization.
- No remote push.
- No destructive DB commands.
- No secret logging.
- Git state reported but not pushed.

## Self-Tests

`tests/unit/factory_tests.py` — 19 tests covering state, task lifecycle, dependencies, phases, events, quality gates, defects, change requests, recovery, standards discovery (Python/unknown), observability (local recording, token not leaked, report structure). All pass.

## Simulation (Buildathon Section 17)

Run against `simulation/fixture-app` (real Python repo with unittest suite):
1. Existing repo supplied ✓
2. Feature: priority levels + list filtering ✓
3. Repository inspected first ✓
4. Standards discovered (project-profile.json, project-standards.md) ✓
5. BA requirements produced ✓
6. Architect plan ✓
7. Developer task assigned ✓
8. Implementation ✓
9. Real tests execute (unittest) ✓
10. Independent review ✓
11. Mid-run change request: "add due dates" ✓
12. Impact analysis ✓
13. Task graph updated ✓
14. Regression testing (10 → 11 tests, all pass) ✓
15. Progress reporting ✓
16. Final validation PASS ✓
17. Delivery ✓
Defect injected (priority filter bug), found by QA, fixed by developer, retested, regression confirmed ✓
