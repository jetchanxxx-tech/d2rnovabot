"""Calibrated local pixel sensors. Unrecognized cells are never declared empty."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


def rectangle(value):
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 4
        or any(type(v) is not int for v in value)
    ):
        raise ValueError("sensor ROI must be four integers")
    x, y, w, h = value
    if min(x, y) < 0 or min(w, h) < 1 or x + w > 1280 or y + h > 720:
        raise ValueError("sensor ROI outside client")
    return tuple(value)


@dataclass(frozen=True)
class GridSpec:
    scene: str
    grid: tuple[int, int, int, int]
    columns: int
    rows: int
    usable_columns: int
    reference: Path
    empty_cells: tuple[tuple[int, int], ...]
    mode: str = "per_cell"
    max_mean_error: float = 8.0
    inset: int = 4

    @classmethod
    def from_dict(cls, raw, base):
        fields = {
            "scene",
            "grid",
            "columns",
            "rows",
            "usable_columns",
            "reference",
            "empty_cells",
            "mode",
            "max_mean_error",
            "inset",
        }
        if not isinstance(raw, dict) or raw.keys() != fields:
            raise ValueError("invalid grid sensor fields")
        grid = rectangle(raw["grid"])
        cols, rows, usable = (raw[n] for n in ("columns", "rows", "usable_columns"))
        if (
            any(type(v) is not int for v in (cols, rows, usable))
            or not 1 <= usable <= cols <= 10
            or not 1 <= rows <= 4
            or raw["scene"] not in {"inventory_open", "belt_expanded"}
            or raw["mode"] not in {"per_cell", "prototype"}
        ):
            raise ValueError("invalid grid layout or scene")
        reference = raw["reference"]
        if not isinstance(reference, str) or not reference or Path(reference).is_absolute():
            raise ValueError("grid reference must be a relative path")
        path = (base / reference).resolve()
        if not path.is_relative_to(base.resolve()):
            raise ValueError("grid reference escapes profile")
        cells = raw["empty_cells"]
        if (
            not isinstance(cells, list)
            or not cells
            or any(
                not isinstance(p, (list, tuple))
                or len(p) != 2
                or any(type(v) is not int for v in p)
                or not (0 <= p[0] < usable and 0 <= p[1] < rows)
                for p in cells
            )
        ):
            raise ValueError("invalid reference empty cells")
        cells = tuple(tuple(p) for p in cells)
        if len(set(cells)) != len(cells):
            raise ValueError("duplicate reference cells")
        if raw["mode"] == "per_cell" and len(cells) != usable * rows:
            raise ValueError("per-cell sensor needs each usable empty reference")
        tolerance, inset = raw["max_mean_error"], raw["inset"]
        if (
            isinstance(tolerance, bool)
            or not isinstance(tolerance, (int, float))
            or not np.isfinite(tolerance)
            or not 0 <= tolerance <= 12
            or type(inset) is not int
            or not 2 <= inset <= 10
            or grid[2] / cols <= 2 * inset + 8
            or grid[3] / rows <= 2 * inset + 8
        ):
            raise ValueError("unsafe empty-cell tolerance/inset")
        return cls(
            raw["scene"], grid, cols, rows, usable, path, cells, raw["mode"], tolerance, inset
        )


@dataclass(frozen=True)
class GridReading:
    empty_cells: tuple[tuple[int, int], ...]

    @property
    def free(self):
        return len(self.empty_cells)


class GridSensor:
    def __init__(self, spec: GridSpec):
        self.spec = spec
        try:
            self.reference = cv2.imdecode(np.fromfile(spec.reference, np.uint8), cv2.IMREAD_COLOR)
        except OSError:
            raise ValueError("missing grid reference") from None
        if self.reference is None or self.reference.shape != (spec.grid[3], spec.grid[2], 3):
            raise ValueError("invalid grid reference size")
        self.samples = {p: self.tile(self.reference, *p) for p in spec.empty_cells}

    def tile(self, image, col, row):
        s = self.spec
        w, h = s.grid[2:]
        pad = s.inset
        x1 = int(col * w / s.columns) + pad
        x2 = int((col + 1) * w / s.columns) - pad
        y1 = int(row * h / s.rows) + pad
        y2 = int((row + 1) * h / s.rows) - pad
        # Cell pitch is fractional on 720p; normalize the one-pixel difference.
        return cv2.resize(image[y1:y2, x1:x2], (24, 24), interpolation=cv2.INTER_AREA).astype(
            np.int16
        )

    def read(self, image, scenes):
        s = self.spec
        if s.scene not in scenes or image is None or image.shape != (720, 1280, 3):
            return None
        x, y, w, h = s.grid
        region = image[y : y + h, x : x + w]
        empty = []
        for row in range(s.rows):
            for col in range(s.usable_columns):
                tile = self.tile(region, col, row)
                samples = (
                    (self.samples[(col, row)],) if s.mode == "per_cell" else self.samples.values()
                )
                if any(float(np.abs(tile - ref).mean()) <= s.max_mean_error for ref in samples):
                    empty.append((col, row))
        return GridReading(tuple(empty))


def validate_sensors(raw, base):
    if not isinstance(raw, dict) or raw.keys() - {"inventory", "belt", "gold"}:
        raise ValueError("unknown sensor fields")
    for name in ("inventory", "belt"):
        if name in raw:
            spec = GridSpec.from_dict(raw[name], base)
            if name == "inventory" and (
                spec.columns,
                spec.rows,
                spec.usable_columns,
                spec.scene,
            ) != (10, 4, 8, "inventory_open"):
                raise ValueError("inventory sensor must preserve right two columns")
            if name == "belt" and (spec.columns, spec.rows, spec.scene) != (4, 4, "belt_expanded"):
                raise ValueError("belt sensor must observe all sixteen cells")
    if "gold" in raw:
        g = raw["gold"]
        if (
            not isinstance(g, dict)
            or g.keys() - {"on_hand", "shared", "shared_capacity", "dialog_amount"}
            or not {"on_hand", "shared", "shared_capacity"} <= g.keys()
            or type(g["shared_capacity"]) is not int
            or not 1 <= g["shared_capacity"] <= 100000000
        ):
            raise ValueError("invalid gold sensor fields")
        rectangle(g["on_hand"])
        rectangle(g["shared"])
        if "dialog_amount" in g:
            rectangle(g["dialog_amount"])
