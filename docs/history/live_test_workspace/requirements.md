# Task Management Application — Requirements Document

**Workspace:** `live_test_workspace/` (disposable test workspace)
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`
**Recommended runtime:** Python 3.12.10 + `unittest` (stdlib, no install required)
**Status:** Draft for review — subagent execution (Business Analyst)

---

## 1. Application Overview

**Name:** Task Manager  
**Type:** Small but complete task management application (CLI / library)  
**Scope:** A single-user task management system supporting full CRUD on tasks, priority levels (LOW / MEDIUM / HIGH), priority-based filtering, input validation, durable data persistence, graceful handling of invalid operations, and an automated test suite.

**Purpose:** Provide a lightweight, local-first way to create, read, update, and delete tasks, each with a title, optional description, priority, and completion status, persisted to disk so data survives restarts.

**Intended users:** A single end-user managing a personal to-do list; automated tests verifying correctness.

**Out of scope (v1):** Multi-user accounts, authentication, sharing/collaboration, due dates, categories/tags, web UI, API server, notifications.

---

## 2. Functional Requirements

Each requirement below is tagged with a unique ID and a classification: **CONFIRMED**, **VERIFIED**, **INFERRED**, **PROPOSED**, **UNKNOWN**, or **BLOCKED**.

| ID | Requirement | Classification |
|----|-------------|----------------|
| FR-1 | **Create task:** The system shall allow creating a new task with a title (required), optional description, and priority (LOW/MEDIUM/HIGH). | CONFIRMED |
| FR-2 | **Read tasks:** The system shall allow listing all tasks, and retrieving a single task by its unique identifier. | CONFIRMED |
| FR-3 | **Update task:** The system shall allow updating a task's title, description, priority, and/or completion status by its unique identifier. | CONFIRMED |
| FR-4 | **Delete task:** The system shall allow deleting a task by its unique identifier. | CONFIRMED |
| FR-5 | **Priorities:** Every task shall have exactly one priority value from the set {LOW, MEDIUM, HIGH}. MEDIUM shall be the default when none is specified. | CONFIRMED |
| FR-6 | **Priority filter:** The system shall allow listing/filtering tasks by a given priority (LOW, MEDIUM, or HIGH), returning only tasks matching that priority. | CONFIRMED |
| FR-7 | **Input validation:** The system shall reject invalid input: empty/blank titles, invalid priority values, and references to non-existent task IDs. | CONFIRMED |
| FR-8 | **Data persistence:** Tasks shall be persisted to disk (JSON file) and restored on application restart; data shall survive process termination. | CONFIRMED |
| FR-9 | **Invalid operation handling:** Attempting to update/delete/retrieve a non-existent task shall raise/return a clear, distinct error rather than silently succeeding or crashing. | CONFIRMED |
| FR-10 | **Completion status:** Every task shall have a boolean completion status (completed / not completed), defaulting to not completed. | INFERRED |

### Acceptance Criteria (per requirement)

**FR-1 — Create task**
- AC-FR-1.1: Given a non-empty title, a new task is created and assigned a unique identifier.
- AC-FR-1.2: Given a title plus optional description and priority, all fields are stored as provided.
- AC-FR-1.3: Given no priority, priority defaults to MEDIUM.
- AC-FR-1.4: Given an empty or blank title, creation is rejected with a validation error (classification: CONFIRMED).
- AC-FR-1.5: Given a priority outside {LOW, MEDIUM, HIGH}, creation is rejected with a validation error (classification: CONFIRMED).

**FR-2 — Read tasks**
- AC-FR-2.1: Listing returns all persisted tasks in a deterministic order.
- AC-FR-2.2: Retrieving a task by a valid ID returns that task's full fields (id, title, description, priority, completed).
- AC-FR-2.3: Retrieving a task by a non-existent ID raises a distinct "not found" error (classification: CONFIRMED).

**FR-3 — Update task**
- AC-FR-3.1: Given a valid ID and any subset of updatable fields (title, description, priority, completed), only those fields are changed; others remain unchanged.
- AC-FR-3.2: Updating a non-existent ID raises a distinct "not found" error (classification: CONFIRMED).
- AC-FR-3.3: Updating with an empty title or invalid priority is rejected (validation) (classification: CONFIRMED).

**FR-4 — Delete task**
- AC-FR-4.1: Given a valid ID, the task is removed and no longer appears in listings.
- AC-FR-4.2: Deleting a non-existent ID raises a distinct "not found" error (classification: CONFIRMED).
- AC-FR-4.3: Deletion is persistent (task absent after restart) (classification: CONFIRMED).

**FR-5 — Priorities**
- AC-FR-5.1: Priority domain is exactly {LOW, MEDIUM, HIGH}; no other values are accepted (classification: CONFIRMED).
- AC-FR-5.2: Default priority for a newly created task is MEDIUM (classification: CONFIRMED).
- AC-FR-5.3: Each task has exactly one priority at any time (classification: CONFIRMED).

**FR-6 — Priority filter**
- AC-FR-6.1: Filtering by LOW returns only tasks with priority LOW.
- AC-FR-6.2: Filtering by MEDIUM returns only tasks with priority MEDIUM.
- AC-FR-6.3: Filtering by HIGH returns only tasks with priority HIGH.
- AC-FR-6.4: Filtering with an invalid priority value is rejected (classification: CONFIRMED).
- AC-FR-6.5: Filtering on an empty task set returns an empty result (no error) (classification: INFERRED).

**FR-7 — Input validation**
- AC-FR-7.1: Empty or blank (whitespace-only) titles are rejected with a clear validation error.
- AC-FR-7.2: Priority values outside {LOW, MEDIUM, HIGH} are rejected with a clear validation error.
- AC-FR-7.3: References to non-existent task IDs are rejected with a distinct error separate from validation errors.

**FR-8 — Data persistence**
- AC-FR-8.1: Tasks created in one process run are readable after the process is restarted.
- AC-FR-8.2: The persistence store is a single file (JSON) located at a configurable/default path.
- AC-FR-8.3: If the store file does not exist on startup, the system starts with an empty task set (no crash) (classification: INFERRED).
- AC-FR-8.4: Concurrent writes are not required for v1 (single-user) (classification: INFERRED).

**FR-9 — Invalid operation handling**
- AC-FR-9.1: Get/Update/Delete on a non-existent ID raises a `TaskNotFoundError` (or equivalent distinct exception) — not a generic exception, not silent success.
- AC-FR-9.2: Validation failures raise a `ValidationError` (or equivalent) distinct from `TaskNotFoundError`.
- AC-FR-9.3: Errors carry a human-readable message identifying the offending field/ID.

**FR-10 — Completion status**
- AC-FR-10.1: New tasks default to `completed = false` (classification: INFERRED).
- AC-FR-10.2: Completion status can be toggled via update (classification: INFERRED).

---

## 3. Non-Functional Requirements

| ID | Requirement | Classification |
|----|-------------|----------------|
| NFR-1 | **Testability:** All functional requirements shall be covered by automated unit tests using Python `unittest`. | CONFIRMED |
| NFR-2 | **No external dependencies:** The application and tests shall use only the Python standard library (no `pip install`). | CONFIRMED |
| NFR-3 | **Determinism:** Task IDs shall be deterministic (e.g., sequential integers or UUID4) and listings shall be in a stable order. | INFERRED |
| NFR-4 | **Local-first:** All data is stored locally on disk; no network, database server, or cloud service is required. | CONFIRMED |
| NFR-5 | **Performance:** CRUD and filter operations on up to 1,000 tasks shall complete in under 1 second. | PROPOSED |
| NFR-6 | **Error clarity:** Every failure shall produce a message that names the relevant field or ID so a user can self-correct. | INFERRED |

### Acceptance Criteria (non-functional)

- AC-NFR-1.1: A test module exists covering FR-1 through FR-10 with at least one test per acceptance criterion.
- AC-NFR-2.1: `requirements.txt` is empty or absent; no third-party packages are imported.
- AC-NFR-4.1: The application runs entirely offline with no network calls.
- AC-NFR-5.1: (Proposed) 1,000-task load test completes within 1 second — not yet implemented (classification: PROPOSED).

---

## 4. Ambiguities & BLOCKED Items

The following items require a decision from the Orchestrator before implementation can proceed with full confidence:

1. **Interface shape (CLI vs. library):** The requirement states "task management application" but does not specify whether the interface is a command-line interface (CLI) with `argparse`, a Python library/module with functions/classes, or both. Recommendation: implement a library core plus a thin CLI wrapper. Classification: **PROPOSED** (needs confirmation).
2. **Persistence file path:** The default path for the JSON store is unspecified (e.g., `./tasks.json` in CWD vs. an app-data directory). Classification: **PROPOSED** (default `tasks.json` in working directory).
3. **Task ID scheme:** Whether IDs are sequential integers or UUIDs is unspecified. Classification: **INFERRED** (sequential integers are simpler and deterministic).
4. **.NET runtime:** .NET 10 is not installed in this environment, so it cannot be the runtime. Classification: **BLOCKED** for .NET; Python is the only viable zero-install option alongside Node (which would require installing a test framework).
5. **Task descriptions:** Whether descriptions are required or optional is unspecified; assumed optional. Classification: **INFERRED**.
6. **Bulk operations:** Bulk create/delete/filter-by-multiple-priorities are unspecified; out of scope for v1. Classification: **PROPOSED** (post-v1).

**No items are currently BLOCKED from a requirements-signoff standpoint** — all functional requirements are CONFIRMED. The only BLOCKED classification applies to the .NET runtime option (unavailable). Proceeding with Python + `unittest` does not require any further decision.

---

## 5. Recommendation (Runtime & Test Framework)

**Python 3.12.10 + `unittest` (stdlib).**

Rationale:
- Python 3.12.10 is confirmed installed.
- `unittest` is part of the standard library — zero installation, zero `requirements.txt` dependencies.
- Node.js v24.22.1 is available but would require installing a test framework (Jest/Mocha/via npm), adding setup friction.
- .NET 10 is not installed in this environment.

This is the simplest, fastest path to a working, tested application and satisfies NFR-2 (no external dependencies).

---

## 6. Sign-off

Prepared by: Business Analyst subagent (real OpenCode subagent execution)  
File: `live_test_workspace/requirements.md`  
Next step: Orchestrator review → confirm ambiguities → hand off to implementation.
