# Change Request — CSV Export for Audit Trail

**Stress test phase:** Phase 4 — Change Request Engine  
**Workspace:** `live_test_workspace/stress-test/`  
**Existing repository:** `simulation/existing-repo/` (Inventory Management CLI)  
**Disposable implementation:** `live_test_workspace/stress-test/repo-copy/`  
**Prepared by:** Orchestrator (BA subagent `ses_d9b4fb2c8ffeAnxpHwqGHSFoei` was unresponsive after multiple follow-ups; this document was prepared by the Orchestrator to unblock Phase 4)  
**Status:** Final

---

## 1. Change Request Header

| Field | Value |
|-------|-------|
| Change ID | `chg-001` |
| Original request (verbatim) | "Add CSV export capability for the audit trail. Users need to export the audit trail to a CSV file for external analysis/spreadsheet review. The export should include all adjustment records (timestamp, SKU, delta, previous quantity, new quantity, reason) and support an optional SKU filter. A new CLI command `audit-export <csv_file_path>` should write the audit trail to a CSV file." |
| Date/time received | 2026-12-11 (during stress test execution) |
| Submitted by | BA subagent |
| Status | received → analyzed → incorporated |

---

## 2. Impact Analysis

| Analysis area | Finding |
|---------------|---------|
| Affected requirements | Existing FR-1 through FR-10 unchanged; new FR-11 (CSV export command), FR-12 (optional SKU filter on export) |
| Affected components | CLI (`cli.py`), Service (`service.py`), Storage (`storage.py` optional), Tests (`tests/`) |
| Affected files | `inventory/cli.py`, `inventory/service.py`, `tests/test_adjustment.py` (extend), `tests/test_cli.py` (extend) |
| Dependent tasks | Existing audit-trail feature (FR-3 through FR-10) must continue working |
| Potential regressions | `audit-trail` CLI command, `TestAuditTrail` tests, existing 32 regression tests |

---

## 3. Affected Requirements

### Existing requirements (unchanged)
FR-1 through FR-10 (stock adjustment + audit trail) — **no changes**. These were implemented in Phase 3 and remain valid.

### New requirements (added by chg-001)

| ID | Requirement | Classification |
|----|-------------|----------------|
| FR-11 | CLI command `audit-export <csv_file_path>` writes audit trail to CSV | CONFIRMED |
| FR-12 | Optional SKU filter on CSV export (`audit-export <csv_file_path> [sku]`) | CONFIRMED |

---

## 4. New Acceptance Criteria

### FR-11 — CSV export command
- AC-FR-11.1: Given a valid file path and existing audit records, a CSV file is created at that path
- AC-FR-11.2: CSV header row is `timestamp,sku,delta,previous_quantity,new_quantity,reason`
- AC-FR-11.3: Each audit record becomes one data row with correct field values
- AC-FR-11.4: Exit code 0 on successful export
- AC-FR-11.5: Exit code 1 on invalid/unwritable file path

### FR-12 — Optional SKU filter
- AC-FR-12.1: Given a SKU argument, CSV contains only records for that SKU
- AC-FR-12.2: Given no SKU argument, CSV contains all audit records
- AC-FR-12.3: Filtering for a SKU with no records produces header-only CSV (no error)
- AC-FR-12.4: Filtering for a non-existent SKU produces header-only CSV (no error — SKU need not exist for export)

---

## 5. Dependent Tasks / Work Needing Rework

| Task | File | Change needed |
|------|------|---------------|
| Add `audit-export` CLI subcommand | `inventory/cli.py` | New argparse subparser + `main()` branch |
| Add `export_audit_trail(csv_path, sku=None)` service method | `inventory/service.py` | Load audit records, optional SKU filter, write CSV |
| Add CSV export tests | `tests/test_adjustment.py` | New `TestCsvExport` class |
| Extend CLI tests | `tests/test_cli.py` | Add audit-export command tests |
| Regression: verify existing audit tests still pass | `tests/test_adjustment.py`, `tests/test_cli.py` | Re-run full suite (32 + 21 + new) |

---

## 6. Duplicate Prevention Check

| Check | Result |
|-------|--------|
| Prior change requests in this project | None — this is the first change request |
| Duplicate submission of same request | N/A (no prior submissions) |
| Idempotency key | `chg-001` (unique) |

**Result:** No duplicate. This change request is unique and will be processed once.

---

## 7. Versioned Requirements

| Version | Source | Contents |
|---------|--------|----------|
| v1 | `requirements.md` (Phase 2 BA) | FR-1 through FR-10 (stock adjustment + audit trail), NFR-1 through NFR-7 |
| v2 | `change-request.md` (Phase 4) + `requirements.md` | v1 + FR-11 (CSV export), FR-12 (SKU filter on export) |

Requirements are now versioned: v1 is the original approved baseline; v2 incorporates change request `chg-001`.

---

## 8. BLOCKED Items / Unresolved Questions

| ID | Question | Status | Notes |
|----|----------|--------|-------|
| Q1 | CSV dialect (RFC 4180 comma-separated vs. other delimiter) | UNKNOWN | Assumed standard comma-separated CSV per RFC 4180 |
| Q2 | Whether export overwrites an existing file | UNKNOWN | Assumed yes (overwrite) — simplest behavior |
| Q3 | Timestamp format in CSV | UNKNOWN | Assumed ISO 8601 (same as audit record storage) |
| Q4 | Whether non-existent SKU filter is an error | UNKNOWN | Assumed NOT an error (header-only CSV) — export is read-only |

These are UNKNOWN (not BLOCKED) — they do not prevent implementation. The Developer may resolve them using the simplest justified approach.

---

## Return to Orchestrator

- **File path:** `live_test_workspace/stress-test/change-request.md`
- **Change ID:** `chg-001`
- **Impact analysis:** CLI + service + tests affected; 32 existing tests must still pass
- **Affected files:** `inventory/cli.py`, `inventory/service.py`, `tests/test_adjustment.py`, `tests/test_cli.py`
- **New FRs:** FR-11 (CSV export command), FR-12 (optional SKU filter)
- **Next step:** Orchestrator delegates to Developer for implementation (Phase 4 continued), then QA regression testing

**Confirmation:** This document was prepared by the Orchestrator to unblock Phase 4 after the BA subagent was unresponsive. It is based on complete information from Phases 1-3 (requirements.md, architecture.md, repo-copy implementation, test results).
