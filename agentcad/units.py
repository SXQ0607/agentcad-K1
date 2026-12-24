"""Unit handling.

Internally everything is millimetres. Declaring units at the document level
lets an agent say "0.5 in" once instead of converting every number by hand,
which is one of the classic places where a model silently gets a dimension
wrong.
"""

from __future__ import annotations

#: millimetres per unit
FACTORS = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "ft": 304.8,
    "um": 0.001,
    "mil": 0.0254,
}

SUPPORTED = ", ".join(sorted(FACTORS))


def factor(unit):
    """Return millimetres per *unit* (raises KeyError for unknown units)."""
    return FACTORS[unit.lower()]


def to_mm(value, unit):
    return float(value) * factor(unit)
