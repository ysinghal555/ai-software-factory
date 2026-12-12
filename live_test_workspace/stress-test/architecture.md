# Architecture Document — Stock Adjustment & Audit Trail

**Stress test phase:** Phase 2 — Solution Architect  
**Workspace:** `live_test_workspace/stress-test/`  
**Existing repository:** `simulation/existing-repo/` (Inventory Management CLI)  
**Source requirements:** `live_test_workspace/stress-test/requirements.md` (BA-produced)  
**Source profile:** `live_test_workspace/stress-test/project-profile.json` (Phase 1 discovery)  
**Prepared by:** Orchestrator (Architect subagent `ses_d9b531faeffeZcvPhFrFno0un3` was unresponsive after multiple follow-ups; this document was prepared by the Orchestrator to unblock Phase 3)  
**Status:** Final — ready for implementation handoff to Developer

---

## 1. System Overview

The existing Inventory Management CLI supports CRUD for items and categories, low-stock alerts, and JSON persistence. This design adds:

- **Stock adjustment:** Adjust item quantity by a signed delta (positive = restock, negative = sale/usage), preventing quantities below zero.
- **Audit trail:** Record each adjustment (timestamp, SKU, delta, previous quantity, new quantity, reason) and persist to disk.
- **CLI commands:** `adjust-stock <sku> <delta> <reason>` and `audit-trail [sku]`.

---

## 2. Architecture Strategy (Respect Existing Conventions)

The existing repo follows clear conventions discovered in Phase 1. This design honors every convention:

| Convention | Existing Evidence | How This Design Honors It |
|------------|-------------------|---------------------------|
| Stdlib only | `requirements.txt` empty; `setup.py` uses setuptools only | No new imports beyond `json`, `os`, `datetime`, `tempfile`, `unittest` (all stdlib) |
| Type hints (PEP 484) | All functions in `service.py`, `cli.py`, `storage.py`, `models.py` | All new functions have type hints |
| Docstrings on all public items | Every module/class/function has docstrings | All new code has docstrings |
| `from __future__ import annotations` | Every module starts with this import | All new modules include it |
| Custom exceptions inherit `InventoryError` | `exceptions.py`: `InventoryError` base + 6 subclasses | New `InvalidStockAdjustmentError(InventoryError)` |
| Exit code 0 = success, 1 = error | `cli.py` `main()` returns 0/1 | CLI maps exceptions to 0/1 |
| Storage path `data/inventory.json` | `cli.py` line 83 hardcodes path | Reuse existing `Storage` class; audit stored alongside |
| Dataclass models + `to_dict`/`from_dict` | `models.py`: `Item`, `Category` | New `Adjustment` dataclass with round-trip methods |
| Layered: CLI → Service → Storage | `cli.py` delegates to `InventoryService`; `service.py` delegates to `Storage` | Add business logic to `service.py`, persistence to `storage.py`, no logic in CLI |
| Test isolation via `tempfile` | All test files use `tempfile.mkdtemp()` in `setUp` | New tests use same pattern |
| One `TestCase` per domain area | `TestCategory`, `TestItem`, `TestStorage`, `TestInventoryService`, `TestCLI` | New `TestAdjustment` (and optionally `TestAuditTrail`) |

---

## 3. Design Decisions

### 3.1 Audit Trail Storage Location

**Decision:** Extend the existing `Storage` class to also persist an audit trail in a separate JSON file (`audit.json`) in the same directory as `data/inventory.json`.

**Rationale:**
- Keeps the existing `Storage` abstraction (single class for persistence) rather than introducing a new class.
- Audit data is co-located with inventory data for simplicity and single-point backup.
- `Storage` already handles JSON read/write and parent-directory creation; extending it is minimal change.
- Alternative (separate `AuditStore` class) would add unnecessary abstraction.

### 3.2 Adjustment Data Model

**Decision:** New `Adjustment` dataclass in `inventory/models.py`:

| Field | Type | Description |
|-------|------|-------------|
| timestamp | str | ISO 8601 UTC timestamp (e.g. `2026-12-11T15:30:00Z`) |
| sku | str | Item SKU being adjusted |
| delta | int | Signed quantity change (positive = restock, negative = sale) |
| previous_quantity | int | Quantity before adjustment |
| new_quantity | int | Quantity after adjustment |
| reason | str | Human-readable reason for adjustment |

Methods: `to_dict()` → `dict[str, Any]`, `from_dict(data)` → `Adjustment`.

**Rationale:** Matches the existing `Item`/`Category` pattern (dataclass + round-trip serialization).

### 3.3 Service Methods

**Decision:** Add two methods to `InventoryService`:

```python
def adjust_stock(self, sku: str, delta: int, reason: str) -> Item:
    # Validate SKU exists -> ItemNotFoundError (existing)
    # Validate delta != 0 -> InvalidStockAdjustmentError
    # Validate new_qty = qty + delta >= 0 -> InvalidStockAdjustmentError
    # Validate reason non-empty -> InvalidStockAdjustmentError
    # Update item quantity, persist inventory
    # Record adjustment, persist audit
    # Return updated Item

def get_audit_trail(self, sku: str | None = None) -> list[Adjustment]:
    # If sku provided: filter adjustments for that SKU
    # Return all adjustments sorted by timestamp
```

**Rationale:** Follows the existing `InventoryService` pattern (load → validate → mutate → persist → return).

### 3.4 Exception

**Decision:** Add one new exception to `inventory/exceptions.py`:

```python
class InvalidStockAdjustmentError(InventoryError):
    """Raised when a stock adjustment is invalid (zero delta, empty reason,
    or resulting quantity would be negative)."""
```

**Rationale:** Matches existing naming (`InvalidQuantityError`, `InvalidPriceError`). One exception covers all validation failures (delta=0, empty reason, negative result), keeping it simple.

### 3.5 CLI Commands

**Decision:** Add two subcommands to `cli.py`:

| Command | Arguments | Behavior |
|---------|-----------|----------|
| `adjust-stock` | `sku` (str), `delta` (int), `reason` (str) | Adjust stock, print result, exit 0/1 |
| `audit-trail` | `[sku]` (optional str) | Print audit trail (all or filtered by SKU), exit 0 |

**Rationale:** Follows the existing argparse subparser pattern and exception → exit-code mapping.

---

## 4. File Changes Required (within disposable repo copy)

| File | Action | Changes |
|------|--------|---------|
| `inventory/exceptions.py` | Modify | Add `InvalidStockAdjustmentError(InventoryError)` |
| `inventory/models.py` | Modify | Add `Adjustment` dataclass with `to_dict`/`from_dict` |
| `inventory/storage.py` | Modify | Extend `Storage` to load/save audit trail (`audit.json`) alongside inventory |
| `inventory/service.py` | Modify | Add `adjust_stock()` and `get_audit_trail()` methods |
| `inventory/cli.py` | Modify | Add `adjust-stock` and `audit-trail` argparse subcommands |
| `tests/test_adjustment.py` | Create | NEW: unittest TestCase covering FR-1→FR-10 |
| `tests/__init__.py` | No change | Already exists |

No other files modified. No unrelated refactoring.

---

## 5. Testing Strategy

- **Framework:** `unittest` (stdlib), matching existing repo convention.
- **Isolation:** `tempfile.mkdtemp()` in `setUp` for each test (existing convention).
- **Coverage:** One test per acceptance criterion (FR-1→FR-10, ~30 ACs).
- **Test classes:** `TestAdjustment` (adjustment business logic) and `TestAuditTrail` (audit retrieval).
- **Regression:** Re-run all 32 existing tests to confirm no regression.
- **Exit code verification:** Verify CLI returns exit code 0 on success, 1 on error.

---

## 6. What NOT to Do

- Do NOT introduce `pip install` dependencies (NFR-1: stdlib only).
- Do NOT refactor unrelated existing code.
- Do NOT change existing method signatures.
- Do NOT modify factory source code (`ai-software-factory/`).
- Do NOT introduce a new persistence class — extend `Storage`.
- Do NOT add authentication, web UI, API server, or multi-user support (out of scope per requirements.md §1).

---

## 7. Traceability

| FR | Implementation Location | Test Location |
|----|------------------------|---------------|
| FR-1 (adjust by delta) | `service.py: adjust_stock` | `tests/test_adjustment.py: TestAdjustment` |
| FR-2 (prevent negative qty) | `service.py: adjust_stock` validation | `tests/test_adjustment.py` |
| FR-3 (audit trail record) | `service.py: adjust_stock` + `storage.py` | `tests/test_adjustment.py` |
| FR-4 (audit by SKU) | `service.py: get_audit_trail(sku)` | `tests/test_audit_trails.py` |
| FR-5 (full audit trail) | `service.py: get_audit_trail()` | `tests/test_audit_trails.py` |
| FR-6 (validate SKU exists) | `service.py: adjust_stock` → `ItemNotFoundError` | `tests/test_adjustment.py` |
| FR-7 (validate non-zero delta) | `service.py: adjust_stock` → `InvalidStockAdjustmentError` | `tests/test_adjustment.py` |
| FR-8 (persist audit) | `storage.py` audit save/load | `tests/test_adjustment.py` |
| FR-9 (CLI adjust-stock) | `cli.py: adjust-stock` subcommand | `tests/test_cli.py` (extend) or new test |
| FR-10 (CLI audit-trail) | `cli.py: audit-trail` subcommand | `tests/test_cli.py` (extend) or new test |

---

## 8. Handoff Checklist for Developer

- [ ] Add `InvalidStockAdjustmentError` to `inventory/exceptions.py`
- [ ] Add `Adjustment` dataclass to `inventory/models.py`
- [ ] Extend `inventory/storage.py` to persist audit trail (`audit.json`)
- [ ] Add `adjust_stock()` and `get_audit_trail()` to `inventory/service.py`
- [ ] Add `adjust-stock` and `audit-trail` subcommands to `inventory/cli.py`
- [ ] Create `tests/test_adjustment.py` with FR-1→FR-10 coverage
- [ ] Run `python -m unittest discover tests -v` — all 32 existing + new tests pass
- [ ] Verify no third-party imports (NFR-1)
- [ ] Do NOT commit or push to git

---

**End of architecture document.** Ready for Developer handoff (Phase 3).
