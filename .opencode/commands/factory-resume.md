---
description: Resume an interrupted project from its recorded state
agent: factory-orchestrator
---

# /factory-resume

Resume the project (default: most recent; or the id in: $ARGUMENTS).
1. `python factory/core/cli.py heartbeat start --project <id>` (restarts the 60 s Factory Floor heartbeat).
2. Continue the Operating Procedure: loop on `python factory/core/cli.py next --project <id>` until `STATUS: DONE`.
State, tasks, tests and commits are recorded, so completed work is never redone.
(Headless alternative: `python factory/core/cli.py run --resume --project <id>`.)
