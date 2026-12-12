# Independent Validation Report

Validator: independent-validator (did not implement or review this code)

## Problem Statement (verbatim)
> <PROBLEM_STATEMENT.txt>

## Problem statement clause -> evidence
| Clause | Status | Evidence (test name / file / observed behaviour) |
|--------|--------|--------------------------------------------------|
| "<clause>" | MET | tests/test_x.py::test_y, e2e/test_flow.py::test_z |

## Requirements -> evidence
| Requirement | Status | Evidence |
|-------------|--------|----------|
| REQ-001 | MET | ... |

## Executed test evidence
- Unit: `python factory/core/cli.py test run --suite unit` -> <passed>/<total>
- e2e (real browser): `... --suite e2e` -> <passed>/<total>
- UI wiring check / browser crawl: <result>

## Gaps
- <none, or each gap with severity; every FAIL gap is also recorded as a defect>

Verdict: PASS
