"""Domain exceptions for the Task Manager application."""


class TaskManagerError(Exception):
    """Base exception for all task-manager domain errors."""

    pass


class ValidationError(TaskManagerError, ValueError):
    """Raised when input fails validation (blank title, bad priority, etc.).

    Carries a human-readable message naming the offending field.
    """

    pass


class TaskNotFoundError(TaskManagerError, LookupError):
    """Raised when a referenced task ID does not exist.

    Carries a human-readable message naming the offending ID.
    """

    pass
