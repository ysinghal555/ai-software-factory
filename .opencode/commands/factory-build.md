---
description: Build a complete, tested, reviewed app from a problem statement with no human interaction
agent: factory-orchestrator
---

# /factory-build

Build this project end to end with the AI Software Factory, with no human interaction:

$ARGUMENTS

Follow the "Operating Procedure" in your agent instructions exactly. Start with
`python factory/core/cli.py build "<the problem statement above, verbatim>"`, then loop on
`python factory/core/cli.py next --project <id>` and carry out each action until it prints `STATUS: DONE`.
Do not stop, summarise or ask questions before that. (For a fully headless run, a person can instead use
`python factory/core/cli.py run "<problem>"`.)
