---
description: Evaluate the independent-validation gate and list remaining delivery blockers
agent: factory-orchestrator
---

# /factory-validate

Run `python factory/core/cli.py validate $ARGUMENTS` and report the gate result and every delivery blocker.
If the validation phase is current, continue with `python factory/core/cli.py next` as in the Operating Procedure.
