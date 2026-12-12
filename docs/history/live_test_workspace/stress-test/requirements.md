# Requirements — Stock Adjustment with Audit Trail

**Project:** Inventory Management CLI (existing repo: `simulation/existing-repo/`)
**Stress-test workspace:** `live_test_workspace/stress-test/`
**Phase:** Phase 2 — Requirements (Business Analyst)
**Status:** Draft for review
**Constraint:** Do NOT modify factory source code. Implementation occurs in Phase 3 within a disposable copy of the existing repo.

---

## 1. Application Overview

The Inventory Management CLI is a stdlib-only Python 3.12 command-line application for managing inventory items and categories. It provides CRUD operations for items and categories, low-stock reporting, and JSON persistence via a three-layer architecture (storage → service → CLI). All 32 existing unit tests pass (exit code 0).

This feature adds a **stock adjustment** capability: the ability to increase or decrease an item's on-hand quantity by a delta (positive for restock, negative for sale/usage), while preventing quantities from going below zero. Every adjustment is recorded in an **audit trail** containing a timestamp, SKU, delta, previous quantity, new quantity, and reason. The audit trail is persisted to disk and queryable both per-item (by SKU) and across all items. Two new CLI commands are added: `adjust-stock` and `audit-trail`.

The feature follows all existing repository conventions: stdlib only, type hints (PEP 484), docstrings on public functions, `from __future__ import annotations`, custom exceptions inheriting from `InventoryError`, exit code 0/1, and `tempfile`-based test isolation.

---

## 2. Functional Requirements

Each requirement carries a unique ID and a classification:

| Classification | Meaning |
|---|---|
| CONFIRMED | Explicitly stated in the problem statement / task |
| VERIFIED | Confirmed against existing repo source or tests |
| INFERRED | Logically deduced from context; not explicitly stated |
| PROPOSED | Suggested but not yet decided |
| UNKNOWN | Cannot be determined from available information |
| BLOCKED | Requires a decision before implementation can proceed |

### FR-1: Adjust stock by delta
**ID:** FR-1  
**Classification:** CONFIRMED  
**Description:** The service shall support adjusting an item's quantity by a signed integer delta. A positive delta restocks (increases quantity); a negative delta records a sale/usage (decreases quantity).

### FR-2: Prevent quantity from going below zero
**ID:** FR-2  
**Classification:** CONFIRMED  
**Description:** The service shall reject any adjustment that would result in a negative quantity. The item's quantity must remain unchanged and an error must be surfaced.

### FR-3: Record each adjustment in an audit trail
**ID:** FR-3  
**Classification:** CONFIRMED  
**Description:** Every successful stock adjustment shall produce an audit record containing: timestamp, SKU, delta, previous quantity, new quantity, and reason.

### FR-4: Retrieve audit trail for a specific item (by SKU)
**ID:** FR-4  
**Classification:** CONFIRMED  
**Description:** The service shall provide a method to retrieve all audit records for a given SKU, ordered chronologically.

### FR-5: Retrieve full audit trail (all items)
**ID:** FR-5  
**Classification:** CONFIRMED  
**Description:** The service shall provide a method to retrieve all audit records across all items, ordered chronologically.

### FR-6: Validate that the referenced item SKU exists before adjusting
**ID:** FR-6  
**Classification:** CONFIRMED  
**Description:** The service shall confirm the SKU references an existing item before applying any adjustment; otherwise it shall raise an item-not-found error.

### FR-7: Validate that delta is non-zero
**ID:** FR-7  
**Classification:** CONFIRMED  
**Description:** The service shall reject a zero delta adjustment as invalid (an adjustment must change quantity).

### FR-8: Persist audit trail to disk (survives restart)
**ID:** FR-8  
**Classification:** INFERRED  
**Description:** Audit records shall be persisted alongside inventory data so the audit trail survives a process restart. Persistence mechanism to match existing JSON-based `Storage` conventions (inferred; exact serialization format not specified in problem statement).

### FR-9: CLI command `adjust-stock` with args: sku, delta, reason
**ID:** FR-9  
**Classification:** CONFIRMED  
**Description:** The CLI shall expose an `adjust-stock` subcommand accepting positional arguments `sku`, `delta`, and `reason`.

### FR-10: CLI command `audit-trail` with optional arg: sku
**ID:** FR-10  
**Classification:** CONFIRMED  
**Description:** The CLI shall expose an `audit-trail` subcommand accepting an optional `sku` argument; when omitted, returns the full audit trail.

---

## 3. Non-Functional Requirements

| ID | Requirement | Classification | Basis |
|---|---|---|---|
| NFR-1 | Stdlib only (no `pip install`); no new external dependencies | VERIFIED | `requirements.txt` is empty/comment-only; existing code uses only stdlib |
| NFR-2 | Type hints (PEP 484) on all function signatures | VERIFIED | All existing modules use PEP 484 type hints |
| NFR-3 | Docstrings on all public modules, classes, and functions | VERIFIED | All existing source files include docstrings |
| NFR-4 | `from __future__ import annotations` at the top of every new module | VERIFIED | All existing modules include this import |
| NFR-5 | Test isolation via `tempfile` with `setUp`/`tearDown` pattern | VERIFIED | All existing test files use `tempfile` for isolation |
| NFR-6 | CLI exit code 0 = success, 1 = error | VERIFIED | `cli.py` `main()` returns 0/1 and maps exceptions accordingly |
| NFR-7 | Custom exceptions inherit from `InventoryError` base | VERIFIED | `exceptions.py` defines `InventoryError` base with 6 specific subclasses |

---

## 4. Acceptance Criteria (per requirement)

### FR-1 — Adjust stock by delta
1. **AC-FR-1.1:** Given an existing item with quantity `Q`, calling adjust-stock with a positive delta `D` results in item quantity `Q + D`.
2. **AC-FR-1.2:** Given an existing item with quantity `Q`, calling adjust-stock with a negative delta `-D` (where `D <= Q`) results in item quantity `Q - D`.
3. **AC-FR-1.3:** The service method returns the updated `Item` reflecting the new quantity.

### FR-2 — Prevent quantity from going below zero
1. **AC-FR-2.1:** Given an item with quantity `Q`, calling adjust-stock with a negative delta `-D` where `D > Q` shall be rejected and the item quantity shall remain `Q`.
2. **AC-FR-2.2:** A rejection for potential negative quantity shall raise a custom exception (subclass of `InventoryError`) with a descriptive message.
3. **AC-FR-2.3:** No audit record shall be created for a rejected adjustment.

### FR-3 — Record each adjustment in an audit trail
1. **AC-FR-3.1:** Each audit record shall contain exactly: `timestamp`, `sku`, `delta`, `previous_quantity`, `new_quantity`, `reason`.
2. **AC-FR-3.2:** The `timestamp` shall be an ISO 8601 string representing the adjustment time.
3. **AC-FR-3.3:** The `delta` stored shall equal the signed delta passed to the adjustment.

### FR-4 — Retrieve audit trail for a specific item (by SKU)
1. **AC-FR-4.1:** Calling get-audit-trail(sku) returns a list of audit records for that SKU only.
2. **AC-FR-4.2:** Records shall be returned in chronological order (oldest first).
3. **AC-FR-4.3:** Requesting the trail for a non-existent SKU shall raise `ItemNotFoundError`.

### FR-5 — Retrieve full audit trail (all items)
1. **AC-FR-5.1:** Calling get-full-audit-trail() returns all audit records across all items.
2. **AC-FR-5.2:** Records shall be returned in chronological order (oldest first).
3. **AC-FR-5.3:** When no adjustments have been made, the full trail returns an empty list.

### FR-6 — Validate SKU exists before adjusting
1. **AC-FR-6.1:** Calling adjust-stock with a SKU that does not exist shall raise `ItemNotFoundError`.
2. **AC-FR-6.2:** No quantity change or audit record shall occur for a non-existent SKU.

### FR-7 — Validate delta is non-zero
1. **AC-FR-7.1:** Calling adjust-stock with delta `0` shall be rejected with a validation error.
2. **AC-FR-7.2:** No quantity change or audit record shall occur for a zero delta.

### FR-8 — Persist audit trail to disk (survives restart)
1. **AC-FR-8.1:** Audit records written during one process invocation shall be readable after a new process invocation against the same data file.
2. **AC-FR-8.2:** Audit persistence shall reuse the existing JSON `Storage` layer rather than introducing a separate file format.
3. **AC-FR-8.3:** Existing inventory persistence behavior (32 tests) must not regress.

### FR-9 — CLI command `adjust-stock` with args: sku, delta, reason
1. **AC-FR-9.1:** `python -m inventory.cli adjust-stock <sku> <delta> <reason>` exits 0 on success and prints a confirmation.
2. **AC-FR-9.2:** `delta` is parsed as an integer; invalid (non-integer) delta yields exit code 1.
3. **AC-FR-9.3:** Validation errors (missing SKU, zero delta, negative result) yield exit code 1 with an error message on stderr.

### FR-10 — CLI command `audit-trail` with optional arg: sku
1. **AC-FR-10.1:** `python -m inventory.cli audit-trail` exits 0 and prints the full audit trail.
2. **AC-FR-10.2:** `python -m inventory.cli audit-trail <sku>` exits 0 and prints only that SKU's audit records.
3. **AC-FR-10.3:** Requesting the trail for a non-existent SKU yields exit code 1 with an error message.

---

## 5. Edge Cases

| Edge Case | Expected Behavior |
|---|---|
| Adjusting quantity that would go negative | Rejected; quantity unchanged; `InvalidStockAdjustmentError` raised; no audit record |
| Adjusting non-existent SKU | Rejected; `ItemNotFoundError` raised; no audit record |
| Zero delta adjustment | Rejected; validation error raised; no audit record |
| Empty reason string | Rejected; reason must be a non-empty string (validation rule) |
| Audit trail for item with no adjustments | Returns empty list (not an error) |
| Concurrent adjustments (sequential, single-user assumption) | Applied in order; single-user assumption means no file locking required; last write wins |

---

## 6. Validation Rules

| Rule | Description | Error |
|---|---|---|
| Delta must be non-zero integer | `delta != 0` and `isinstance(delta, int)` | Validation error (exit 1) |
| SKU must reference existing item | SKU present in `self._items` | `ItemNotFoundError` (exit 1) |
| Resulting quantity must be >= 0 | `current_quantity + delta >= 0` | `InvalidStockAdjustmentError` (exit 1) |
| Reason must be non-empty string | `reason` is a `str` with length > 0 (after strip) | Validation error (exit 1) |

---

## 7. Assumptions & Unresolved Questions

### Assumptions
1. **Single-user, sequential access:** No file locking or concurrency control is required (consistent with existing repo's single-user assumption noted in project profile §9 and §11).
2. **Audit records reuse the existing `Storage`/JSON persistence:** No separate audit database or file format is introduced (NFR-1 stdlib-only, matches existing convention).
3. **Audit records are immutable once written:** Adjustments append records; there is no edit/delete of audit entries.
4. **Timestamp granularity:** Seconds-level ISO 8601 timestamps are sufficient (no sub-second requirement stated).
5. **Hardcoded data path:** Audit data persists to the same `data/inventory.json` path used by the existing CLI (no `--file` option; path configurability is marked Unknown in project profile §11).
6. **Reason validation:** Leading/trailing whitespace in reason is trimmed before the non-empty check; an all-whitespace reason is treated as empty.

### Unresolved Questions (require decisions)
1. **Q1 (BLOCKED):** What exception class name(s) should be used for stock-adjustment validation failures (e.g. `InvalidStockAdjustmentError`, `NegativeQuantityError`)? Must inherit from `InventoryError` per NFR-7. A decision is needed before Developer writes `exceptions.py` additions.
2. **Q2 (UNKNOWN):** Should audit records be stored in the same JSON file as items/categories, or a separate audit file? Affects `Storage` and `service.py` design.
3. **Q3 (UNKNOWN):** Is there a maximum length for the `reason` field? Not specified in the problem statement.
4. **Q4 (UNKNOWN):** Should `audit-trail` output be human-readable text or structured (JSON)? Not specified; CLI convention suggests human-readable text.
5. **Q5 (UNKNOWN):** What is the exact sort order / tie-breaking for audit records with identical timestamps? Not specified.

### BLOCKED items requiring a decision
- **Q1:** Exception class name(s) for adjustment validation failures. Required to proceed with `exceptions.py` and `service.py` implementation in Phase 3.

---

## Traceability

| FR ID | Source | Classification | Linked AC |
|---|---|---|---|
| FR-1 | Problem statement | CONFIRMED | AC-FR-1.1, AC-FR-1.2, AC-FR-1.3 |
| FR-2 | Problem statement | CONFIRMED | AC-FR-2.1, AC-FR-2.2, AC-FR-2.3 |
| FR-3 | Problem statement | CONFIRMED | AC-FR-3.1, AC-FR-3.2, AC-FR-3.3 |
| FR-4 | Task required FR | CONFIRMED | AC-FR-4.1, AC-FR-4.2, AC-FR-4.3 |
| FR-5 | Task required FR | CONFIRMED | AC-FR-5.1, AC-FR-5.2, AC-FR-5.3 |
| FR-6 | Task required FR | CONFIRMED | AC-FR-6.1, AC-FR-6.2 |
| FR-7 | Task required FR | CONFIRMED | AC-FR-7.1, AC-FR-7.2 |
| FR-8 | Problem statement ("survives restart") | INFERRED | AC-FR-8.1, AC-FR-8.2, AC-FR-8.3 |
| FR-9 | Task required FR | CONFIRMED | AC-FR-9.1, AC-FR-9.2, AC-FR-9.3 |
| FR-10 | Task required FR | CONFIRMED | AC-FR-10.1, AC-FR-10.2, AC-FR-10.3 |

| NFR ID | Source | Classification | Verified Against |
|---|---|---|---|
| NFR-1 | Existing repo convention | VERIFIED | `requirements.txt`, source imports |
| NFR-2 | Existing repo convention | VERIFIED | All modules use PEP 484 |
| NFR-3 | Existing repo convention | VERIFIED | All modules have docstrings |
| NFR-4 | Existing repo convention | VERIFIED | All modules import `from __future__ import annotations` |
| NFR-5 | Existing test convention | VERIFIED | All tests use `tempfile` + `setUp`/`tearDown` |
| NFR-6 | Existing CLI convention | VERIFIED | `cli.py` `main()` returns 0/1 |
| NFR-7 | Existing exception convention | VERIFIED | `exceptions.py` `InventoryError` base |
