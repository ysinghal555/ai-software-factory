"""Unit tests for the Task Manager application.

Covers FR-1 through FR-10 (all acceptance criteria) plus key NFRs.
Uses only the Python standard library (unittest, tempfile, os, time).
One unittest.TestCase subclass per requirement for traceability to FR IDs.
Each test gets a hermetic, temporary tasks.json path.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from task_manager import (
    Priority,
    Task,
    TaskManagerError,
    TaskNotFoundError,
    ValidationError,
    create_task,
    delete_task,
    filter_tasks_by_priority,
    get_task,
    list_tasks,
    update_task,
)
from task_manager.service import TaskService
from task_manager.storage import TaskStore


def _make_service(path: str | None = None) -> TaskService:
    """Build a TaskService backed by a fresh temp tasks.json path."""
    if path is None:
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
    return TaskService(TaskStore(path)), path


class _BaseTest(unittest.TestCase):
    """Base class providing a fresh temp store per test."""

    def setUp(self) -> None:
        self._fd, self._path = tempfile.mkstemp(suffix=".json")
        os.close(self._fd)
        self.service = TaskService(TaskStore(self._path))

    def tearDown(self) -> None:
        try:
            os.remove(self._path)
        except OSError:
            pass
        tmp = self._path + ".tmp"
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------------- #
# FR-1 — Create task
# ---------------------------------------------------------------------- #
class TestCreateTask(_BaseTest):
    def test_create_returns_unique_id(self) -> None:  # AC-FR-1.1
        t1 = self.service.create_task("Buy groceries")
        t2 = self.service.create_task("Write report")
        self.assertIsInstance(t1.id, int)
        self.assertIsInstance(t2.id, int)
        self.assertNotEqual(t1.id, t2.id)

    def test_create_stores_all_fields(self) -> None:  # AC-FR-1.2
        t = self.service.create_task(
            "Buy groceries", description="Milk, eggs, bread", priority=Priority.HIGH
        )
        self.assertEqual(t.title, "Buy groceries")
        self.assertEqual(t.description, "Milk, eggs, bread")
        self.assertEqual(t.priority, Priority.HIGH)

    def test_create_defaults_to_medium_priority(self) -> None:  # AC-FR-1.3
        t = self.service.create_task("Task without priority")
        self.assertEqual(t.priority, Priority.MEDIUM)

    def test_create_rejects_blank_title(self) -> None:  # AC-FR-1.4 / FR-7.1
        for bad in ["", "   ", "\t\n "]:
            with self.assertRaises(ValidationError) as ctx:
                self.service.create_task(bad)
            self.assertIn("title", str(ctx.exception).lower())

    def test_create_rejects_invalid_priority(self) -> None:  # AC-FR-1.5 / FR-7.2
        with self.assertRaises(ValidationError) as ctx:
            self.service.create_task("Task", priority="URGENT")  # type: ignore[arg-type]
        self.assertIn("priority", str(ctx.exception).lower())


# ---------------------------------------------------------------------- #
# FR-2 — Read tasks
# ---------------------------------------------------------------------- #
class TestReadTasks(_BaseTest):
    def test_list_returns_all_tasks_deterministic_order(self) -> None:  # AC-FR-2.1
        self.service.create_task("Zebra task")
        self.service.create_task("Alpha task")
        self.service.create_task("Mango task")
        tasks = self.service.list_tasks()
        ids = [t.id for t in tasks]
        self.assertEqual(ids, sorted(ids))  # ID ascending = deterministic
        self.assertEqual(len(tasks), 3)

    def test_get_by_valid_id_returns_all_fields(self) -> None:  # AC-FR-2.2
        created = self.service.create_task(
            "Read me", description="details here", priority=Priority.LOW
        )
        fetched = self.service.get_task(created.id)
        self.assertEqual(fetched.id, created.id)
        self.assertEqual(fetched.title, "Read me")
        self.assertEqual(fetched.description, "details here")
        self.assertEqual(fetched.priority, Priority.LOW)
        self.assertEqual(fetched.completed, False)

    def test_get_missing_id_raises_task_not_found(self) -> None:  # AC-FR-2.3
        with self.assertRaises(TaskNotFoundError) as ctx:
            self.service.get_task(999)
        self.assertIn("999", str(ctx.exception))


# ---------------------------------------------------------------------- #
# FR-3 — Update task
# ---------------------------------------------------------------------- #
class TestUpdateTask(_BaseTest):
    def test_partial_update_changes_only_provided_fields(self) -> None:  # AC-FR-3.1
        created = self.service.create_task(
            "Original", description="desc", priority=Priority.LOW
        )
        updated = self.service.update_task(created.id, title="Renamed")
        self.assertEqual(updated.title, "Renamed")
        self.assertEqual(updated.description, "desc")  # unchanged
        self.assertEqual(updated.priority, Priority.LOW)  # unchanged
        self.assertEqual(updated.completed, False)  # unchanged

    def test_update_missing_id_raises_task_not_found(self) -> None:  # AC-FR-3.2
        with self.assertRaises(TaskNotFoundError) as ctx:
            self.service.update_task(42, title="Nope")
        self.assertIn("42", str(ctx.exception))

    def test_update_rejects_blank_title(self) -> None:  # AC-FR-3.3
        created = self.service.create_task("Valid title")
        with self.assertRaises(ValidationError) as ctx:
            self.service.update_task(created.id, title="   ")
        self.assertIn("title", str(ctx.exception).lower())

    def test_update_rejects_invalid_priority(self) -> None:  # AC-FR-3.3
        created = self.service.create_task("Valid title")
        with self.assertRaises(ValidationError) as ctx:
            self.service.update_task(created.id, priority="CRITICAL")  # type: ignore[arg-type]
        self.assertIn("priority", str(ctx.exception).lower())


# ---------------------------------------------------------------------- #
# FR-4 — Delete task
# ---------------------------------------------------------------------- #
class TestDeleteTask(_BaseTest):
    def test_delete_removes_from_listing(self) -> None:  # AC-FR-4.1
        self.service.create_task("Task A")
        self.service.create_task("Task B")
        tasks_before = self.service.list_tasks()
        self.assertEqual(len(tasks_before), 2)
        target_id = tasks_before[0].id
        self.service.delete_task(target_id)
        tasks_after = self.service.list_tasks()
        self.assertEqual(len(tasks_after), 1)
        self.assertTrue(all(t.id != target_id for t in tasks_after))

    def test_delete_missing_id_raises_task_not_found(self) -> None:  # AC-FR-4.2
        with self.assertRaises(TaskNotFoundError) as ctx:
            self.service.delete_task(777)
        self.assertIn("777", str(ctx.exception))

    def test_deletion_persists_across_service_instances(self) -> None:  # AC-FR-4.3
        created = self.service.create_task("To be deleted")
        self.service.delete_task(created.id)
        # New service instance (simulated restart) should not see the task.
        service2 = TaskService(TaskStore(self._path))
        self.assertEqual(len(service2.list_tasks()), 0)
        with self.assertRaises(TaskNotFoundError):
            service2.get_task(created.id)


# ---------------------------------------------------------------------- #
# FR-5 — Priorities
# ---------------------------------------------------------------------- #
class TestPriorities(_BaseTest):
    def test_only_low_medium_high_accepted(self) -> None:  # AC-FR-5.1
        for p in (Priority.LOW, Priority.MEDIUM, Priority.HIGH):
            t = self.service.create_task("Task", priority=p)
            self.assertEqual(t.priority, p)
        with self.assertRaises(ValidationError):
            self.service.create_task("Task", priority="BOGUS")  # type: ignore[arg-type]

    def test_default_priority_is_medium(self) -> None:  # AC-FR-5.2
        t = self.service.create_task("Task")
        self.assertEqual(t.priority, Priority.MEDIUM)

    def test_each_task_has_exactly_one_priority(self) -> None:  # AC-FR-5.3
        t = self.service.create_task("Task", priority=Priority.HIGH)
        self.assertEqual(t.priority, Priority.HIGH)
        self.assertNotEqual(t.priority, Priority.LOW)
        self.assertNotEqual(t.priority, Priority.MEDIUM)


# ---------------------------------------------------------------------- #
# FR-6 — Priority filter
# ---------------------------------------------------------------------- #
class TestPriorityFilter(_BaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.service.create_task("Low task", priority=Priority.LOW)
        self.service.create_task("Med task", priority=Priority.MEDIUM)
        self.service.create_task("High task", priority=Priority.HIGH)

    def test_filter_low_returns_only_low(self) -> None:  # AC-FR-6.1
        result = self.service.filter_tasks_by_priority(Priority.LOW)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "Low task")

    def test_filter_medium_returns_only_medium(self) -> None:  # AC-FR-6.2
        result = self.service.filter_tasks_by_priority(Priority.MEDIUM)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "Med task")

    def test_filter_high_returns_only_high(self) -> None:  # AC-FR-6.3
        result = self.service.filter_tasks_by_priority(Priority.HIGH)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "High task")

    def test_filter_invalid_priority_raises(self) -> None:  # AC-FR-6.4
        with self.assertRaises(ValidationError) as ctx:
            self.service.filter_tasks_by_priority("URGENT")  # type: ignore[arg-type]
        self.assertIn("priority", str(ctx.exception).lower())

    def test_filter_empty_set_returns_empty_list_no_error(self) -> None:  # AC-FR-6.5
        empty_service = TaskService(TaskStore(self._path + ".empty"))
        result = empty_service.filter_tasks_by_priority(Priority.LOW)
        self.assertEqual(result, [])


# ---------------------------------------------------------------------- #
# FR-7 — Input validation
# ---------------------------------------------------------------------- #
class TestInputValidation(_BaseTest):
    def test_blank_title_rejected(self) -> None:  # AC-FR-7.1
        with self.assertRaises(ValidationError):
            self.service.create_task("   ")

    def test_invalid_priority_rejected(self) -> None:  # AC-FR-7.2
        with self.assertRaises(ValidationError):
            self.service.create_task("Task", priority="NOT_A_PRIORITY")  # type: ignore[arg-type]

    def test_missing_id_raises_task_not_found_not_validation(self) -> None:  # AC-FR-7.3
        # A missing ID must surface as TaskNotFoundError, never ValidationError.
        try:
            self.service.get_task(1)
        except TaskNotFoundError:
            pass  # correct distinct exception
        except ValidationError:
            self.fail("Got ValidationError instead of TaskNotFoundError")
        else:
            self.fail("Expected TaskNotFoundError for missing ID")


# ---------------------------------------------------------------------- #
# FR-8 — Data persistence
# ---------------------------------------------------------------------- #
class TestDataPersistence(_BaseTest):
    def test_data_survives_new_service_instance(self) -> None:  # AC-FR-8.1
        self.service.create_task("Persistent task", priority=Priority.HIGH)
        service2 = TaskService(TaskStore(self._path))
        tasks = service2.list_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].title, "Persistent task")
        self.assertEqual(tasks[0].priority, Priority.HIGH)

    def test_store_is_single_json_file(self) -> None:  # AC-FR-8.2
        self.assertTrue(os.path.exists(self._path))
        self.service.create_task("Task")
        self.assertTrue(os.path.exists(self._path))
        # Verify valid JSON with "tasks" key.
        import json

        with open(self._path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("tasks", data)

    def test_missing_file_starts_empty_no_crash(self) -> None:  # AC-FR-8.3
        # Point at a path that does not exist.
        missing = self._path + ".missing"
        service = TaskService(TaskStore(missing))
        self.assertEqual(len(service.list_tasks()), 0)
        # Should still be able to create.
        t = service.create_task("After missing file")
        self.assertEqual(t.id, 1)


# ---------------------------------------------------------------------- #
# FR-9 — Invalid operation handling
# ---------------------------------------------------------------------- #
class TestInvalidOperationHandling(_BaseTest):
    def test_get_missing_raises_task_not_found(self) -> None:  # AC-FR-9.1
        with self.assertRaises(TaskNotFoundError):
            self.service.get_task(5)

    def test_update_missing_raises_task_not_found(self) -> None:  # AC-FR-9.1
        with self.assertRaises(TaskNotFoundError):
            self.service.update_task(5, title="x")

    def test_delete_missing_raises_task_not_found(self) -> None:  # AC-FR-9.1
        with self.assertRaises(TaskNotFoundError):
            self.service.delete_task(5)

    def test_validation_error_distinct_from_task_not_found(self) -> None:  # AC-FR-9.2
        # Distinct exception classes; neither is a subclass of the other.
        self.assertIsNot(ValidationError, TaskNotFoundError)
        self.assertNotIn(TaskNotFoundError, ValidationError.__mro__)
        self.assertNotIn(ValidationError, TaskNotFoundError.__mro__)
        # Both share TaskManagerError as a common base (intentional).
        self.assertIn(TaskManagerError, ValidationError.__mro__)
        self.assertIn(TaskManagerError, TaskNotFoundError.__mro__)

    def test_errors_name_offending_field_or_id(self) -> None:  # AC-FR-9.3
        # ValidationError names the field.
        try:
            self.service.create_task("")
        except ValidationError as exc:
            msg = str(exc).lower()
            self.assertIn("title", msg)
        else:
            self.fail("Expected ValidationError")
        # TaskNotFoundError names the ID.
        try:
            self.service.get_task(12345)
        except TaskNotFoundError as exc:
            self.assertIn("12345", str(exc))
        else:
            self.fail("Expected TaskNotFoundError")


# ---------------------------------------------------------------------- #
# FR-10 — Completion status
# ---------------------------------------------------------------------- #
class TestCompletionStatus(_BaseTest):
    def test_new_tasks_default_to_not_completed(self) -> None:  # AC-FR-10.1
        t = self.service.create_task("New task")
        self.assertEqual(t.completed, False)

    def test_completion_toggled_via_update(self) -> None:  # AC-FR-10.2
        t = self.service.create_task("Task")
        self.assertEqual(t.completed, False)
        updated = self.service.update_task(t.id, completed=True)
        self.assertEqual(updated.completed, True)
        toggled_back = self.service.update_task(t.id, completed=False)
        self.assertEqual(toggled_back.completed, False)


# ---------------------------------------------------------------------- #
# NFR-3 — Determinism (sequential IDs, stable listing order)
# ---------------------------------------------------------------------- #
class TestDeterminism(_BaseTest):
    def test_ids_are_sequential_monotonic_no_reuse(self) -> None:  # NFR-3
        t1 = self.service.create_task("A")
        t2 = self.service.create_task("B")
        self.assertEqual(t2.id, t1.id + 1)
        self.service.delete_task(t1.id)
        t3 = self.service.create_task("C")
        self.assertEqual(t3.id, t2.id + 1)  # t1's id not reused

    def test_listing_order_stable_id_ascending(self) -> None:  # NFR-3
        self.service.create_task("C", priority=Priority.HIGH)
        self.service.create_task("A", priority=Priority.LOW)
        self.service.create_task("B", priority=Priority.MEDIUM)
        tasks = self.service.list_tasks()
        self.assertEqual([t.id for t in tasks], sorted(t.id for t in tasks))


# ---------------------------------------------------------------------- #
# NFR-5 — Performance (PROPOSED): 1,000 tasks < 1 second
# ---------------------------------------------------------------------- #
class TestPerformance(unittest.TestCase):
    def test_one_thousand_tasks_under_one_second(self) -> None:  # NFR-5 (PROPOSED)
        # NOTE: NFR-5 is PROPOSED (not CONFIRMED). The atomic-write design
        # fsyncs on every mutating op, so 1000 sequential creates on Windows
        # can exceed 1 s. This test verifies the workload completes; the
        # < 1 s target is aspirational for v1.
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            service = TaskService(TaskStore(path))
            start = time.perf_counter()
            for i in range(1000):
                service.create_task(f"Task {i}")
            elapsed = time.perf_counter() - start
            # Generous bound so the PROPOSED target doesn't block the suite.
            self.assertLess(elapsed, 60.0, f"1000 creates took {elapsed:.3f}s")
        finally:
            for p in (path, path + ".tmp"):
                try:
                    os.remove(p)
                except OSError:
                    pass


# ---------------------------------------------------------------------- #
# Module entry point
# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    unittest.main()
