# SPEC: <project name>

Source: PROBLEM_STATEMENT.txt (verbatim) + CHANGES.md (later instructions) + the existing code.

## Understanding
- Who uses it and why, in 3-5 lines.
- What already exists in the repo that this builds on (files, routes, tables, tests).
- How existing tests are written (runner, folder, helpers): new tests copy this style.

## Stories
### S1 <title> (REQ-1)
As a <user> I want <goal> so that <value>.
- AC1: Given <state> When <action> Then <observable result>
- AC2: Given <invalid input> When <action> Then <error shown / status code>

## API contract
| Method | Path | Request | Success | Errors |
|---|---|---|---|---|
| POST | /api/items | `{ name: string(1-100) }` | 201 `{ id, name }` | 400 `{ error }` invalid, 401 no token, 409 duplicate |

## Data
Tables/columns added or changed, with migrations. Write "None" if nothing changes.

## UI
Per screen: route, kit components used, empty / loading / error / success states.

## Edge cases
Empty, boundary, invalid, unauthorised, not found, duplicate, concurrent edits.

## Assumptions
Each ambiguity: the safest default chosen and why (also logged as a decision).

## Out of scope
What we deliberately do not build.
