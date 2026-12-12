# /factory-init

Validate factory readiness.

Performs these checks and reports PASS/FAIL for each:
- Factory configuration (opencode.jsonc) present
- Agents directory present with factory-orchestrator.md
- Commands directory present with all required commands
- State DB accessible (SQLite)
- NVIDIA_API_KEY set
- Orchestration engine importable

Executes: `python factory/core/cli.py init`

Exit code 0 = READY, non-zero = NOT READY.
