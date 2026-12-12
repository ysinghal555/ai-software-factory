---
name: event-rules
description: Buildathon rules that cost points if broken - board reporting, commit identity, freeze, fresh clone, logs. Use when running the factory at the event.
---

# Event rules (do not lose points)

- Report to the board: pipeline at start, heartbeat every 60 s, stage_change per stage, human_intervention for each human input, `done` when shipped (`python factory/core/cli.py board ...`).
- Only the factory commits, under its own git identity (`cli.py commit` / `ship`). No human commits after the reveal.
- Main must work from a fresh clone: install, DB reset, typecheck, test, build (`cli.py checks`, `ship` runs the fresh-clone check).
- An existing test failing at the freeze costs -10: compare with the baseline from `setup`.
- Keep `factory-logs/`, `FACTORY.md`, `INSTRUCTION.md` in the delivered repo (`ship` writes them).
- After `done`, new stories arrive as GitHub issues: `cli.py change --project <id> --from-issues`.
- Free / open-weight models only after the reveal. No secrets or organisation names in the repo.
- Time box: spec 15 min, plan 10, build 55, checks 15, ship 5. Past a budget: safest default, log it, move on.
