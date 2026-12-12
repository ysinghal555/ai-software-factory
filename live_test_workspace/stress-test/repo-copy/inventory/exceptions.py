"""Custom exceptions for the inventory application.

All exceptions in this module inherit from ``InventoryError`` so callers
can catch a single base type if desired.
"""

from __future__ import annotations


class InventoryError(Exception):
    """Base exception for all inventory-related errors."""


class ItemNotFoundError(InventoryError):
    """Raised when an item with a given SKU does not exist."""


class DuplicateItemError(InventoryError):
    """Raised when attempting to add an item with an SKU that already exists."""


class CategoryNotFoundError(InventoryError):
    """Raised when a category does not exist."""


class DuplicateCategoryError(InventoryError):
    """Raised when attempting to add a category that already exists."""


class InvalidQuantityError(InventoryError):
    """Raised when a quantity value is invalid (e.g. negative)."""


class InvalidPriceError(InventoryError):
    """Raised when a price value is invalid (e.g. negative)."""


class InvalidStockAdjustmentError(InventoryError):
    """Raised when a stock adjustment is invalid (zero delta, empty reason,
    or resulting quantity would be negative)."""
