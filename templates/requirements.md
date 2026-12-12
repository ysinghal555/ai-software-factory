# Requirements — <Product name>

**Interface:** web-ui
<!-- one of: web-ui | api | cli | library. Use web-ui when users interact through a browser. -->

## Problem Statement (verbatim)

> <paste PROBLEM_STATEMENT.txt exactly>

## Objectives and Users

- Objective / user type / need (one line each)

## Requirements

<!-- One block per requirement. Keep this exact shape: the factory parses it.
     Classification: CONFIRMED (stated in the problem), VERIFIED (confirmed from code),
     INFERRED (sensible default you chose - give the rationale), PROPOSED (nice to have),
     UNKNOWN, BLOCKED (cannot be built without a human decision - avoid; prefer INFERRED). -->

### REQ-001: <short title>
- Classification: CONFIRMED
- Description: <what the system must do>
- Rationale: <only for INFERRED/PROPOSED: why this default is safe>
- Acceptance Criteria:
  - <observable, testable statement 1>
  - <observable, testable statement 2>

### REQ-002: <short title>
- Classification: INFERRED
- Description: ...
- Rationale: ...
- Acceptance Criteria:
  - ...

## UI Workflows

<!-- Required when Interface is web-ui. Every journey a user can take; each step names the
     control (button/link/form) they use and the visible result. QA turns each into an e2e test. -->

1. WF-1 <name>: open page -> click "<button text>" -> <visible result + API call>
2. WF-2 ...

## Non-functional Requirements

- Performance, accessibility, privacy, security expectations (as REQ blocks above if testable)

## Assumptions and Open Decisions

- <assumption> -> recorded as INFERRED in REQ-xxx

## Traceability

| Requirement | Problem-statement clause | Planned verification |
|-------------|--------------------------|----------------------|
| REQ-001     | "<clause>"               | unit + e2e test      |
