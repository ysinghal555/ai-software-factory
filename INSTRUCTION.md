# INSTRUCTION.md

How to run the factory, start a job, and follow it through each stage.

## 1. Install

Needs: Python 3.12, git, Node 22+, pnpm 10, Docker, the [OpenCode](https://opencode.ai) CLI,
and either a GitHub token or `gh auth login`. The factory itself uses only the Python
standard library.

```powershell
npx playwright install chromium
copy .env.example .env      # then fill it in (section 2)
python factory/core/cli.py init
python -m pytest tests/unit -q
```

If the target app needs a private npm registry, put its token in `~/.npmrc` (never in a repo).

## 2. Configure `.env`

| Setting | What to put |
|---|---|
| `FACTORY_OPENCODE_MODEL` + the provider key (e.g. `NVIDIA_API_KEY`) | Model the agents use (OpenAI-compatible provider in `opencode.jsonc`). |
| `FACTORY_REPO_URL`, `FACTORY_GITHUB_TOKEN` | Repo to work on; token for a private repo. |
| `FACTORY_GIT_NAME`, `FACTORY_GIT_EMAIL` | Identity the factory commits with. |
| `FACTORY_REPORT_URL`, `FACTORY_REPORT_TOKEN` | Progress board endpoint and team token. |
| `FACTORY_APP_URL` | Web app URL for browser screenshots. |
| `FACTORY_CMD_*` | Only if auto-detection from package.json is wrong. |

Check the board connection (sends `pipeline` + one heartbeat, never `done`):

```powershell
python factory/core/cli.py board ping
```

Before a real run, clear old status and running totals: `python factory/core/cli.py board reset`.

## 3. Start a job

Put the problem statement in a file, then:

```powershell
.\run-factory.ps1 -ProblemFile .\problem.md
```

This loads `.env`, sends `pipeline` to the board, starts the heartbeat process (every 60 s,
independent of the agent), and runs the `factory-orchestrator` agent with `/factory-event`.

## 4. Follow the job

| Stage | What happens |
|---|---|
| setup | clone, git identity, install, DB reset, baseline checks, UI kit rules found |
| discovery | repo, conventions, UI kit agent rules read |
| analysis | requirements + acceptance criteria; unclear points asked or decided |
| architecture | simplest design that follows the repo |
| planning | small ordered tasks |
| implementation | engineer subagents, one task at a time; `checks` after each task |
| review | separate code-reviewer agent + UI kit guard; ACCEPT -> commit |
| qa | click-through, screenshots, missing tests |
| validation | independent check against the problem statement |
| ship | final checks, fresh-clone check, FACTORY.md, factory-logs/, push to main, then `done` |
| issues | new GitHub issues through the same steps |

Where to look:
- Console: the agent output (also saved in `factory/state/logs/`).
- Questions: `python factory/core/cli.py questions`, then
  `python factory/core/cli.py answer <id> "<answer>"`. No answer in time -> the factory picks
  its default and writes the decision down.
- Board status: `factory/state/board.json`. Every message sent: `factory/state/board_events.jsonl`.
- Trail: `factory/state/trail/` (decisions, human inputs, checks, screenshots), copied into the
  target repo's `factory-logs/` on ship.

## 5. Restart

If the agent stops before `done`, run the same command again. The clone, baseline and running
totals are kept; the restart is counted as a human intervention. Stop the heartbeat with
`python factory/core/cli.py board stop`.
