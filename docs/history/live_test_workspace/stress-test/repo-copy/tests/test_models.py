"""Unit tests for the domain models (Item, Category)."""

from __future__ import annotations

import unittest

from inventory.models import Category, Item


class TestCategory(unittest.TestCase):
    """Tests for the Category entity."""

    def test_create_category_with_description(self) -> None:
        cat = Category(name="Electronics", description="Gadgets and devices")
        self.assertEqual(cat.name, "Electronics")
        self.assertEqual(cat.description, "Gadgets and devices")

    def test_create_category_default_description(self) -> None:
        cat = Category(name="Groceries")
        self.assertEqual(cat.name, "Groceries")
        self.assertEqual(cat.description, "")

    def test_to_dict_and_from_dict_roundtrip(self) -> None:
        cat = Category(name="Books", description="Reading material")
        data = cat.to_dict()
        restored = Category.from_dict(data)
        self.assertEqual(restored.name, cat.name)
        self.assertEqual(restored.description, cat.description)


class TestItem(unittest.TestCase):
    """Tests for the Item entity."""

    def test_create_item(self) -> None:
        item = Item(
            sku="SKU-001",
            name="Widget",
            quantity=10,
            price=9.99,
            category="Hardware",
        )
        self.assertEqual(item.sku, "SKU-001")
        self.assertEqual(item.name, "Widget")
        self.assertEqual(item.quantity, 10)
        self.assertEqual(item.price, 9.99)
        self.assertEqual(item.category, "Hardware")

    def test_negative_quantity_raises(self) -> None:
        with self.assertRaises(ValueError):
            Item(
                sku="SKU-002",
                name="Bad",
                quantity=-1,
                price=1.0,
                category="X",
            )

    def test_negative_price_raises(self) -> None:
        with self.assertRaises(ValueError):
            Item(
                sku="SKU-003",
                name="Bad",
                quantity=1,
                price=-5.0,
                category="X",
            )

    def test_to_dict_and_from_dict_roundtrip(self) -> None:
        item = Item(
            sku="SKU-004",
            name="Gadget",
            quantity=3,
            price=19.5,
            category="Electronics",
        )
        data = item.to_dict()
        restored = Item.from_dict(data)
        self.assertEqual(restored.sku, item.sku)
        self.assertEqual(restored.name, item.name)
        self.assertEqual(restored.quantity, item.quantity)
        self.assertEqual(restored.price, item.price)
        self.assertEqual(restored.category, item.category)
