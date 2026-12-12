"""Minimal setup script for the inventory management package."""

from setuptools import setup, find_packages

setup(
    name="inventory-cli",
    version="1.0.0",
    description="A small command-line inventory management application with JSON persistence.",
    packages=find_packages(exclude=["tests", "tests.*"]),
    python_requires=">=3.12",
    entry_points={
        "console_scripts": [
            "inventory=inventory.cli:main",
        ],
    },
)
