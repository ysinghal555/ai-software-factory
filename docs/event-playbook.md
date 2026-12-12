# Event playbook: a working app in about 2 hours

The factory wins on understanding, not on volume of code. Hidden acceptance tests (half the score)
are written from the problem statement, so the spec is the most valuable artifact.

| Minutes | Step | Output | Checked by |
|---|---|---|---|
| 0-5 | Setup + discovery | baseline of existing checks, project standards | `setup`, discovery |
| 5-20 | Understand (BA) | `SPEC.md`, `requirements.md`, `scenarios.md` | `check_spec`, requirements + scenarios gates |
| 20-30 | Plan | `architecture.md`, `tasks.json` (3-8 tasks, repo stack, no new libs) | architecture + task gates |
| 30-85 | Build, test first | code + one test per acceptance criterion | factory runs typecheck/tests itself |
| 85-100 | Review, QA, security, validation | review decision, QA suite, reports | gates; existing tests vs baseline |
| 100-110 | Ship | fresh-clone check, `FACTORY.md`, `factory-logs/`, push, board `done` | `ship` |
| after | New stories | GitHub issues -> change requests | `change --from-issues` |

Each step has a time budget (`phase_budget_minutes` in config). Past it, the agent is told to finish
with the safest default and log the assumption; gates are never skipped.

New instructions at any time: console project panel "New instruction for this project", or
`python factory/core/cli.py change --project <id> "<instruction>"`.

Skills (`.opencode/skills/`): ba-spec, repo-first, api-contract, test-first, sunset-ui,
minimal-change, event-rules.
