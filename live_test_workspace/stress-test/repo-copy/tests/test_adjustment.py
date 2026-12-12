"""Unit tests for stock adjustment and audit trail (FR-1 through FR-10)."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest

from inventory.exceptions import (
    InvalidStockAdjustmentError,
    ItemNotFoundError,
)
from inventory.models import Adjustment
from inventory.service import InventoryService
from inventory.storage import Storage


class TestAdjustStock(unittest.TestCase):
    """Tests for the adjust_stock business logic (FR-1, FR-2, FR-6, FR-7)."""

    def setUp(self) -> None:
        """Create a fresh service backed by a temp JSON file."""
        self.tmpdir = tempfile.mkdtemp()
        path = os.path.join(self.tmpdir, "inventory.json")

        self.storage = Storage(path)
        self.service = InventoryService(self.storage)

        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")

    def test_adjust_positive_delta(self) -> None:
        """FR-1.1: Positive delta restocks (increases quantity)."""
        item = self.service.adjust_stock("SKU-1", 5, "Restock")
        self.assertEqual(item.quantity, 15)
        self.assertEqual(item.sku, "SKU-1")

    def test_adjust_negative_delta(self) -> None:
        """FR-1.2: Negative delta records a sale (decreases quantity)."""
        item = self.service.adjust_stock("SKU-1", -4, "Sale")
        self.assertEqual(item.quantity, 6)

    def test_adjust_returns_updated_item(self) -> None:
        """FR-1.3: The service method returns the updated Item."""
        item = self.service.adjust_stock("SKU-1", 3, "Restock")
        self.assertIsInstance(item, object)
        self.assertEqual(item.quantity, 13)

    def test_reject_zero_delta(self) -> None:
        """FR-7.1: Zero delta is rejected."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", 0, "No-op")

    def test_zero_delta_no_quantity_change(self) -> None:
        """FR-7.2: Zero delta leaves quantity unchanged."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", 0, "No-op")
        item = self.service.get_item("SKU-1")
        self.assertEqual(item.quantity, 10)

    def test_reject_negative_result(self) -> None:
        """FR-2.1: Adjustment that would make quantity negative is rejected."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", -15, "Oversell")
        item = self.service.get_item("SKU-1")
        self.assertEqual(item.quantity, 10)  # unchanged

    def test_reject_negative_result_raises_invalid_stock_adjustment(self) -> None:
        """FR-2.2: Negative-result rejection raises InvalidStockAdjustmentError."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", -15, "Oversell")

    def test_reject_missing_sku(self) -> None:
        """FR-6.1: Non-existent SKU raises ItemNotFoundError."""
        with self.assertRaises(ItemNotFoundError):
            self.service.adjust_stock("NOPE", 5, "Restock")

    def test_missing_sku_no_quantity_change(self) -> None:
        """FR-6.2: Non-existent SKU leaves no quantity change."""
        with self.assertRaises(ItemNotFoundError):
            self.service.adjust_stock("NOPE", 5, "Restock")
        item = self.service.get_item("SKU-1")
        self.assertEqual(item.quantity, 10)

    def test_reject_empty_reason(self) -> None:
        """Empty reason is rejected."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", 5, "")

    def test_reject_whitespace_reason(self) -> None:
        """All-whitespace reason is treated as empty."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", 5, "   ")

    def test_reject_empty_reason_no_quantity_change(self) -> None:
        """Empty reason leaves quantity unchanged."""
        with self.assertRaises(InvalidStockAdjustmentError):
            self.service.adjust_stock("SKU-1", 5, "")
        item = self.service.get_item("SKU-1")
        self.assertEqual(item.quantity, 10)


class TestAuditTrail(unittest.TestCase):
    """Tests for the audit trail (FR-3, FR-4, FR-5, FR-8)."""

    def setUp(self) -> None:
        """Create a fresh service backed by a temp JSON file."""
        self.tmpdir = tempfile.mkdtemp()
        path = os.path.join(self.tmpdir, "inventory.json")

        self.storage = Storage(path)
        self.service = InventoryService(self.storage)

        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")
        self.service.add_item("SKU-2", "Gadget", 3, 5.0, "Hardware")

    def test_record_created_on_adjust(self) -> None:
        """FR-3: Every successful adjustment produces an audit record."""
        self.service.adjust_stock("SKU-1", 5, "Restock")
        trail = self.service.get_audit_trail()
        self.assertEqual(len(trail), 1)
        record = trail[0]
        self.assertEqual(record.sku, "SKU-1")
        self.assertEqual(record.delta, 5)
        self.assertEqual(record.previous_quantity, 10)
        self.assertEqual(record.new_quantity, 15)
        self.assertEqual(record.reason, "Restock")
        self.assertIsInstance(record.timestamp, str)

    def test_retrieve_by_sku(self) -> None:
        """FR-4.1: get_audit_trail(sku) returns records for that SKU only."""
        self.service.adjust_stock("SKU-1", 5, "Restock SKU-1")
        self.service.adjust_stock("SKU-2", -1, "Sale SKU-2")
        self.service.adjust_stock("SKU-1", 2, "Restock SKU-1 again")

        sku1_trail = self.service.get_audit_trail("SKU-1")
        self.assertEqual(len(sku1_trail), 2)
        for record in sku1_trail:
            self.assertEqual(record.sku, "SKU-1")

    def test_retrieve_all(self) -> None:
        """FR-5.1: get_audit_trail() returns all records across all items."""
        self.service.adjust_stock("SKU-1", 5, "Restock SKU-1")
        self.service.adjust_stock("SKU-2", -1, "Sale SKU-2")
        trail = self.service.get_audit_trail()
        self.assertEqual(len(trail), 2)

    def test_chronological_order(self) -> None:
        """FR-4.2 / FR-5.2: Records returned in chronological order."""
        self.service.adjust_stock("SKU-1", 1, "First")
        self.service.adjust_stock("SKU-1", 1, "Second")
        self.service.adjust_stock("SKU-1", 1, "Third")
        trail = self.service.get_audit_trail("SKU-1")
        self.assertEqual(len(trail), 3)
        self.assertEqual(trail[0].reason, "First")
        self.assertEqual(trail[1].reason, "Second")
        self.assertEqual(trail[2].reason, "Third")

    def test_empty_trail(self) -> None:
        """FR-5.3: No adjustments returns an empty list."""
        trail = self.service.get_audit_trail()
        self.assertEqual(trail, [])

    def test_empty_trail_for_sku(self) -> None:
        """Audit trail for an item with no adjustments returns an empty list."""
        trail = self.service.get_audit_trail("SKU-2")
        self.assertEqual(trail, [])

    def test_persistence_across_service_instances(self) -> None:
        """FR-8.1: Audit records survive a new service instance."""
        self.service.adjust_stock("SKU-1", 5, "Restock")

        storage2 = Storage(os.path.join(self.tmpdir, "inventory.json"))
        service2 = InventoryService(storage2)
        trail = service2.get_audit_trail("SKU-1")
        self.assertEqual(len(trail), 1)
        self.assertEqual(trail[0].reason, "Restock")

    def test_audit_file_persisted_to_disk(self) -> None:
        """FR-8.2: Audit records are persisted to audit.json alongside inventory."""
        self.service.adjust_stock("SKU-1", 5, "Restock")
        audit_path = os.path.join(self.tmpdir, "audit.json")
        self.assertTrue(os.path.exists(audit_path))

    def test_get_audit_trail_nonexistent_sku_raises(self) -> None:
        """FR-4.3: Audit trail for non-existent SKU raises ItemNotFoundError."""
        with self.assertRaises(ItemNotFoundError):
            self.service.get_audit_trail("NOPE")


class TestCsvExport(unittest.TestCase):
    """Tests for CSV export of audit trail (FR-11, FR-12)."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp()
        inv_path = os.path.join(self.tmpdir, "inventory.json")
        self.csv_path = os.path.join(self.tmpdir, "audit.csv")
        self.storage = Storage(inv_path)
        self.service = InventoryService(self.storage, low_stock_threshold=5)
        self.service.add_category("Hardware")
        self.service.add_item("SKU-1", "Widget", 10, 9.99, "Hardware")
        self.service.add_item("SKU-2", "Gadget", 3, 5.0, "Hardware")

    def test_export_creates_csv_file(self):  # FR-11.1
        self.service.adjust_stock("SKU-1", 5, "Restock")
        count = self.service.export_audit_trail(self.csv_path)
        self.assertEqual(count, 1)
        self.assertTrue(os.path.exists(self.csv_path))

    def test_export_csv_has_correct_headers(self):  # FR-11.2
        self.service.adjust_stock("SKU-1", 5, "Restock")
        self.service.export_audit_trail(self.csv_path)
        with open(self.csv_path, "r", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader)
        self.assertEqual(header, ["timestamp", "sku", "delta", "previous_quantity", "new_quantity", "reason"])

    def test_export_csv_contains_records(self):  # FR-11.3
        self.service.adjust_stock("SKU-1", 5, "Restock")
        self.service.adjust_stock("SKU-1", -2, "Sale")
        self.service.export_audit_trail(self.csv_path)
        with open(self.csv_path, "r", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows), 3)  # header + 2 records
        self.assertEqual(rows[1][1], "SKU-1")
        self.assertEqual(rows[1][3], "10")  # previous_quantity
        self.assertEqual(rows[1][4], "15")  # new_quantity

    def test_export_empty_trail_header_only(self):  # edge
        self.service.export_audit_trail(self.csv_path)
        with open(self.csv_path, "r", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows), 1)  # header only
        self.assertEqual(rows[0], ["timestamp", "sku", "delta", "previous_quantity", "new_quantity", "reason"])

    def test_export_filter_by_sku(self):  # FR-12.1
        self.service.adjust_stock("SKU-1", 5, "Restock SKU-1")
        self.service.adjust_stock("SKU-2", 2, "Restock SKU-2")
        self.service.export_audit_trail(self.csv_path, sku="SKU-1")
        with open(self.csv_path, "r", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows), 2)  # header + 1 record
        self.assertEqual(rows[1][1], "SKU-1")

    def test_export_filter_nonexistent_sku_header_only(self):  # FR-12.4
        self.service.export_audit_trail(self.csv_path, sku="SKU-999")
        with open(self.csv_path, "r", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows), 1)  # header only, no error

    def test_export_invalid_path_raises(self):  # FR-11.5
        with self.assertRaises(OSError):
            self.service.export_audit_trail("/nonexistent/dir/audit.csv")


if __name__ == "__main__":
    unittest.main()
