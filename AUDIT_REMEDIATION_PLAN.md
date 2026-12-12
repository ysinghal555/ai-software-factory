# AI Software Factory — Audit Round 2 Remediation Plan

## Root Causes Found

| ID | Issue | Root Cause |
|----|-------|------------|
| A | Lifecycle inconsistency (delivered but phase=planning) | `update_project` sets status independently of current_phase; no invariant validation; phases completed out of order |
| B | Duplicate change requests | `create_change_request` always inserts new row; no dedup by request text; failed processing leaves orphan 'received' requests |
| C | Weak validation | `cmd_validate` only checks task completion; no test exit codes, review evidence, quality gates, or traceability |
| D | Superficial audit | Only DB consistency + no-push check; no file/evidence verification |
| E | Simulated agents | Engine runs phases inline; no actual subagent delegation; agent files exist but don't execute |

## Remediation (do not rebuild; targeted fixes)

1. **Lifecycle invariants** — Add `validate_lifecycle_invariants()`, enforce phase ordering, make `current_phase` consistent with status, block delivery with pending prerequisite phases. Add tests for all valid/invalid transitions.
2. **Idempotent change requests** — Dedup by project+description; track resubmission count; preserve audit trail; prevent duplicate task generation.
3. **Evidence-based validation** — Require test execution evidence (exit code), quality gate records, review acceptance, requirement traceability; return PASS/NOT VERIFIED/BLOCKED.
4. **Strengthened independent audit** — Verify actual source files, requirements, test evidence with exit codes, review evidence, quality gates, change history, git safety, secret exposure, lifecycle consistency.
5. **Agent execution honesty** — Track `execution_mode` (simulated/delegated); do not report simulated as actual; implement delegation interface.
6. **Quality gates** — Missing requirements block implementation; missing evidence blocks task completion; failed tests block delivery; missing review blocks delivery; unresolved defects block delivery; missing validation evidence blocks PASS.
7. **Test suite** — Run full suite, controlled failure scenarios, change request simulation, independent audit.
8. **Final acceptance report** — PASS/FAIL/BLOCKED/NOT RUN/NOT VERIFIED per criterion with root causes and corrective actions.
