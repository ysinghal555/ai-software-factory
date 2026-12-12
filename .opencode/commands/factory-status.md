---
description: Show projects, phase, tasks, tests, defects, commits and reporting status
agent: factory-orchestrator
---

# /factory-status

Run `python factory/core/cli.py status $ARGUMENTS` (add `--project <id>` for full detail) and summarise it:
phase, current activity, task counts, latest unit/e2e/UI-check results, open defects, commits pushed,
human interventions, repo link.
