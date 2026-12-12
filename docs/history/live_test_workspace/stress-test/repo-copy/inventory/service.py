"""Business logic layer for the inventory application.

Coordinates storage access and enforces domain rules for items and
categories.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from typing import Iterable

from inventory.exceptions import (
    CategoryNotFoundError,
    DuplicateCategoryError,
    DuplicateItemError,
    InvalidStockAdjustmentError,
    ItemNotFoundError,
)
from inventory.models import Adjustment, Category, Item
from inventory.storage import Storage


class InventoryService:
    """Core service for managing inventory items and categories.

    Attributes:
        storage: The persistence backend used to read/write data.
        low_stock_threshold: Quantity at or below which an item is
            considered low stock.
    """

    def __init__(
        self,
        storage: Storage,
        low_stock_threshold: int = 5,
    ) -> None:
        """Initialize the service with a storage backend.

        Args:
            storage: Persistence backend for items and categories.
            low_stock_threshold: Threshold for low-stock alerts.
        """
        self.storage = storage
        self.low_stock_threshold = low_stock_threshold
        self._categories: dict[str, Category] = {}
        self._items: dict[str, Item] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Load data from storage on first access."""
        if not self._loaded:
            self._categories, self._items = self.storage.load()
            self._loaded = True

    def _persist(self) -> None:
        """Write current in-memory state to storage."""
        self.storage.save(self._categories, self._items)

    # ------------------------------------------------------------------
    # Category operations
    # ------------------------------------------------------------------

    def add_category(self, name: str, description: str = "") -> Category:
        """Add a new category.

        Args:
            name: Category name.
            description: Optional description.

        Returns:
            The created Category.

        Raises:
            DuplicateCategoryError: If a category with the name exists.
        """
        self._ensure_loaded()
        if name in self._categories:
            raise DuplicateCategoryError(f"Category already exists: {name}")
        category = Category(name=name, description=description)
        self._categories[name] = category
        self._persist()
        return category

    def list_categories(self) -> list[Category]:
        """Return all categories sorted by name."""
        self._ensure_loaded()
        return sorted(self._categories.values(), key=lambda c: c.name)

    def get_category(self, name: str) -> Category:
        """Return the category with the given name.

        Raises:
            CategoryNotFoundError: If the category does not exist.
        """
        self._ensure_loaded()
        if name not in self._categories:
            raise CategoryNotFoundError(f"Category not found: {name}")
        return self._categories[name]

    def delete_category(self, name: str) -> None:
        """Delete the category with the given name.

        Raises:
            CategoryNotFoundError: If the category does not exist.
        """
        self._ensure_loaded()
        if name not in self._categories:
            raise CategoryNotFoundError(f"Category not found: {name}")
        # Prevent deleting a category that still has items.
        for item in self._items.values():
            if item.category == name:
                raise CategoryNotFoundError(
                    f"Cannot delete category '{name}': items still reference it"
                )
        del self._categories[name]
        self._persist()

    # ------------------------------------------------------------------
    # Item operations
    # ------------------------------------------------------------------

    def add_item(
        self,
        sku: str,
        name: str,
        quantity: int,
        price: float,
        category: str,
    ) -> Item:
        """Add a new inventory item.

        Args:
            sku: Stock-keeping unit (unique id).
            name: Item name.
            quantity: On-hand quantity (must be >= 0).
            price: Unit price (must be >= 0).
            category: Category the item belongs to.

        Returns:
            The created Item.

        Raises:
            DuplicateItemError: If an item with the SKU exists.
            CategoryNotFoundError: If the category does not exist.
            ValueError: If quantity or price is negative.
        """
        self._ensure_loaded()
        if sku in self._items:
            raise DuplicateItemError(f"Item already exists: {sku}")
        if category not in self._categories:
            raise CategoryNotFoundError(f"Category not found: {category}")
        item = Item(
            sku=sku,
            name=name,
            quantity=quantity,
            price=price,
            category=category,
        )
        self._items[sku] = item
        self._persist()
        return item

    def list_items(self) -> list[Item]:
        """Return all items sorted by SKU."""
        self._ensure_loaded()
        return sorted(self._items.values(), key=lambda i: i.sku)

    def get_item(self, sku: str) -> Item:
        """Return the item with the given SKU.

        Raises:
            ItemNotFoundError: If the item does not exist.
        """
        self._ensure_loaded()
        if sku not in self._items:
            raise ItemNotFoundError(f"Item not found: {sku}")
        return self._items[sku]

    def update_item(
        self,
        sku: str,
        name: str | None = None,
        quantity: int | None = None,
        price: float | None = None,
        category: str | None = None,
    ) -> Item:
        """Update fields of an existing item.

        Only provided fields are updated.

        Args:
            sku: SKU of the item to update.
            name: New item name (optional).
            quantity: New quantity (optional).
            price: New unit price (optional).
            category: New category name (optional).

        Returns:
            The updated Item.

        Raises:
            ItemNotFoundError: If the item does not exist.
            CategoryNotFoundError: If the new category does not exist.
            ValueError: If quantity or price is negative.
        """
        self._ensure_loaded()
        if sku not in self._items:
            raise ItemNotFoundError(f"Item not found: {sku}")
        item = self._items[sku]

        if name is not None:
            item.name = name
        if quantity is not None:
            if quantity < 0:
                raise ValueError(f"quantity must be >= 0, got {quantity}")
            item.quantity = quantity
        if price is not None:
            if price < 0:
                raise ValueError(f"price must be >= 0, got {price}")
            item.price = price
        if category is not None:
            if category not in self._categories:
                raise CategoryNotFoundError(f"Category not found: {category}")
            item.category = category

        self._items[sku] = item
        self._persist()
        return item

    def delete_item(self, sku: str) -> None:
        """Delete the item with the given SKU.

        Raises:
            ItemNotFoundError: If the item does not exist.
        """
        self._ensure_loaded()
        if sku not in self._items:
            raise ItemNotFoundError(f"Item not found: {sku}")
        del self._items[sku]
        self._persist()

    def low_stock_items(self) -> list[Item]:
        """Return items at or below the low-stock threshold, sorted by SKU."""
        self._ensure_loaded()
        low = [
            item
            for item in self._items.values()
            if item.quantity <= self.low_stock_threshold
        ]
        return sorted(low, key=lambda i: i.sku)

    def adjust_stock(self, sku: str, delta: int, reason: str) -> Item:
        """Adjust an item's quantity by a signed delta and record an audit entry.

        A positive delta restocks (increases quantity); a negative delta
        records a sale/usage (decreases quantity). The resulting quantity
        must not be negative.

        Args:
            sku: Stock-keeping unit of the item to adjust.
            delta: Signed quantity change (non-zero).
            reason: Human-readable reason for the adjustment (non-empty).

        Returns:
            The updated Item reflecting the new quantity.

        Raises:
            ItemNotFoundError: If the SKU does not reference an existing item.
            InvalidStockAdjustmentError: If delta is zero, the reason is
                empty, or the adjustment would make quantity negative.
        """
        self._ensure_loaded()
        if sku not in self._items:
            raise ItemNotFoundError(f"Item not found: {sku}")
        if delta == 0:
            raise InvalidStockAdjustmentError("Delta must be non-zero")
        if not reason or not reason.strip():
            raise InvalidStockAdjustmentError("Reason must be non-empty")

        item = self._items[sku]
        new_qty = item.quantity + delta
        if new_qty < 0:
            raise InvalidStockAdjustmentError(
                f"Adjustment would make quantity negative: "
                f"{item.quantity} + {delta} = {new_qty}"
            )

        item.quantity = new_qty
        self._persist()

        adjustment = Adjustment(
            timestamp=datetime.now(timezone.utc).isoformat(),
            sku=sku,
            delta=delta,
            previous_quantity=item.quantity - delta,
            new_quantity=new_qty,
            reason=reason,
        )
        records = self.storage.load_audit()
        records.append(adjustment.to_dict())
        self.storage.save_audit(records)
        return item

    def get_audit_trail(self, sku: str | None = None) -> list[Adjustment]:
        """Return the audit trail, optionally filtered by SKU.

        Records are returned in chronological order (oldest first).

        Args:
            sku: Optional SKU to filter audit records for a single item.
                When omitted, returns all audit records across all items.

        Returns:
            A list of Adjustment objects sorted by timestamp.

        Raises:
            ItemNotFoundError: If sku is provided and no item exists with
                that SKU.
        """
        self._ensure_loaded()
        records = self.storage.load_audit()
        adjustments = [Adjustment.from_dict(record) for record in records]

        if sku is not None:
            if sku not in self._items:
                raise ItemNotFoundError(f"Item not found: {sku}")
            adjustments = [a for a in adjustments if a.sku == sku]

        return sorted(adjustments, key=lambda a: a.timestamp)

    def export_audit_trail(self, csv_path: str, sku: str | None = None) -> int:
        """Export the audit trail to a CSV file.

        Args:
            csv_path: Path to the CSV file to write.
            sku: Optional SKU to filter audit records.

        Returns:
            Number of records exported.

        Raises:
            ItemNotFoundError: If sku is provided and no item exists with
                that SKU.
            OSError: If the file cannot be written.
        """
        self._ensure_loaded()
        records = self.storage.load_audit()
        adjustments = [Adjustment.from_dict(record) for record in records]
        if sku is not None:
            adjustments = [a for a in adjustments if a.sku == sku]
        adjustments = sorted(adjustments, key=lambda a: a.timestamp)
        # Write CSV
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                [
                    "timestamp",
                    "sku",
                    "delta",
                    "previous_quantity",
                    "new_quantity",
                    "reason",
                ]
            )
            for adj in adjustments:
                writer.writerow(
                    [
                        adj.timestamp,
                        adj.sku,
                        adj.delta,
                        adj.previous_quantity,  # column index 3 matches header "previous_quantity"
                        adj.new_quantity,        # column index 4 matches header "new_quantity"
                        adj.reason,
                    ]
                )
        return len(adjustments)
