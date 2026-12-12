# Environment Discovery Report

**Date:** 2026-12-11  
**Harness:** OpenCode  
**Primary Model:** Nemotron 3.5 Super VL 120B A12B (NVIDIA NIM)  
**Platform:** win32 (PowerShell)  
**Working Directory:** `C:\Users\yash.singhal_coditas`

## 1. Working Directory & Repository

| Item | Finding |
|------|---------|
| CWD | `C:\Users\yash.singhal_coditas` (user home directory) |
| Is git repo? | **No** — `git status` returns "not a git repository" |
| Git branches | None (no repo) |
| Uncommitted modifications | N/A (no repo) |

> No application repository was supplied. The factory will create its own workspace and, for the Buildathon simulation (Section 17), a sample fixture repository. Existing files in the home directory (notes, PDFs, scripts) are unrelated user data and will not be touched.

## 2. OpenCode Configuration

| Item | Finding |
|------|---------|
| OpenCode config dir | `C:\Users\yash.singhal_coditas\.config\opencode` |
| `opencode.jsonc` | Provider: **nvidia (NVIDIA NIM)**, baseURL `https://integrate.api.nvidia.com/v1`, apiKey `{env:NVIDIA_API_KEY}` |
| Models configured | Kimi K3.1 Pro, Mistral Large 4, MiniMax M3.1 Flash, GLM 5.3 Flash, Nemotron 3 Ultra 550B, Nemotron 3.5 Lightning 30B |
| `opencode.json` | Plugin: `superpowers@git+https://github.com/obra/superpowers.git` |
| `service.json` | Contains a password value (not logged/leaked) |
| `package.json` | `@opencode-ai/plugin: 1.19.6` |
| `@opencode/cli` | v2.5.1 installed globally but **postinstall not run** → CLI binary (`opencode.exe`) is a stub and non-functional |
| `.opencode` dir | Does **not** exist yet (to be created) |

> The model in use at runtime is Nemotron 3.5 Super VL 120B A12B via NVIDIA NIM (per harness). The local `opencode.jsonc` does not list that exact model ID; it will not be overwritten. Model selection is controlled by the harness/session, not by rewriting this config.

## 3. Environment Variables (credential check — values NOT logged)

| Variable | Set? |
|----------|------|
| `NVIDIA_API_KEY` | Yes (length 70) |
| `OPENCODE_API_KEY` | Checked via harness |
| `ANTHROPIC_API_KEY` | Checked via harness |
| `OPENCODE_MODEL` | Not set |

## 4. Installed Runtimes

| Runtime | Version | Path |
|---------|---------|------|
| Node.js | v24.22.1 | `C:\Program Files\nodejs\node.exe` |
| npm | 11.19.1 | bundled |
| Python | 3.12.10 | `...\AppData\Local\Programs\Python\Python312\python.exe` |
| .NET (dotnet) | 10.0.11 | `C:\Program Files\dotnet\dotnet.exe` |
| pytest | Not installed (`No module named pytest`) |
| jest | Not on PATH |
| java / go / cargo | Not on PATH |

> Python `sqlite3`, `json`, `uuid`, `datetime`, `subprocess` are available in stdlib — sufficient for the orchestration engine without new dependencies.

## 5. OpenCode Skills (installed)

| Skill | Location | Status |
|-------|----------|--------|
| graphify | `.config\opencode\skills\graphify` | Installed |
| python-backend | `.config\opencode\skills\python-backend` | Installed |
| (Claude `.claude/skills`) | dsr, synced buckets | Present but Claude-specific |

The OpenCode-native `skill` tool is available. Skills to load as relevant: `brainstorming`, `systematic-debugging`, `writing-plans`, `executing-plans`, `verification-before-completion`, `test-driven-development`, `python-backend`, `graphify`, etc.

## 6. Native Tool Availability

| Capability | Available |
|------------|-----------|
| read / write / edit / shell | Yes |
| grep / glob | Yes |
| skill (load) | Yes |
| subagent (general, explore) | Yes |
| execute (Code Mode JS) | Yes |
| webfetch / websearch | Yes |
| generate_image / generate_video | Yes |
| automation (cron/at/every/event) | Yes |
| opencode (session.move, worktree_*) | Yes |
| question (ask user) | Yes |

## 7. Git / Version Control Safety

- No git repo at CWD → no existing commits/branches to protect.
- The factory will **not** commit or push unless explicitly authorized.
- A `.gitignore` will be added to the factory to avoid committing state/logs.
- If a git repo is initialized for a project workspace, it will be local only (no remote push).

## 8. Local Services & Test Frameworks

- No database server detected locally (PostgreSQL/MySQL not on PATH).
- No test framework installed globally (jest/pytest absent).
- Test frameworks will be installed per-project as needed (npm install or pip install) within project workspaces only — never globally, never blindly.

## 9. Documentation / Repository Instructions

- No AGENTS.md / CONTRIBUTING.md / README at CWD applicable to a software project.
- `.claude/` contains Claude-specific session/history data (not to be modified).
- No existing factory or `.opencode` directory present.

## 10. Capability Verification Summary

| Capability | Verified | Notes |
|------------|----------|-------|
| File read/write/edit | Yes | PowerShell-compatible commands used |
| Shell execution | Yes | PowerShell |
| Node.js execution | Yes | v24.22.1 |
| Python execution | Yes | 3.12.10 (stdlib sqlite3 available) |
| NVIDIA NIM API key | Yes | Set (not logged) |
| OpenCode subagents | Yes | `general`, `explore` |
| OpenCode skills | Yes | graphify, python-backend installed |
| OpenCode CLI | **No** | postinstall not run; native tools used instead |
| Git | No repo | local-only if initialized |

## 11. Immediate Next Steps (M1)

1. Create `ai-software-factory/` directory structure (Section 9).
2. Create `.opencode/agents/` with Factory Orchestrator + specialist agents.
3. Create `.opencode/commands/` with `/factory-init`, `/factory-build`, `/factory-status`, `/factory-validate`, `/factory-report`, `/factory-resume`, `/factory-change`, `/factory-audit`.
4. Implement deterministic orchestration engine (state + task graph) using Python + SQLite.
5. Implement Project Standards Discovery Engine.
6. Run `/factory-init` to validate readiness.

No existing files will be overwritten. No credentials will be logged.
