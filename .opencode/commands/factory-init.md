---
description: Validate factory readiness: agents, config, model, tools, GitHub, reporting
agent: factory-orchestrator
---

# /factory-init

Run `python factory/core/cli.py init $ARGUMENTS` and show the result.
For every FAIL line, explain the fix. To prove a model can drive the factory (real tool call), also run
`python factory/core/cli.py models check` (add `--model provider/model` to test another model).
