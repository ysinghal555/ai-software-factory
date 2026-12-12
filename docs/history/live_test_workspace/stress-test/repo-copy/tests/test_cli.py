"""Unit tests for the CLI entry point."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from unittest.mock import patch

from inventory.cli import build_parser, main
from inventory.service import InventoryService
from inventory.storage import Storage


class TestCLI(unittest.TestCase):
    """Tests for the inventory CLI."""

    def setUp(self) -> None:
        """Point storage at a temp file so tests are isolated."""
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "inventory.json")

    def _run(self, *args: str) -> tuple[int, str, str]:
        """Run main with args, capturing stdout/stderr."""
        import os  # noqa: E402

        storage = Storage(self.path)
        service = InventoryService(storage)
        # Patch the module-level names used by main
        with patch("inventory.cli.Storage", return_value=storage), patch(
            "inventory.cli.InventoryService", return_value=service
        ):
            out = io.StringIO()
            err = io.StringIO()
            with patch("sys.stdout", out), patch("sys.stderr", err):
                code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_add_category(self) -> None:
        code, out, _ = self._run("add-category", "Electronics", "--description", "Gadgets")
        self.assertEqual(code, 0)
        self.assertIn("Electronics", out)

    def test_list_categories_empty(self) -> None:
        code, out, _ = self._run("list-categories")
        self.assertEqual(code, 0)
        self.assertIn("No categories", out)

    def test_add_and_list_items(self) -> None:
        self._run("add-category", "Hardware")
        code, out, _ = self._run(
            "add-item", "SKU-1", "Widget", "10", "9.99", "Hardware"
        )
        self.assertEqual(code, 0)
        self.assertIn("SKU-1", out)

        code, out, _ = self._run("list-items")
        self.assertEqual(code, 0)
        self.assertIn("Widget", out)

    def test_get_item(self) -> None:
        self._run("add-category", "Hardware")
        self._run("add-item", "SKU-1", "Widget", "10", "9.99", "Hardware")
        code, out, _ = self._run("get-item", "SKU-1")
        self.assertEqual(code, 0)
        self.assertIn("SKU-1", out)
        self.assertIn("Widget", out)

    def test_update_item(self) -> None:
        self._run("add-category", "Hardware")
        self._run("add-item", "SKU-1", "Widget", "10", "9.99", "Hardware")
        code, out, _ = self._run("update-item", "SKU-1", "--quantity", "20")
        self.assertEqual(code, 0)

        code, out, _ = self._run("get-item", "SKU-1")
        self.assertIn("Quantity: 20", out)

    def test_delete_item(self) -> None:
        self._run("add-category", "Hardware")
        self._run("add-item", "SKU-1", "Widget", "10", "9.99", "Hardware")
        code, out, _ = self._run("delete-item", "SKU-1")
        self.assertEqual(code, 0)

        code, out, err = self._run("get-item", "SKU-1")
        self.assertEqual(code, 1)
        self.assertIn("not found", (out + err).lower())

    def test_low_stock(self) -> None:
        self._run("add-category", "Hardware")
        self._run("add-item", "SKU-1", "Widget", "10", "9.99", "Hardware")
        self._run("add-item", "SKU-2", "Gadget", "2", "5.0", "Hardware")
        code, out, _ = self._run("low-stock")
        self.assertEqual(code, 0)
        self.assertIn("SKU-2", out)
        self.assertNotIn("SKU-1", out)

    def test_build_parser_has_commands(self) -> None:
        parser = build_parser()
        # Commands that require no positional arguments.
        no_arg_cmds = [
            "list-categories",
            "list-items",
            "low-stock",
        ]
        for cmd in no_arg_cmds:
            ns = parser.parse_args([cmd])
            self.assertEqual(ns.command, cmd)
        # Commands that require a positional `name`/`sku` argument.
        arg_cmds = {
            "add-category": ["Electronics"],
            "add-item": ["SKU-1", "Widget", "1", "1.0", "Hardware"],
            "get-item": ["SKU-1"],
            "update-item": ["SKU-1"],
            "delete-item": ["SKU-1"],
        }
        for cmd, args in arg_cmds.items():
            ns = parser.parse_args([cmd, *args])
            self.assertEqual(ns.command, cmd)


if __name__ == "__main__":
    unittest.main()
