import json
import os
import uuid
from datetime import datetime

VALID_PRIORITIES = ("high", "medium", "low")


class TaskManager:
    def __init__(self, storage_path="tasks.json"):
        self.storage_path = storage_path
        self.tasks = self._load()

    def _load(self):
        if os.path.exists(self.storage_path):
            with open(self.storage_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return []

    def _save(self):
        with open(self.storage_path, "w", encoding="utf-8") as f:
            json.dump(self.tasks, f, indent=2)

    def add_task(self, title, priority="medium", due_date=None):
        if priority not in VALID_PRIORITIES:
            raise ValueError(f"Invalid priority: {priority}")
        task = {
            "id": str(uuid.uuid4()),
            "title": title,
            "completed": False,
            "priority": priority,
            "due_date": due_date,
        }
        self.tasks.append(task)
        self._save()
        return task

    def list_tasks(self, priority=None):
        if priority is not None:
            return [t for t in self.tasks if t.get("priority") == priority]
        return list(self.tasks)

    def complete_task(self, task_id):
        for t in self.tasks:
            if t["id"] == task_id:
                t["completed"] = True
                self._save()
                return True
        return False
