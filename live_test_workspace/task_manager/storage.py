"""JSON persistence layer with atomic write pattern."""

from __future__ import annotations

import json
import os
from typing import Iterable

from .models import Task, tasks_to_json


class TaskStore:
    """Reads/writes the task list to a single JSON file using atomic writes.

    Atomic write pattern:
        1. Serialize to JSON string.
        2. Write to `tasks.json.tmp` in the same directory.
        3. Flush + os.fsync() to force data to disk.
        4. os.replace(tmp, final) — atomic on the same filesystem.

    If the store file does not exist on load, an empty task set is returned
    (no crash).
    """

    def __init__(self, path: str = "tasks.json") -> None:
        self.path = path
        self.tmp_path = path + ".tmp"

    def load(self) -> list[Task]:
        """Load all tasks from the store file.

        Returns an empty list if the file does not exist, or if it exists
        but is empty / blank (no crash on an empty store).
        """
        if not os.path.exists(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            raw = f.read()
        if not raw.strip():
            return []
        data = json.loads(raw)
        tasks: list[Task] = []
        for item in data.get("tasks", []):
            tasks.append(Task.from_dict(item))
        return tasks

    def save(self, tasks: Iterable[Task]) -> None:
        """Atomically persist the full task list to the store file.

        Args:
            tasks: Iterable of Task objects to persist.
        """
        task_list = list(tasks)
        payload = tasks_to_json(task_list)
        # Write to temp file in the same directory so os.replace is atomic
        # (same filesystem). Use text mode with utf-8.
        with open(self.tmp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(self.tmp_path, self.path)
