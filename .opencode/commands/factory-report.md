# /factory-report

Generate the current structured progress report.

Includes: project ID, run ID, phase, status, current task, completed/pending/
failed tasks, running agents, blockers, test counts, defects, git state,
elapsed time, quality gate status, change requests, human interventions.

Executes: `python factory/core/cli.py report [--project <id>]`
