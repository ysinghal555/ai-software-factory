"""Thin argparse-based CLI wrapper for the Task Manager.

Delegates all business logic to the library core (task_manager.service).
No business logic lives here — only argument parsing, printing, and
error-to-exit-code mapping.

Exit codes:
    0 — success
    1 — validation error
    2 — task-not-found error (or unexpected error)
"""

from __future__ import annotations

import argparse
import sys

from task_manager import (
    Priority,
    TaskNotFoundError,
    ValidationError,
    create_task,
    delete_task,
    filter_tasks_by_priority,
    get_task,
    list_tasks,
    update_task,
)


def _print_task(task) -> None:
    print(
        f"id={task.id} | title={task.title!r} | "
        f"description={task.description!r} | priority={task.priority.name} | "
        f"completed={task.completed}"
    )


def _print_tasks(tasks) -> None:
    if not tasks:
        print("(no tasks)")
        return
    for t in tasks:
        _print_task(t)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Task Manager — local-first CLI task tracker.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # add
    p_add = sub.add_parser("add", help="Create a new task.")
    p_add.add_argument("--title", required=True, help="Task title (required, non-blank).")
    p_add.add_argument("--description", default="", help="Optional task description.")
    p_add.add_argument(
        "--priority",
        choices=[p.name for p in Priority],
        default="MEDIUM",
        help="Priority: LOW, MEDIUM, or HIGH (default MEDIUM).",
    )

    # list
    p_list = sub.add_parser("list", help="List all tasks.")
    p_list.add_argument(
        "--priority",
        choices=[p.name for p in Priority],
        help="Optional: filter by priority (LOW, MEDIUM, HIGH).",
    )

    # get
    p_get = sub.add_parser("get", help="Get a task by ID.")
    p_get.add_argument("id", type=int, help="Task ID.")

    # update
    p_update = sub.add_parser("update", help="Update a task by ID.")
    p_update.add_argument("id", type=int, help="Task ID.")
    p_update.add_argument("--title", default=None, help="New title.")
    p_update.add_argument("--description", default=None, help="New description.")
    p_update.add_argument(
        "--priority",
        choices=[p.name for p in Priority],
        default=None,
        help="New priority (LOW, MEDIUM, HIGH).",
    )
    p_update.add_argument(
        "--completed",
        choices=["true", "false"],
        default=None,
        help="New completion status (true/false).",
    )

    # delete
    p_delete = sub.add_parser("delete", help="Delete a task by ID.")
    p_delete.add_argument("id", type=int, help="Task ID.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "add":
            task = create_task(
                title=args.title,
                description=args.description,
                priority=Priority[args.priority],
            )
            print(f"Created task id={task.id}.")
            _print_task(task)
            return 0

        if args.command == "list":
            if args.priority is not None:
                tasks = filter_tasks_by_priority(Priority[args.priority])
            else:
                tasks = list_tasks()
            _print_tasks(tasks)
            return 0

        if args.command == "get":
            task = get_task(args.id)
            _print_task(task)
            return 0

        if args.command == "update":
            completed = None
            if args.completed is not None:
                completed = args.completed == "true"
            priority = None
            if args.priority is not None:
                priority = Priority[args.priority]
            task = update_task(
                task_id=args.id,
                title=args.title,
                description=args.description,
                priority=priority,
                completed=completed,
            )
            print(f"Updated task id={task.id}.")
            _print_task(task)
            return 0

        if args.command == "delete":
            delete_task(args.id)
            print(f"Deleted task id={args.id}.")
            return 0

    except ValidationError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 1
    except TaskNotFoundError as exc:
        print(f"Task not found: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # unexpected — clean UX, no traceback
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    # Unreachable (argparse requires a subcommand).
    return 2


if __name__ == "__main__":
    sys.exit(main())
