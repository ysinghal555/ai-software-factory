---
name: api-contract
description: Turn the SPEC.md API contract into routes with request validation and exact status codes, plus tests that call them. Use for any backend/API task.
---

# API contract to code

For each row of the contract table:
1. Request schema (Zod in this stack) with the limits from the spec; invalid -> 400 with the repo's error shape.
2. Auth: missing/invalid token -> 401; someone else's resource -> 403 or 404 as the repo already does.
3. Not found -> 404; unique conflict -> 409.
4. Success status exactly as specified (201 for create, 200 read/update, 204 delete unless the repo differs) and the exact response fields.
5. Tests (in the repo's style, e.g. Fastify `inject` + Vitest): one per status code in the row.
Never change an existing route's path or response shape unless the spec says so.
