"""JSON-based persistence layer for the inventory application.

Reads and writes the inventory database (items and categories) to a single
JSON file on disk.
"""

from __future__ import annotations

import json
import os
from typing import Any

from inventory.models import Category, Item


class Storage:
    """Handles persistence of items and categories to a JSON file.

    The JSON file has the following structure::

        {
            "categories": [{"name": "...", "description": "..."}, ...],
            "items": [
                {"sku": "...", "name": "...", "quantity": 0, "price": 0.0,
                 "category": "..."}, ...
            ]
        }
    """

    def __init__(self, filepath: str) -> None:
        """Initialize storage with the given JSON file path.

        Args:
            filepath: Path to the JSON data file. Parent directories are
                created automatically if they do not exist.
        """
        self.filepath = filepath
        self.audit_filepath = os.path.join(
            os.path.dirname(self.filepath) or ".", "audit.json"
        )

    def _ensure_parent_dir(self) -> None:
        """Create the parent directory of the data file if needed."""
        parent = os.path.dirname(self.filepath)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)

    def load(self) -> tuple[dict[str, Category], dict[str, Item]]:
        """Load items and categories from the JSON file.

        Returns:
            A tuple of (categories_by_name, items_by_sku). Empty dictionaries
            are returned if the file does not exist or is empty.

        Raises:
            InventoryError: If the file contains invalid JSON.
        """
        from inventory.exceptions import InventoryError

        if not os.path.exists(self.filepath):
            return {}, {}

        with open(self.filepath, "r", encoding="utf-8") as fh:
            raw = fh.read().strip()
        if not raw:
            return {}, {}

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InventoryError(f"Invalid JSON in {self.filepath}: {exc}") from exc

        categories: dict[str, Category] = {}
        for entry in data.get("categories", []):
            cat = Category.from_dict(entry)
            categories[cat.name] = cat

        items: dict[str, Item] = {}
        for entry in data.get("items", []):
            item = Item.from_dict(entry)
            items[item.sku] = item

        return categories, items

    def save(
        self,
        categories: dict[str, Category],
        items: dict[str, Item],
    ) -> None:
        """Persist the given categories and items to the JSON file.

        Args:
            categories: Mapping of category name to Category.
            items: Mapping of item SKU to Item.
        """
        self._ensure_parent_dir()
        data: dict[str, list[dict[str, Any]]] = {
            "categories": [cat.to_dict() for cat in categories.values()],
            "items": [item.to_dict() for item in items.values()],
        }
        with open(self.filepath, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)

    def load_audit(self) -> list[dict[str, Any]]:
        """Load audit records from the audit JSON file.

        Returns:
            A list of audit record dictionaries. Returns an empty list if the
            audit file does not exist or is empty.

        Raises:
            InventoryError: If the audit file contains invalid JSON.
        """
        from inventory.exceptions import InventoryError

        if not os.path.exists(self.audit_filepath):
            return []

        with open(self.audit_filepath, "r", encoding="utf-8") as fh:
            raw = fh.read().strip()
        if not raw:
            return []

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InventoryError(
                f"Invalid JSON in {self.audit_filepath}: {exc}"
            ) from exc

        if not isinstance(data, list):
            raise InventoryError(
                f"Invalid audit data in {self.audit_filepath}: expected a list"
            )
        return data

    def save_audit(self, records: list[dict[str, Any]]) -> None:
        """Persist audit records to the audit JSON file.

        Args:
            records: List of audit record dictionaries to persist.
        """
        parent = os.path.dirname(self.audit_filepath)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(self.audit_filepath, "w", encoding="utf-8") as fh:
            json.dump(records, fh, indent=2)
