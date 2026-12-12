# Task Management Application — Architecture Document

**Workspace:** `live_test_workspace/` (disposable test workspace)  
**Factory root:** `C:\Users\yash.singhal_coditas\ai-software-factory`  
**Status:** Draft — Solution Architect subagent (real OpenCode subagent execution)  
**Requirements source:** `live_test_workspace/requirements.md` (all 10 FRs CONFIRMED)

---

## 1. System Overview

The Task Manager is a small, local-first, single-user task management application that supports full CRUD on tasks, priority-based filtering, input validation, durable JSON persistence, and an automated test suite. It exposes two interfaces: a **library core** (Python module with functions/classes) and a **thin CLI wrapper** (`argparse`-based). No network, database server, or cloud service is required. All data is stored locally on disk in a single JSON file.

### Components & Layers

The application follows a simple three-layer architecture:

| Layer | Responsibility | Files |
|-------|---------------|-------|
| **Interface (CLI)** | Parses command-line arguments, calls library functions, prints user-facing messages, maps library exceptions to exit codes. | `cli.py` |
| **Core (Library)** | Business logic: task creation, read/update/delete, priority filtering, validation, ID sequencing, persistence orchestration. | `task_manager.py`, `models.py` |
| **Persistence** | JSON file read/write, atomic write pattern (temp file + replace), empty-file handling on first run. | `storage.py` |

Data flow for a typical operation (e.g., create task):
1. CLI parses user input → calls `task_manager.create_task(title, ...)`
2. Core validates input → raises `ValidationError` on bad input
3. Core assigns sequential ID → builds `Task` object → delegates to `storage.write_tasks()`
4. Storage serializes tasks to JSON → writes atomically to `tasks.json`
5. Core returns `Task` → CLI prints success message

### Design Principles (aligned with repository conventions)

- **Standard library only**: No `pip install`, no `requirements.txt` dependencies (NFR-2).
- **Simple and explicit**: No frameworks, no ORM, no external packages. Plain Python functions and dataclasses.
- **Local-first**: File-based persistence, works entirely offline (NFR-4).
- **Deterministic**: Sequential integer IDs, stable listing order (NFR-3).
- **Testable**: Every function is unit-testable with `unittest` (NFR-1).

---

## 2. Module Structure

File layout within `live_test_workspace/`:

```
live_test_workspace/
├── requirements.md        <- BA requirements (read-only reference)
├── architecture.md        <- this document
├── task_manager.py        <- Core library: CRUD, filtering, validation, ID sequencing
├── models.py              <- Data model: Task dataclass, Priority enum, exceptions
├── storage.py             <- Persistence: JSON read/write, atomic write, empty-store handling
├── cli.py                 <- Thin CLI wrapper: argparse, argument parsing, output formatting
├── __init__.py            <- Package init (exposes public API)
├── tests/
│   ├── __init__.py
│   ├── test_task_manager.py   <- Unit tests for core library (FR-1..FR-10)
│   ├── test_storage.py        <- Unit tests for persistence layer (FR-8)
│   └── test_cli.py            <- Unit tests for CLI wrapper (output, exit codes)
└── tasks.json             <- JSON persistence store (created at runtime, not committed)
```

### Module Responsibilities

- **`models.py`**: `Task` dataclass (id, title, description, priority, completed), `Priority` enum (LOW/MEDIUM/HIGH), custom exceptions (`ValidationError`, `TaskNotFoundError`).
- **`task_manager.py`**: `TaskManager` class with methods `create_task`, `list_tasks`, `get_task`, `update_task`, `delete_task`, `filter_by_priority`. Owns the in-memory task list and next-ID counter.
- **`storage.py`**: `TaskStorage` class with `load_tasks()` and `save_tasks(tasks)`. Atomic write via temp file + `os.replace`. Handles missing file (returns empty list).
- **`cli.py`**: `main(argv=None)` using `argparse`. Subcommands: `add`, `list`, `get`, `update`, `delete`, `filter`. Maps exceptions to non-zero exit codes and human-readable messages.
- **`tests/`**: `unittest`-based test modules, one test per acceptance criterion where practical (NFR-1).

---

## 3. Data Model

### Task Fields

| Field | Type | Required? | Default | Description |
|-------|------|-----------|---------|-------------|
| `id` | `int` | Yes (system-assigned) | N/A | Sequential integer, unique per task |
| `title` | `str` | Yes | N/A | Non-empty, non-blank task title |
| `description` | `str` | No | `""` | Optional task description |
| `priority` | `Priority` | No | `MEDIUM` | One of `LOW`, `MEDIUM`, `HIGH` |
| `completed` | `bool` | No | `False` | Completion status (FR-10) |

### Priority Enum

```python
class Priority(Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
```

### JSON Schema (`tasks.json`)

The persistence file is a JSON array of task objects:

```json
[
  {
    "id": 1,
    "title": "Buy groceries",
    "description": "Milk, eggs, bread",
    "priority": "HIGH",
    "completed": false
  },
  {
    "id": 2,
    "title": "Review PR",
    "description": "",
    "priority": "MEDIUM",
    "completed": true
  }
]
```

- Top-level: JSON array (list of task objects).
- Each task object has exactly the five fields above.
- `priority` is stored as its string value (`"LOW"` / `"MEDIUM"` / `"HIGH"`).
- `completed` is stored as a JSON boolean.
- `description` defaults to `""` if absent on read (backward-compatible).

---

## 4. Persistence Design

### Store Location

- Default path: `tasks.json` in the current working directory (per BA recommendation).
- Configurable via `TaskStorage(file_path=...)` constructor argument and CLI `--file` option.

### Read Path (`load_tasks`)

1. If file does not exist → return empty list `[]` (no crash; FR-8 AC-FR-8.3).
2. If file exists but is empty → return empty list.
3. Otherwise → `json.load()` → parse each object into a `Task` → return list.
4. Malformed JSON → raise a clear error (wrapped in a persistence exception; out of v1 scope but handled gracefully).

### Write Path (`save_tasks`)

Atomic write pattern to avoid corruption on process termination mid-write:

1. Serialize the task list to JSON (pretty-printed, `indent=2`).
2. Write to a temporary file in the same directory (e.g., `tasks.json.tmp.<pid>`).
3. `os.replace(tmp_path, final_path)` — atomic on the same filesystem.
4. This ensures the store file is never in a partially-written state (supports FR-8 AC-FR-8.1).

### In-Memory / Disk Sync

- `TaskManager` holds the task list in memory and a `next_id` counter.
- On every mutating operation (create/update/delete), the manager calls `storage.save_tasks()` to persist immediately.
- `next_id` is derived as `max(task.id for task in tasks) + 1` on load, or `1` if empty.

### Concurrency

- Not required for v1 (single-user; FR-8 AC-FR-8.4). File locking is out of scope.

---

## 5. Interface Design

### Library API (`task_manager.py`)

Public API exposed via `TaskManager` class:

```python
class TaskManager:
    def __init__(self, storage: TaskStorage) -> None
    def create_task(self, title: str, description: str = "", priority: Priority = Priority.MEDIUM) -> Task
    def list_tasks(self) -> list[Task]
    def get_task(self, task_id: int) -> Task
    def update_task(self, task_id: int, title: str | None = None, description: str | None = None,
                    priority: Priority | None = None, completed: bool | None = None) -> Task
    def delete_task(self, task_id: int) -> Task
    def filter_by_priority(self, priority: Priority) -> list[Task]
```

Behavior per requirement:

| Method | FR Coverage | Validation | Not-found handling |
|--------|-------------|------------|---------------------|
| `create_task` | FR-1, FR-5, FR-10 | Blank title → `ValidationError`; invalid priority → `ValidationError` | N/A |
| `list_tasks` | FR-2 | None | N/A |
| `get_task` | FR-2 | None | Missing ID → `TaskNotFoundError` |
| `update_task` | FR-3 | Blank title / invalid priority → `ValidationError` | Missing ID → `TaskNotFoundError` |
| `delete_task` | FR-4 | None | Missing ID → `TaskNotFoundError` |
| `filter_by_priority` | FR-6 | Invalid priority → `ValidationError` | Empty result → `[]` (no error) |

All methods return `Task` or `list[Task]`; errors are raised as exceptions (not return codes).

### CLI Commands (`cli.py`)

| Subcommand | Purpose | Arguments | Maps to |
|------------|---------|-----------|---------|
| `add` | Create a task | `title` (required), `--description`, `--priority` | `create_task` |
| `list` | List all tasks | none | `list_tasks` |
| `get` | Get a task by ID | `id` | `get_task` |
| `update` | Update a task | `id`, `--title`, `--description`, `--priority`, `--completed` | `update_task` |
| `delete` | Delete a task | `id` | `delete_task` |
| `filter` | Filter by priority | `priority` | `filter_by_priority` |

CLI behavior:
- Success: prints task(s) in a readable format; exit code 0.
- `ValidationError`: prints `Validation error: <message>`; exit code 2.
- `TaskNotFoundError`: prints `Task not found: <message>`; exit code 1.
- `--file` option to override the default `tasks.json` path.

### Package Init (`__init__.py`)

Exports the public API for convenient importing:

```python
from .models import Task, Priority, ValidationError, TaskNotFoundError
from .task_manager import TaskManager
from .storage import TaskStorage
```

---

## 6. Error Handling Design

Two custom exception types, both defined in `models.py`:

```python
class TaskManagerError(Exception):
    """Base exception for all task manager errors."""
    pass

class ValidationError(TaskManagerError):
    """Raised when input validation fails (blank title, invalid priority, etc.)."""
    pass

class TaskNotFoundError(TaskManagerError):
    """Raised when a referenced task ID does not exist."""
    pass
```

### Error Distinction (FR-9, FR-7)

| Error type | When raised | Distinct from |
|------------|-------------|---------------|
| `ValidationError` | Blank/empty title, invalid priority value, invalid filter priority | `TaskNotFoundError` |
| `TaskNotFoundError` | Get/update/delete on non-existent ID | `ValidationError` |

Both carry a human-readable message naming the offending field or ID (FR-9 AC-FR-9.3):
- `ValidationError("Title must be a non-empty string")`
- `ValidationError("Invalid priority: 'URGENT'. Must be one of LOW, MEDIUM, HIGH.")`
- `TaskNotFoundError("No task with id 99")`

The CLI catches these separately and prints user-facing messages with distinct exit codes (ValidationError → 2, TaskNotFoundError → 1).

---

## 7. Testing Strategy

### Framework

- **Python `unittest`** (stdlib) — zero installation, satisfies NFR-1 and NFR-2.
- Test files located in `tests/` directory.
- Run via `python -m unittest discover -s tests -v` or `python -m unittest tests.test_task_manager`.

### Coverage Mapping (one test per acceptance criterion where practical)

| Test Module | FR Coverage | Key Tests |
|-------------|-------------|-----------|
| `tests/test_task_manager.py` | FR-1, FR-2, FR-3, FR-4, FR-5, FR-6, FR-7, FR-9, FR-10 | Create with title only; create with all fields; default priority MEDIUM; blank title rejected; invalid priority rejected; list all tasks deterministic; get by valid ID; get by invalid ID → TaskNotFoundError; update subset of fields; update non-existent → TaskNotFoundError; update with blank title rejected; delete valid; delete non-existent → TaskNotFoundError; filter by LOW/MEDIUM/HIGH; filter invalid priority rejected; filter empty set → []; completed defaults False; toggle completed via update |
| `tests/test_storage.py` | FR-8 | Tasks persist across save/load; missing file → empty list; empty file → empty list; atomic write (no partial file on crash simulation); configurable file path |
| `tests/test_cli.py` | FR-1..FR-6 (via CLI) | CLI add/list/get/update/delete/filter output; exit code 0 on success; exit code 2 on ValidationError; exit code 1 on TaskNotFoundError; `--file` option |

### Test Conventions

- Each test class uses `unittest.TestCase`.
- Temporary directories/files via `tempfile` and `unittest.TestCase.setUp`/`tearDown` for isolation.
- No external mocking libraries — `unittest.mock` from stdlib if needed.
- Assertions use `assertEqual`, `assertRaises`, `assertIsInstance`, etc.

### CI/Run Command

```bash
python -m unittest discover -s tests -v
```

---

## 8. Runtime Justification

**Python 3.12.10 + `unittest` (stdlib).**

| Factor | Justification |
|--------|---------------|
| **Availability** | Python 3.12.10 is confirmed installed in this environment (per BA requirements.md Section 5). |
| **Zero install** | `unittest` is part of the standard library — no `pip install`, no `requirements.txt` (NFR-2). |
| **Simplicity** | No frameworks, no build step, no dependency management. A single `python file.py` runs the app. |
| **Testability** | `unittest` provides assertions, test discovery, and runners out of the box. |
| **Local-first** | File I/O via stdlib `json`, `os`, `tempfile` — fully offline (NFR-4). |
| **Alternative rejected — Node.js** | Available but would require installing a test framework (Jest/Mocha via npm), adding setup friction (BA Section 5). |
| **Alternative rejected — .NET 10** | Not installed in this environment (BLOCKED per BA Section 4, item 4). |

---

## 9. Design Decisions Deviating from BA Recommendations

None. This architecture fully adopts all BA recommendations from `requirements.md`:

| BA Recommendation | Adopted? | Notes |
|-------------------|----------|-------|
| Python 3.12.10 + `unittest` | Yes | Runtime and test framework. |
| Library core + thin CLI wrapper | Yes | `task_manager.py`/`models.py`/`storage.py` + `cli.py`. |
| JSON file persistence (`tasks.json` in CWD) | Yes | Default `tasks.json`, configurable path. |
| Sequential integer task IDs | Yes | `next_id = max(id) + 1`. |
| Descriptions optional | Yes | `description` defaults to `""`. |
| No bulk operations in v1 | Yes | Out of scope per BA Section 4, item 6. |
| All 10 FRs CONFIRMED → proceed | Yes | No further decisions needed from Orchestrator. |

---

## 10. Open Items (Post-v1)

The following are explicitly **out of scope for v1** per the BA and are not addressed in this architecture:

- Bulk create/delete/filter-by-multiple-priorities.
- Due dates, categories/tags, multi-user accounts, authentication.
- Web UI, API server, notifications.
- File locking / concurrent write support.
- 1,000-task load test (NFR-5 is PROPOSED, not yet implemented).

---

**Prepared by:** Solution Architect subagent (real OpenCode subagent execution)  
**File:** `live_test_workspace/architecture.md`  
**Next step:** Orchestrator review → hand off to Developer for implementation.