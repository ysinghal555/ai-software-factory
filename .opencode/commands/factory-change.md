# /factory-change

Introduce a new requirement or change request into an active project.

Usage: /factory-change <request text>

Preserves the original request, assigns a change ID, performs impact analysis
(affected requirements/components/files/dependent tasks/regressions), updates
the requirements and task graph, identifies tests that must change and work
needing rework, and triggers regression testing for affected behavior.

Does NOT blindly restart completed work.

Executes: `python factory/core/cli.py change "<request>" [--project <id>]`
