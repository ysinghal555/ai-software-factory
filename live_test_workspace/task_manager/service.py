"""Business logic layer: CRUD, filtering, validation, ID sequencing."""

from __future__ import annotations

from .exceptions import TaskNotFoundError, ValidationError
from .models import Priority, Task
from .storage import TaskStore


class TaskService:
    """Orchestrates CRUD + filtering for tasks.

    Responsibilities:
      - Assign sequential integer IDs (max+1, never reused).
      - Validate input (non-blank title, valid priority).
      - Raise ValidationError / TaskNotFoundError as appropriate.
      - Delegate persistence to TaskStore.
    """

    def __init__(self, store: TaskStore | None = None) -> None:
        self._store = store if store is not None else TaskStore()
        self._tasks: list[Task] = self._store.load()

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _next_id(self) -> int:
        """Return the next sequential integer ID (max+1, or 1 if empty)."""
        if not self._tasks:
            return 1
        return max(t.id for t in self._tasks) + 1

    def _save(self) -> None:
        self._store.save(self._tasks)

    def _find_index(self, task_id: int) -> int:
        """Return the index of the task with the given ID, or -1 if absent."""
        for i, t in enumerate(self._tasks):
            if t.id == task_id:
                return i
        return -1

    @staticmethod
    def _validate_title(title: str) -> None:
        if not isinstance(title, str) or not title.strip():
            raise ValidationError("Field 'title' must be a non-blank string.")

    @staticmethod
    def _validate_priority(priority) -> None:
        if not isinstance(priority, Priority):
            valid = ", ".join(m.name for m in Priority)
            raise ValidationError(
                f"Field 'priority' must be one of {valid}; got {priority!r}."
            )

    # ------------------------------------------------------------------ #
    # CRUD
    # ------------------------------------------------------------------ #
    def create_task(self, title: str, description: str = "", priority=Priority.MEDIUM) -> Task:
        """Create a new task, assign the next ID, persist, and return it."""
        self._validate_title(title)
        self._validate_priority(priority)
        task = Task(
            id=self._next_id(),
            title=title.strip(),
            description=description,
            priority=priority,
            completed=False,
        )
        self._tasks.append(task)
        self._save()
        return task

    def list_tasks(self) -> list[Task]:
        """Return all tasks in deterministic (ID ascending) order."""
        return sorted(self._tasks, key=lambda t: t.id)

    def get_task(self, task_id: int) -> Task:
        """Return the task with the given ID.

        Raises:
            TaskNotFoundError: if no task with that ID exists.
        """
        idx = self._find_index(task_id)
        if idx == -1:
            raise TaskNotFoundError(f"No task found with id '{task_id}'.")
        return self._tasks[idx]

    def update_task(
        self,
        task_id: int,
        title: str | None = None,
        description: str | None = None,
        priority: Priority | None = None,
        completed: bool | None = None,
    ) -> Task:
        """Partially update a task by ID; only provided fields change.

        Args:
            task_id: ID of the task to update.
            title: New title (must be non-blank if provided).
            description: New description.
            priority: New priority (must be valid if provided).
            completed: New completion status.

        Returns:
            The updated Task.

        Raises:
            TaskNotFoundError: if no task with that ID exists.
            ValidationError: if title is blank or priority is invalid.
        """
        idx = self._find_index(task_id)
        if idx == -1:
            raise TaskNotFoundError(f"No task found with id '{task_id}'.")

        task = self._tasks[idx]

        if title is not None:
            self._validate_title(title)
            task.title = title.strip()
        if description is not None:
            task.description = description
        if priority is not None:
            self._validate_priority(priority)
            task.priority = priority
        if completed is not None:
            task.completed = bool(completed)

        self._tasks[idx] = task
        self._save()
        return task

    def delete_task(self, task_id: int) -> None:
        """Remove the task with the given ID and persist.

        Raises:
            TaskNotFoundError: if no task with that ID exists.
        """
        idx = self._find_index(task_id)
        if idx == -1:
            raise TaskNotFoundError(f"No task found with id '{task_id}'.")
        del self._tasks[idx]
        self._save()

    # ------------------------------------------------------------------ #
    # Filtering
    # ------------------------------------------------------------------ #
    def filter_tasks_by_priority(self, priority: Priority) -> list[Task]:
        """Return all tasks with the given priority, in ID ascending order.

        Raises:
            ValidationError: if priority is not a valid Priority member.
        """
        self._validate_priority(priority)
        return sorted(
            (t for t in self._tasks if t.priority == priority),
            key=lambda t: t.id,
        )


# Module-level default store/service so the package can expose top-level
# convenience functions (create_task, list_tasks, ...) as required by the
# public API in task_manager/__init__.py. These delegate to a shared
# TaskService instance; callers needing isolation should instantiate
# TaskService directly with their own TaskStore.
_default_service = TaskService()


def create_task(title: str, description: str = "", priority=Priority.MEDIUM) -> Task:
    return _default_service.create_task(title, description, priority)


def list_tasks() -> list[Task]:
    return _default_service.list_tasks()


def get_task(task_id: int) -> Task:
    return _default_service.get_task(task_id)


def update_task(
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    priority: Priority | None = None,
    completed: bool | None = None,
) -> Task:
    return _default_service.update_task(
        task_id, title=title, description=description,
        priority=priority, completed=completed,
    )


def delete_task(task_id: int) -> None:
    _default_service.delete_task(task_id)


def filter_tasks_by_priority(priority: Priority) -> list[Task]:
    return _default_service.filter_tasks_by_priority(priority)
