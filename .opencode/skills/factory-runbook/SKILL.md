---
name: factory-runbook
description: The operating loop for the AI Software Factory - ask the state machine for the next action, do exactly that, let the factory verify it. Use when driving or resuming a factory project.
---

# Factory runbook

`F` = `python factory/core/cli.py`, run from the factory root.

1. Start: `F build "<problem>"` (or headless: `F run "<problem>"`, which does all of this for you).
2. Loop: `F next --project <id>`
   - `run`: execute the printed commands.
   - `delegate`: hand the exact INSTRUCTION to the named subagent. Subagents share no memory,
     so pass everything. Afterwards run the `THEN RUN` commands.
   - `self`: decide yourself (for example the project name).
   - `DONE`, `BLOCKED` or `WAITING_HUMAN`: stop and report.
3. Evidence commands (the factory runs and verifies these; never report results yourself):
   - `F task submit --task T`: runs the unit tests; on success the task is ready for review.
   - `F review record [--task T] --decision ACCEPT|REJECT --notes "..."`: ACCEPT commits and pushes.
   - `F qa run`: unit tests, e2e tests, UI wiring check and browser crawl. Failures become defects.
   - `F defect submit --defect D`: re-verifies the fix and resolves the defect only if checks pass.
   - `F deliver`: the hard gate, and the only way a project becomes delivered.
4. Never ask the user. Record assumptions as INFERRED requirements. Escalate
   (`F escalate --reason`) only for missing credentials, a legal or clinical decision with no
   safe default, or a destructive operation.
5. Never `git commit` or `git push` yourself; the factory does it after verification.
