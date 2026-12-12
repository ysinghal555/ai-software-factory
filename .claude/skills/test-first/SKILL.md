---
name: test-first
description: One test per acceptance criterion, written before the code, in the repo's own runner and style. Use for every implementation task.
---

# Test first

1. For each acceptance criterion in the task, write one test named after it (`AC2 rejects empty title with 400`).
2. Run it, see it fail, write the smallest code that passes, run again.
3. Use the repo's runner and helpers (Vitest + Testing Library here; pytest only in Python projects).
4. UI tests: query by role/label/text the user sees, not by CSS classes.
5. Before submitting: typecheck + the WHOLE test suite. Existing tests must still pass.
No snapshot tests, no tests that only check mocks were called.
