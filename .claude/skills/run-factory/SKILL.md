---
name: run-factory
description: Run, check or troubleshoot the AI Software Factory in this repo (ai-software-factory). Use when asked to run the factory, build something with it, start an event run, check factory status, or fix a factory run that fails or stalls.
---

# Run the AI Software Factory

This repo (`ai-software-factory`) is the only factory. Create everything here; never use `Desktop\Factory`.
Run every command from the repo root.

## Settings

All settings live in `.env` (copy from `.env.example`; never commit `.env`). `run-factory.ps1` loads it.
Values already set in the environment win; `NVIDIA_API_KEY` / `NVIDIA_MODEL` also fall back to Windows user env vars.

- Model: `FACTORY_OPENCODE_MODEL=nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b`.
  OpenCode wants `provider/model`, and the NVIDIA model id itself starts with `nvidia/`, so the prefix appears twice.
  `nvidia/nemotron-...` alone fails with "Model unavailable".
- Key: `NVIDIA_API_KEY`. Never print or log it.

## Check readiness

```powershell
python factory/core/cli.py init          # every line PASS, ends "Factory is READY."
python tests/unit/factory_tests.py       # factory self-tests
python factory/core/cli.py board ping    # event runs only: progress board reachable
```

## Run

```powershell
# Event run: problem statement in a file (setup, board, commit + push to main)
.\run-factory.ps1 -ProblemFile .\problem.md

# Local build into workspaces\<project id>\
.\run-factory.ps1 "/factory-build <problem statement>"

# Change request on an existing project
.\run-factory.ps1 "/factory-change <request>"
```

Builds take tens of minutes. Run them in the background and watch the log in `factory\state\logs\`.

## Web console (front door)

```powershell
.\console\start-console.ps1            # add -Rebuild after changing console/web
```

Open http://127.0.0.1:8765: pick model, optional API key, enter a problem statement, Build; projects table, live log, details, change requests.
Code: `console/api/main.py` (FastAPI; tests `console/api/test_main.py`), `console/web/` (Sunset UI only: read `node_modules/@coditas-ai/sunset-ui/llms.txt` before UI changes; never pass className/style/asChild/render to kit components).
Installing the kit needs the npm.therixai.com token in `~/.npmrc`.

## Check progress

```powershell
python factory/core/cli.py status        # projects, phases, tasks
python factory/core/cli.py report
```

Output of a local build is in `workspaces\<project id>\` (delivery.json, requirements.md, architecture.md, code, tests).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Model unavailable` | Model id missing the provider prefix; use `nvidia/nvidia/...` |
| `HTTP 401` | OpenCode's shared background server started without the key. The script uses `--standalone`; keep it |
| Run prints nothing for several minutes | Test the API directly; if it answers, stop the opencode process tree (`taskkill /PID <pid> /T /F`) and rerun |
| `init` fails on NVIDIA_API_KEY | Terminal opened before the key was set; open a new terminal or set it in `.env` |
