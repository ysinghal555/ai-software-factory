---
description: Introduce a change request into an active or delivered project
agent: factory-orchestrator
---

# /factory-change

Record the change request: `python factory/core/cli.py change "$ARGUMENTS"` (add `--project <id>` if needed).
The factory versions it, reopens analysis, and re-runs every later gate, including regression tests.
Then continue the Operating Procedure loop on `python factory/core/cli.py next` until `STATUS: DONE`.
