"""Unit tests for the InventoryService business logic layer."""

from __future__ import annotations

import os
import tempfile
import unittest

from inventory.exceptions import (
    CategoryNotFoundError,
    DuplicateCategoryError,
    DuplicateItemError,
    ItemNotFoundError,
)
from inventory.service import InventoryService
from inventory.storage import Storage


class TestInventoryService(unittest.TestCase):
    """Tests for the InventoryService class."""

    def setUp(self) -> None:
        """Create a fresh service backed by a temp JSON file."""
        self.tmpdir = tempfile.mkdtemp()
        path = os.path.join(self.tmpdir, "inventory.json")

        self.storage = Storage(path)
        self.service = InventoryService(self.storage, low_stock_threshold=5)

    def test_add_and_get_category(self) -> None:
        cat = self.service.add_category("Electronics", "Gadgets")
        self.assertEqual(cat.name, "Electronics")
        self.assertEqual(cat.description, "Gadgets")

        fetched = self.service.get_category("Electronics")
        self.assertEqual(fetched.name, "Electronics")

    def test_duplicate_category_raises(self) -> None:
        self.service.add_category("Books")
        with self.assertRaises(DuplicateCategoryError):
            self.service.add_category("Books")

    def test_get_missing_category_raises(self) -> None:
        with self.assertRaises(CategoryNotFoundError):
            self.service.get_category("Nope")

    def test_list_categories_sorted(self) -> None:
        self.service.add_category("Zebra")
        self.service.add_category("Alpha")
        self.service.add_category("Mango")
        names = [c.name for c in self.service.list_categories()]
        self.assertEqual(names, ["Alpha", "Mango", "Zebra"])

    def test_add_item(self) -> None:
        self.service.add_category("Hardware")
        item = self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")
        self.assertEqual(item.sku, "SKU-1")
        self.assertEqual(item.name, "Widget")
        self.assertEqual(item.quantity, 10)
        self.assertEqual(item.price, 9.99)
        self.assertEqual(item.category, "Hardware")

    def test_add_item_unknown_category_raises(self) -> None:
        with self.assertRaises(CategoryNotFoundError):
            self.service.add_item("SKU-1", "Widget", 1, 1.0, "Missing")

    def test_duplicate_item_raises(self) -> None:
        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 1, 1.0, "Hardware")
        with self.assertRaises(DuplicateItemError):
            self.service.add_item("SKU-1", "Widget 2", 1, 1.0, "Hardware")

    def test_get_item_not_found_raises(self) -> None:
        with self.assertRaises(ItemNotFoundError):
            self.service.get_item("SKU-999")

    def test_update_item(self) -> None:
        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")
        item = self.service.update_item("SKU-1", quantity=20, price=12.5)
        self.assertEqual(item.quantity, 20)
        self.assertEqual(item.price, 12.5)
        self.assertEqual(item.name, "Widget")  # unchanged

    def test_delete_item(self) -> None:
        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 1, 1.0, "Hardware")
        self.service.delete_item("SKU-1")
        with self.assertRaises(ItemNotFoundError):
            self.service.get_item("SKU-1")

    def test_low_stock(self) -> None:
        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")
        self.service.add_item("SKU-2", "Gadget", 3, 5.0, "Hardware")
        self.service.add_item("SKU-3", "Thing", 5, 1.0, "Hardware")
        low = self.service.low_stock_items()
        skus = [i.sku for i in low]
        self.assertIn("SKU-2", skus)
        self.assertIn("SKU-3", skus)  # threshold inclusive
        self.assertNotIn("SKU-1", skus)

    def test_persistence_across_services(self) -> None:
        """Data written by one service should be visible to a new one."""
        self.service.add_category("Books")
        self.service.add_item("SKU-1", "Novel", 7, 14.99, "Books")

        # New service instance loads from the same file
        import os

        path = os.path.join(self.tmpdir, "inventory.json")
        storage2 = Storage(path)
        service2 = InventoryService(storage2)
        item = service2.get_item("SKU-1")
        self.assertEqual(item.name, "Novel")
