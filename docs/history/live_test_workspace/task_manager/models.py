"""Domain model: Task dataclass and Priority enum with JSON (de)serialization."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum


class Priority(Enum):
    """Priority domain: exactly one of {LOW, MEDIUM, HIGH}."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    @classmethod
    def parse(cls, value: str) -> "Priority":
        """Parse a string into a Priority, case-insensitive, normalized to uppercase.

        Raises ValueError if the value is not in {LOW, MEDIUM, HIGH}.
        """
        normalized = str(value).strip().upper()
        try:
            return cls[normalized]
        except KeyError:
            valid = ", ".join(m.name for m in cls)
            raise ValueError(
                f"Invalid priority '{value}'. Valid priorities are: {valid}."
            ) from None


@dataclass
class Task:
    """A single task.

    Attributes:
        id: Sequential integer identifier, system-assigned, never reused.
        title: Non-blank task title.
        description: Optional task description (default "").
        priority: One of Priority.LOW / Priority.MEDIUM / Priority.HIGH.
        completed: Boolean completion status (default False).
    """

    id: int
    title: str
    description: str = ""
    priority: Priority = Priority.MEDIUM
    completed: bool = False

    def to_dict(self) -> dict:
        """Serialize this Task to a JSON-friendly dict."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority.name,
            "completed": self.completed,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        """Deserialize a Task from a dict produced by :meth:`to_dict`."""
        return cls(
            id=int(data["id"]),
            title=str(data["title"]),
            description=str(data.get("description", "")),
            priority=Priority.parse(str(data["priority"])),
            completed=bool(data.get("completed", False)),
        )


def task_to_json(task: Task) -> str:
    """Serialize a single Task to a JSON string."""
    return json.dumps(task.to_dict(), indent=2)


def tasks_to_json(tasks: list[Task]) -> str:
    """Serialize a list of Tasks to the store JSON format."""
    return json.dumps({"tasks": [t.to_dict() for t in tasks]}, indent=2)
