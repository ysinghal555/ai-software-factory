"""Unit tests for the JSON storage layer."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from inventory.models import Category, Item
from inventory.storage import Storage


class TestStorage(unittest.TestCase):
    """Tests for the Storage persistence class."""

    def setUp(self) -> None:
        """Create a temporary JSON file for each test."""
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "inventory.json")
        self.storage = Storage(self.path)

    def test_save_and_load_roundtrip(self) -> None:
        categories = {"Electronics": Category("Electronics", "Gadgets")}
        items = {
            "SKU-1": Item("SKU-1", "Widget", 5, 9.99, "Electronics"),
        }
        self.storage.save(categories, items)
        loaded_cats, loaded_items = self.storage.load()

        self.assertEqual(len(loaded_cats), 1)
        self.assertIn("Electronics", loaded_cats)
        self.assertEqual(loaded_cats["Electronics"].description, "Gadgets")

        self.assertEqual(len(loaded_items), 1)
        self.assertIn("SKU-1", loaded_items)
        self.assertEqual(loaded_items["SKU-1"].name, "Widget")

    def test_missing_file_returns_empty(self) -> None:
        cats, items = self.storage.load()
        self.assertEqual(cats, {})
        self.assertEqual(items, {})

    def test_empty_file_returns_empty(self) -> None:
        # Create an empty file
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("")
        cats, items = self.storage.load()
        self.assertEqual(cats, {})
        self.assertEqual(items, {})

    def test_invalid_json_raises(self) -> None:
        from inventory.exceptions import InventoryError

        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{ not valid json")
        with self.assertRaises(InventoryError):
            self.storage.load()

    def test_save_creates_parent_directory(self) -> None:
        nested = os.path.join(self.tmpdir, "sub", "deep", "inventory.json")
        storage = Storage(nested)
        storage.save({}, {})
        self.assertTrue(os.path.exists(nested))
