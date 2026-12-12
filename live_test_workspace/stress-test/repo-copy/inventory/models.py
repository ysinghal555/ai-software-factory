"""Domain models for the inventory application.

Defines the two core domain entities: ``Item`` and ``Category``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Category:
    """A category used to group inventory items.

    Attributes:
        name: The category name (e.g. "Electronics", "Groceries").
        description: An optional human-readable description.
    """

    name: str
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this category to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Category":
        """Deserialize a category from a plain dictionary."""
        return cls(
            name=str(data["name"]),
            description=str(data.get("description", "")),
        )


@dataclass
class Item:
    """A stockable inventory item.

    Attributes:
        sku: Stock-keeping unit, unique identifier for the item.
        name: Human-readable item name.
        quantity: Current on-hand quantity (must be >= 0).
        price: Unit price in the store's currency (must be >= 0).
        category: The category this item belongs to.
    """

    sku: str
    name: str
    quantity: int
    price: float
    category: str

    def __post_init__(self) -> None:
        """Validate field invariants after initialization."""
        if self.quantity < 0:
            raise ValueError(f"quantity must be >= 0, got {self.quantity}")
        if self.price < 0:
            raise ValueError(f"price must be >= 0, got {self.price}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize this item to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Item":
        """Deserialize an item from a plain dictionary."""
        return cls(
            sku=str(data["sku"]),
            name=str(data["name"]),
            quantity=int(data["quantity"]),
            price=float(data["price"]),
            category=str(data["category"]),
        )


@dataclass
class Adjustment:
    """An audit record for a stock adjustment.

    Attributes:
        timestamp: ISO 8601 UTC timestamp of the adjustment.
        sku: Item SKU being adjusted.
        delta: Signed quantity change (positive = restock, negative = sale).
        previous_quantity: Quantity before the adjustment.
        new_quantity: Quantity after the adjustment.
        reason: Human-readable reason for the adjustment.
    """

    timestamp: str
    sku: str
    delta: int
    previous_quantity: int
    new_quantity: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this adjustment to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Adjustment":
        """Deserialize an adjustment from a plain dictionary."""
        return cls(
            timestamp=str(data["timestamp"]),
            sku=str(data["sku"]),
            delta=int(data["delta"]),
            previous_quantity=int(data["previous_quantity"]),
            new_quantity=int(data["new_quantity"]),
            reason=str(data["reason"]),
        )
