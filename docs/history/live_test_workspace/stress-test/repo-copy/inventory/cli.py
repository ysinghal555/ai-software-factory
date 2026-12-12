"""Command-line interface for the inventory management application.

Usage::

    python -m inventory.cli <command> [args]

Supported commands: add-category, list-categories, add-item, list-items,
get-item, update-item, delete-item, low-stock, adjust-stock, audit-trail,
audit-export.
"""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from inventory.exceptions import InventoryError
from inventory.service import InventoryService
from inventory.storage import Storage


def build_parser() -> argparse.ArgumentParser:
    """Build and return the argument parser for the CLI."""
    parser = argparse.ArgumentParser(
        prog="inventory",
        description="Inventory management CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # add-category
    p = subparsers.add_parser("add-category", help="Add a new category")
    p.add_argument("name", help="Category name")
    p.add_argument("--description", default="", help="Category description")

    # list-categories
    subparsers.add_parser("list-categories", help="List all categories")

    # add-item
    p = subparsers.add_parser("add-item", help="Add a new inventory item")
    p.add_argument("sku", help="Stock-keeping unit (unique id)")
    p.add_argument("name", help="Item name")
    p.add_argument("quantity", type=int, help="On-hand quantity")
    p.add_argument("price", type=float, help="Unit price")
    p.add_argument("category", help="Category name")

    # list-items
    subparsers.add_parser("list-items", help="List all items")

    # get-item
    p = subparsers.add_parser("get-item", help="Get an item by SKU")
    p.add_argument("sku", help="Item SKU")

    # update-item
    p = subparsers.add_parser("update-item", help="Update an item by SKU")
    p.add_argument("sku", help="Item SKU")
    p.add_argument("--name", default=None, help="New item name")
    p.add_argument("--quantity", type=int, default=None, help="New quantity")
    p.add_argument("--price", type=float, default=None, help="Unit price")
    p.add_argument("--category", default=None, help="New category name")

    # delete-item
    p = subparsers.add_parser("delete-item", help="Delete an item by SKU")
    p.add_argument("sku", help="Item SKU")

    # low-stock
    subparsers.add_parser("low-stock", help="List low-stock items")

    # adjust-stock
    p = subparsers.add_parser("adjust-stock", help="Adjust an item's quantity by a delta")
    p.add_argument("sku", help="Item SKU")
    p.add_argument("delta", type=int, help="Signed quantity change (positive = restock, negative = sale)")
    p.add_argument("reason", help="Reason for the adjustment")

    # audit-trail
    p = subparsers.add_parser("audit-trail", help="Show the audit trail, optionally filtered by SKU")
    p.add_argument("sku", nargs="?", default=None, help="Item SKU (optional; when omitted, shows all records)")

    # audit-export
    p = subparsers.add_parser("audit-export", help="Export the audit trail to a CSV file")
    p.add_argument("csv_path", help="Path to the CSV file to write")
    p.add_argument("sku", nargs="?", default=None, help="Item SKU (optional; when omitted, exports all records)")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI with the given arguments.

    Args:
        argv: Command-line arguments (defaults to sys.argv[1:]).

    Returns:
        Process exit code (0 for success, 1 for error).
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    storage = Storage("data/inventory.json")
    service = InventoryService(storage)

    try:
        if args.command == "add-category":
            cat = service.add_category(args.name, args.description)
            print(f"Added category: {cat.name} ({cat.description})")

        elif args.command == "list-categories":
            cats = service.list_categories()
            if not cats:
                print("No categories.")
            else:
                for cat in cats:
                    print(f"  {cat.name}: {cat.description}")

        elif args.command == "add-item":
            item = service.add_item(
                sku=args.sku,
                name=args.name,
                quantity=args.quantity,
                price=args.price,
                category=args.category,
            )
            print(
                f"Added item: {item.sku} | {item.name} | qty={item.quantity} "
                f"| price={item.price} | cat={item.category}"
            )

        elif args.command == "list-items":
            items = service.list_items()
            if not items:
                print("No items.")
            else:
                for item in items:
                    print(
                        f"  {item.sku} | {item.name} | qty={item.quantity} "
                        f"| price={item.price} | cat={item.category}"
                    )

        elif args.command == "get-item":
            item = service.get_item(args.sku)
            print(
                f"SKU: {item.sku}\n"
                f"  Name: {item.name}\n"
                f"  Quantity: {item.quantity}\n"
                f"  Price: {item.price}\n"
                f"  Category: {item.category}"
            )

        elif args.command == "update-item":
            item = service.update_item(
                sku=args.sku,
                name=args.name,
                quantity=args.quantity,
                price=args.price,
                category=args.category,
            )
            print(f"Updated item: {item.sku}")

        elif args.command == "delete-item":
            service.delete_item(args.sku)
            print(f"Deleted item: {args.sku}")

        elif args.command == "low-stock":
            items = service.low_stock_items()
            if not items:
                print("No low-stock items.")
            else:
                print("Low-stock items:")
                for item in items:
                    print(
                        f"  {item.sku} | {item.name} | qty={item.quantity} "
                        f"| threshold={service.low_stock_threshold}"
                    )

        elif args.command == "adjust-stock":
            item = service.adjust_stock(args.sku, args.delta, args.reason)
            print(
                f"Adjusted stock: {item.sku} | delta={args.delta} | "
                f"qty={item.quantity} | reason={args.reason}"
            )

        elif args.command == "audit-trail":
            trail = service.get_audit_trail(args.sku)
            if not trail:
                label = args.sku or "all items"
                print(f"No audit records for {label}.")
            else:
                label = args.sku or "all items"
                print(f"Audit trail for {label}:")
                for record in trail:
                    print(
                        f"  {record.timestamp} | {record.sku} | "
                        f"delta={record.delta} | "
                        f"{record.previous_quantity} -> {record.new_quantity} | "
                        f"{record.reason}"
                    )

        elif args.command == "audit-export":
            count = service.export_audit_trail(args.csv_path, args.sku)
            print(f"Exported {count} audit record(s) to {args.csv_path}")

    except InventoryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
