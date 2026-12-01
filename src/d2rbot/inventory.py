"""Pure, fail-closed inventory rules. No desktop, model or network dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np

from .model import Unsafe


class LootKind(str, Enum):  # noqa: UP042 - shared with upstream Botty on Python 3.10
    FULL_REJUV = "full_rejuvenation"
    FLAWLESS_GEM = "flawless_gem"
    RUNE = "rune"
    GOLD = "gold"
    UNIQUE_EQUIPMENT = "unique_equipment"

    def __str__(self):
        return self.value


@dataclass(frozen=True)
class Footprint:
    column: int
    row: int
    width: int = 1
    height: int = 1


@dataclass(frozen=True)
class InventoryPolicy:
    # Client coordinates; grid is calibrated separately before live use.
    grid: tuple[int, int, int, int] = (845, 367, 328, 132)
    columns: int = 10
    rows: int = 4
    locked_right_columns: int = 2
    extra_locked_cells: tuple[tuple[int, int], ...] = ()

    def __post_init__(self):
        if (
            type(self.columns) is not int
            or type(self.rows) is not int
            or type(self.locked_right_columns) is not int
            or self.columns != 10
            or self.rows != 4
            or not 1 <= self.locked_right_columns < self.columns
            or len(self.grid) != 4
            or any(type(x) is not int for x in self.grid)
            or min(self.grid[:2]) < 0
            or min(self.grid[2:]) < 1
            or self.grid[0] + self.grid[2] > 1280
            or self.grid[1] + self.grid[3] > 720
        ):
            raise ValueError("invalid protected inventory grid")

        extra = self.extra_locked_cells
        if (not isinstance(extra, tuple) or any(
                not isinstance(p, tuple) or len(p) != 2
                or any(type(v) is not int for v in p)
                or not (0 <= p[0] < self.columns - self.locked_right_columns and 0 <= p[1] < self.rows)
                for p in extra) or len(set(extra)) != len(extra)
                or len(extra) >= (self.columns - self.locked_right_columns) * self.rows):
            raise ValueError("invalid extra inventory locks")

    @property
    def locked_cells(self):
        return frozenset(self.extra_locked_cells) | frozenset(
            (c, r) for c in range(self.columns - self.locked_right_columns, self.columns)
            for r in range(self.rows))

    @property
    def capacity(self):
        return self.columns * self.rows - len(self.locked_cells)

    def may_transfer(self, item: Footprint) -> bool:
        values = (item.column, item.row, item.width, item.height)
        return (
            all(type(v) is int for v in values)
            and min(item.column, item.row) >= 0
            and min(item.width, item.height) >= 1
            and item.column + item.width <= self.columns - self.locked_right_columns
            and item.row + item.height <= self.rows
            and not any((c, r) in self.locked_cells
                        for c in range(item.column, item.column + item.width)
                        for r in range(item.row, item.row + item.height))
        )

    def point(self, item: Footprint) -> tuple[int, int]:
        if not self.may_transfer(item):
            raise Unsafe("locked_or_invalid_inventory_footprint")
        x, y, w, h = self.grid
        return (
            int(x + (item.column + 0.5) * w / self.columns),
            int(y + (item.row + 0.5) * h / self.rows),
        )

    def protected_point(self, point: tuple[int, int]) -> bool:
        x, y, w, h = self.grid
        px, py = point
        if not (x <= px < x + w and y <= py < y + h):
            return False
        return (int((px-x)*self.columns/w), int((py-y)*self.rows/h)) in self.locked_cells

    def cells(self, item: Footprint) -> frozenset[tuple[int, int]]:
        if not self.may_transfer(item):
            raise Unsafe("locked_or_invalid_inventory_footprint")
        return frozenset((c, r) for c in range(item.column, item.column + item.width)
                         for r in range(item.row, item.row + item.height))

    def _empty_cells(self, cells):
        if not isinstance(cells, (set, frozenset, list, tuple)):
            return None
        if any(not isinstance(p, (list, tuple)) or len(p) != 2
               or any(type(v) is not int for v in p)
               or not (0 <= p[0] < self.columns - self.locked_right_columns
                       and 0 <= p[1] < self.rows) or tuple(p) in self.locked_cells for p in cells):
            return None
        result = frozenset(tuple(p) for p in cells)
        return result if len(result) == len(cells) else None

    def find_space(self, empty_cells, width, height):
        empty = self._empty_cells(empty_cells)
        if (empty is None or type(width) is not int or type(height) is not int
                or not 1 <= width <= self.columns - self.locked_right_columns
                or not 1 <= height <= self.rows):
            return None
        for row in range(self.rows - height + 1):
            for col in range(self.columns - self.locked_right_columns - width + 1):
                footprint = Footprint(col, row, width, height)
                if self.may_transfer(footprint) and self.cells(footprint) <= empty:
                    return footprint
        return None

    def acquired_footprint(self, before, after, width, height):
        old, new = self._empty_cells(before), self._empty_cells(after)
        if old is None or new is None or not new <= old:
            return None
        taken = old - new
        footprint = self.find_space(taken, width, height)
        return footprint if footprint is not None and self.cells(footprint) == taken else None

    def may_pick(self, kind, *, belt_free: int | None, inventory_free: int | None) -> bool:
        if kind == LootKind.GOLD:
            return True
        if kind == LootKind.FULL_REJUV:
            return type(belt_free) is int and 0 < belt_free <= 16
        if kind in (LootKind.FLAWLESS_GEM, LootKind.RUNE):
            return type(inventory_free) is int and 0 < inventory_free <= self.capacity
        return False

    def verify_locked(self, before: np.ndarray, after: np.ndarray) -> None:
        if before is None or after is None or before.shape != after.shape:
            raise Unsafe("locked_inventory_unreadable")
        x, y, w, h = self.grid
        if before.ndim != 3 or before.shape[0] < y + h or before.shape[1] < x + w:
            raise Unsafe("locked_inventory_unreadable")
        for row in range(self.rows):
            for col in range(self.columns):
                if (col, row) not in self.locked_cells:
                    continue
                left = int(x + col * w / self.columns) + 3
                right = int(x + (col + 1) * w / self.columns) - 3
                top = int(y + row * h / self.rows) + 3
                bottom = int(y + (row + 1) * h / self.rows) - 3
                a = before[top:bottom, left:right].astype(np.int16)
                b = after[top:bottom, left:right].astype(np.int16)
                if not a.size or float((np.max(np.abs(a - b), axis=2) > 20).mean()) > 0.02:
                    raise Unsafe("locked_inventory_changed")


def deposit_amount(
    on_hand, *, shared_gold, shared_capacity, shared_selected, keep: int = 800000
) -> int:
    values = (on_hand, shared_gold, shared_capacity, keep)
    if (
        shared_selected is not True
        or any(type(v) is not int for v in values)
        or min(values) < 0
        or shared_capacity <= 0
        or shared_gold > shared_capacity
    ):
        raise Unsafe("shared_gold_evidence_invalid")
    amount = max(0, on_hand - keep)
    if amount > shared_capacity - shared_gold:
        raise Unsafe("shared_gold_capacity_insufficient")
    return amount
