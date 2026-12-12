---
name: event-factory
description: Use when working on, running, checking or changing this AI software factory for the event day - progress-board reporting (pipeline / heartbeat / done), event rules, hand-in, run steps, or "is the factory OK against the guidelines". All work happens in this repo (ai-software-factory) only.
---

# Event factory

This repo (`ai-software-factory`) is THE factory. Create and change files here only.

## Event rules (must always hold)

1. Build the factory with anything. **After the reveal: free or open-weight models only** (no Claude, no Opus). Model = one `.env` line (`FACTORY_OPENCODE_MODEL`, provider in `opencode.jsonc`).
2. **Hands off after the reveal**: people only watch, restart, answer questions (`cli.py answer`). Never write code, edit files or commit by hand -> disqualified.
3. **Only the factory commits**, with its own git name (`FACTORY_GIT_NAME/EMAIL`), via `cli.py commit` / `cli.py ship`.
4. **`main` at the freeze is final**; must work from a fresh clone (install, DB reset, test, build) -> `FACTORY_FRESH_CLONE_CHECK=true`.
5. **Break nothing**: every test already in the repo passes at the freeze, else -10. Baseline in `setup`, `checks` flags only NEW failures.
6. **Report**: `pipeline` at start, heartbeat every 60 s (3 min silence = STALLED), **`done` at the end (compulsory)**.
7. Ask when unsure or decide on purpose, and write it down (`cli.py ask` / `cli.py decide`) - judgement is scored.
8. Trail: `factory-logs/` (agent logs + prompts) and `FACTORY.md` in the target repo.
9. **Public factory repo: no organiser or client name anywhere** (files, commit messages, git emails, config, prompts). Scan before any commit: `git grep -niE "<org>|<client>"` must be empty.

Scoring: 50 hidden browser tests (backend + frontend), 15 factory (alone, self-tested, cost - read from git, FACTORY.md, logs), 15 new stories (GitHub issues during the run), 10 quality, 10 judgement.

## Target app (revealed on the day)

pnpm 10 workspace, TypeScript: API = Node 22, Fastify 5, Drizzle, Zod, JWT; Web = React 19, Vite 7, React Router 7, TanStack Query 5, **Sunset UI**; PostgreSQL 17 via Docker Compose; Vitest 4 + Testing Library; CI = install, type check, test, build.

**Sunset UI**: every new screen uses it; kit components are never restyled. Agent rules ship in the package: root `llms.txt`/`llms-full.txt`, `agents/rules.md`, `setup.md`, `global.md`, `icons.md`, and one `agents/components/<name>.md` per component -> `cli.py ui-rules`. Guard: `cli.py ui-guard` (sealed props className/style/asChild/render, token overrides, theme imports, foreign kits/icons, plus the kit's ESLint plugin `<scope>/sunset-ui/eslint` when the repo uses it or `FACTORY_CMD_UI_LINT` is set). Peers: react/react-dom ^19.2, recharts ^3.8. Env: `FACTORY_NPM_SCOPE` + `FACTORY_NPM_REGISTRY`; `setup` adds the scope line to the repo `.npmrc` and blocks if `~/.npmrc` has no token. CI uses the organisers' secret, never the personal token. Private registry token lives in `~/.npmrc` only. The kit is NOT on public npm: the unscoped public `sunset-ui` is an unrelated 2018 Vue library and must never be installed (`ui-guard` blocks it). Its docs site needs a company sign-in; the rules to follow are the `llms*.txt` files inside the installed package.

## Progress board API

`POST $FACTORY_REPORT_URL` (`http://SERVER:8787/v1/events`), `Authorization: Bearer $FACTORY_REPORT_TOKEN`, JSON <= 32 KB, <= 30 msgs/min.
- `type`: heartbeat | pipeline | stage_change | human_intervention | artifact | done (only `type` required; omitted fields keep last value)
- `stages` (1-20 names, <=30 chars, no repeats), `stage` (must be in stages), `status`: working | blocked | waiting_on_human | done
- `now` (<=200 chars, big screen), `message`, `progress {done,total}`, `tests {passed,failed}`, `agents_active`, `human_interventions` (running total, honest), `links` (<=5; `deploy` = LIVE badge, `repo`), `usage {llm_calls, by_model:[{model,input_tokens,output_tokens,cache_read_tokens,cost_usd}]}` - running totals since start.
- Answers: 202 ok, 400 `problems` list, 401 token, 429 rate. First `done` = finish time; `status: working` after done clears it until the next done.
- Never let reporting crash the factory: catch errors, ~5 s timeout.

Implemented in `factory/floor/` (stdlib only): `board.py` (messages, shared status `factory/state/board.json`, totals kept across restarts, usage from `opencode stats`), `monitor.py` (heartbeat process outside the agent).

## Where things are

| What | Where |
|---|---|
| Settings | `.env` (template `.env.example`), loaded by `factory/floor/config.py` and `run-factory.ps1` |
| Event commands | `python factory/core/cli.py board|setup|checks|ui-rules|ui-guard|browser|ask|answer|questions|decide|stuck|commit|revert|issues|ship` (`factory/floor/commands.py`) |
| Agent protocol | `.opencode/commands/factory-event.md`, agents in `.opencode/agents/` |
| Launcher | `run-factory.ps1 -ProblemFile problem.md` |
| Run docs | `INSTRUCTION.md` |
| Tests | `python -m pytest tests/unit/factory_tests.py tests/unit/floor_tests.py -q` |

## Run steps

1. `copy .env.example .env`, fill model + key, repo URL + token, board URL + team token, app URL.
2. `python factory/core/cli.py board ping` -> both 202. `python factory/core/cli.py board reset` before the real run.
3. At the reveal: save the problem as `problem.md`, run `.\run-factory.ps1 -ProblemFile .\problem.md`.
4. Answer questions: `python factory/core/cli.py questions`, `python factory/core/cli.py answer <id> "<text>"`.
5. Agent stopped before done -> run step 3 again (restart is counted as a human intervention).

## When changing the factory

- Keep `factory/floor/` stdlib-only; keep every setting in `.env` (add new keys to `config.DEFAULTS` and `.env.example`).
- Run both test files; all must pass. Never commit or push without the user asking.
- Before any push of the public repo: name scan (rule 9) must be empty.
