# /factory-audit

Run an independent project audit.

Verifies state DB consistency, confirms no remote push was performed by the
factory, confirms secret-scanning design (credentials excluded from logs), and
summarizes task/event counts.

Executes: `python factory/core/cli.py audit [--project <id>]`
