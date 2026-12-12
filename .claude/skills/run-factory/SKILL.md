---
name: run-factory
description: Run, check or troubleshoot the AI Software Factory in this repo (ai-software-factory), including its web console. Use when asked to run the factory, build something with it, start the console, check status, or fix a run that fails or stalls.
---

# Run the AI Software Factory

This repo (`ai-software-factory`) is the only factory; never use `Desktop\Factory`. Run commands from the repo root.

**Git: `main` only.** Work on `main`; never create other branches (no feature, backup or safety branches).
Before changing files: `git switch main` and `git pull --ff-only origin main`. Back up with a folder copy, not a branch.
Commit or push only when the user asks in that message.
The factory's own runbook is `.opencode/skills/factory-runbook/SKILL.md`; README.md has the full flow.

## Settings

- Model: `--model provider/model`, or `FACTORY_MODEL`, or `factory/config.json` (default `buildathon/qwen3-coder-next`).
  NVIDIA ids carry the provider twice: `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b`.
- Keys (env only, never print): `NVIDIA_API_KEY`, `BUILDATHON_LLM_API_KEY`.
- `factory/config.json` `git`: each project gets a GitHub repo and pushes through the machine's `gh` login.
  Ask the user before any run that would create or push to GitHub.

## Check, run, follow

```powershell
python factory/core/cli.py init
python factory/core/cli.py models check --model <provider/model>
python factory/core/cli.py run --model <provider/model> "<problem>"
python factory/core/cli.py status --project <id>
python factory/core/cli.py run --resume --project <id>
```

## Web console

`.\console\start-console.ps1` (add `-Rebuild` after changing `console/web`), then http://127.0.0.1:8765.
API `console/api/main.py` launches `cli.py run` / `change` with the chosen model and key set for that child process only; tests `console/api/test_main.py`.
UI `console/web/` is Sunset UI only: read `node_modules/@coditas-ai/sunset-ui/llms.txt` first; never pass className/style/asChild/render to kit components. Installing needs the npm.therixai.com token in `~/.npmrc` (30-day token).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Model unavailable` | Use the full `provider/model` id |
| `HTTP 401` from a provider | Key missing in the process env; open a new terminal after `setx` |
| Run silent for minutes | Check `workspaces/<id>/.factory/logs/opencode/`; resume with `run --resume` |
