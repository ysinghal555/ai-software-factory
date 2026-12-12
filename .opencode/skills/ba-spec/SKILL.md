---
name: ba-spec
description: Business-analyst first step - understand the problem and the existing repo, then write SPEC.md (stories with Given/When/Then, API contract, data, UI states, edge cases, assumptions, out of scope) before any code. Use at the start of every project and for every change request.
---

# BA spec: understand before building

Half the score is hidden acceptance tests written from the problem statement. They check behaviour
the statement states or clearly implies. A precise spec is the cheapest way to pass them.

## Steps (15 minutes max)
1. Read the problem statement twice. List every noun (entity), verb (action) and rule (must, only, at most, unique, sorted, default).
2. Read the repo: README, `package.json` scripts, DB schema, existing routes and pages, and EXISTING TESTS. Note how tests call the API (supertest/inject, auth header, seed data) - hidden tests look the same.
3. Write `SPEC.md` from `templates/SPEC.md`:
   - One story per user goal; each acceptance criterion is `Given / When / Then` and checkable by a test.
   - API contract table: method, path, request body (types and limits), success code and body, EVERY error code (400 validation, 401 no/invalid token, 403 not owner, 404 missing, 409 duplicate) and the error body shape. Reuse the repo's existing error format.
   - Data: new tables/columns and the migration.
   - UI: route, kit components, empty / loading / error / success states.
   - Edge cases: empty, boundary (0, 1, max), invalid type, unauthorised, not found, duplicate, ordering, pagination.
   - Assumptions: each ambiguity gets the safest default, and why.
   - Out of scope: what we will NOT build (prevents over-building).
4. Also write `requirements.md` and `scenarios.md` (templates) in the same step.
5. Change requests (`CHANGES.md`): add or amend stories; tag them with the change id; never drop existing ones.

## Rules
- Do not ask questions; decide, mark INFERRED, write the reason.
- Prefer what the statement literally says over what would be "nicer".
- Field names, routes and messages: copy the statement's exact words.
