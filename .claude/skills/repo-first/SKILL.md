---
name: repo-first
description: Work inside an existing repository the way its authors would - same stack, layout, naming, error format and test style. Use before planning or writing code in a repo that already has code.
---

# Repo first

1. `package.json` (root + workspaces): scripts, dependencies, versions. These are the ONLY libraries you use.
2. Find one existing feature end to end (route -> validation -> DB -> UI page -> test) and copy its shape for new work.
3. Match: folder layout, file naming, export style, Zod schema placement, error response shape, auth middleware, query hooks, test helpers and seed data.
4. Run the existing checks first (`typecheck`, `test`) and note what already fails - never make a passing test fail (it costs points).
5. Migrations: use the repo's migration tool and naming; never edit an old migration.
