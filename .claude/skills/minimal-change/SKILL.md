---
name: minimal-change
description: Build only what the spec needs with the smallest clean diff - no new libraries, no speculative layers. Use when designing or implementing any task.
---

# Minimal change

- No new dependency. If one is truly unavoidable, one-line reason under `## Dependencies` in architecture.md.
- No new abstraction (base classes, generic repositories, factories, event buses) unless two real call sites need it now.
- Reuse existing helpers, components, schemas and error types.
- Each task touches only the files it lists; no drive-by refactors or formatting of other files.
- Prefer simple loops and plain functions; O(n) over clever. Add DB indexes only for queries the spec runs.
- Delete nothing that existing tests or routes use.
