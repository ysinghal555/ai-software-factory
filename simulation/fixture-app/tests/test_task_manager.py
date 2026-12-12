import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from task_manager import TaskManager


class TaskManagerTestCase(unittest.TestCase):
    def setUp(self):
        self.storage_path = "test_tasks.json"
        if os.path.exists(self.storage_path):
            os.remove(self.storage_path)
        self.tm = TaskManager(storage_path=self.storage_path)

    def tearDown(self):
        if os.path.exists(self.storage_path):
            os.remove(self.storage_path)

    def test_add_task(self):
        task = self.tm.add_task("Buy milk")
        self.assertEqual(task["title"], "Buy milk")
        self.assertFalse(task["completed"])
        self.assertIsNotNone(task["id"])
        self.assertEqual(len(self.tm.tasks), 1)

    def test_list_tasks(self):
        self.tm.add_task("Task A")
        self.tm.add_task("Task B")
        tasks = self.tm.list_tasks()
        self.assertEqual(len(tasks), 2)

    def test_complete_task(self):
        task = self.tm.add_task("Task A")
        result = self.tm.complete_task(task["id"])
        self.assertTrue(result)
        self.assertTrue(self.tm.tasks[0]["completed"])

    def test_complete_unknown_task(self):
        result = self.tm.complete_task("does-not-exist")
        self.assertFalse(result)

    def test_add_task_with_priority(self):
        task = self.tm.add_task("Urgent fix", priority="high")
        self.assertEqual(task["priority"], "high")

    def test_add_task_default_priority(self):
        task = self.tm.add_task("Routine")
        self.assertEqual(task["priority"], "medium")

    def test_list_tasks_filter_by_priority(self):
        self.tm.add_task("High task", priority="high")
        self.tm.add_task("Medium task", priority="medium")
        self.tm.add_task("Low task", priority="low")
        high = self.tm.list_tasks(priority="high")
        self.assertEqual(len(high), 1)
        self.assertEqual(high[0]["title"], "High task")

    def test_invalid_priority_rejected(self):
        with self.assertRaises(ValueError):
            self.tm.add_task("Bad", priority="critical")

    def test_add_task_with_due_date(self):
        task = self.tm.add_task("Submit report", due_date="2027-01-15")
        self.assertEqual(task["due_date"], "2027-01-15")

    def test_regression_priority_filter_still_works(self):
        # Regression test: priority filtering must still work after due dates added.
        self.tm.add_task("High task", priority="high", due_date="2027-01-01")
        self.tm.add_task("Medium task", priority="medium")
        high = self.tm.list_tasks(priority="high")
        self.assertEqual(len(high), 1)
        self.assertEqual(high[0]["priority"], "high")


if __name__ == "__main__":
    unittest.main()
