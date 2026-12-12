# Inventory Management CLI

A small, complete command-line inventory management application written in
Python 3.12 using only the standard library. Data is persisted to a JSON file.

## Domain entities

- **Item**: a stockable product with SKU, name, quantity, price, and category.
- **Category**: a grouping for items with a name and optional description.

## Features

- Add / list / get / update / delete items
- Add / list / delete categories
- Low-stock alert (configurable threshold)
- JSON file persistence
- Unit tests with `unittest` (stdlib only)

## Repository structure

```
existing-repo/
├── README.md
├── requirements.txt
├── setup.py
├── inventory/
│   ├── __init__.py
│   ├── exceptions.py
│   ├── models.py
│   ├── storage.py
│   ├── service.py
│   └── cli.py
└── tests/
    ├── __init__.py
    ├── test_models.py
    ├── test_storage.py
    ├── test_service.py
    └── test_cli.py
```

## Installation

No `pip install` is required. The package uses only the Python standard
library:

```bash
python -m inventory.cli <command> [args]
```

Or install it in editable mode:

```bash
pip install -e .
```

## Example usage

```bash
# Add a category
python -m inventory.cli add-category Electronics --description "Gadgets"

# Add an item
python -m inventory.cli add-item SKU-001 Widget 10 9.99 Electronics

# List items
python -m inventory.cli list-items

# Get an item
python -m inventory.cli get-item SKU-001

# Low-stock alert
python -m inventory.cli low-stock
```

## Running tests

```bash
python -m unittest discover tests -v
```

## Coding conventions

- Docstrings on all public modules, classes, and functions.
- Type hints on all function signatures (PEP 484).
- `from __future__ import annotations` for deferred evaluation.
- Dataclasses for domain models with `to_dict`/`from_dict` round-trips.
- Custom exceptions in `inventory/exceptions.py` inheriting from
  `InventoryError`.
