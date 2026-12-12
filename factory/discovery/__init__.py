"""Discovery package init — exposes discover_standards for the engine."""

from .standards import discover_standards, standards_to_markdown  # noqa: F401

__all__ = ["discover_standards", "standards_to_markdown"]
