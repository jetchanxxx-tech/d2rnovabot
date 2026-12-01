"""Guarded, bounded loot flow; disappearance alone is never pickup proof."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .inventory import LootKind
from .model import Action, Unsafe
from .ocr import CatalogItem, ItemCatalog, OfflineOCR
from .sensors import rectangle
from .vision import crop


@dataclass(frozen=True)
class CapacitySnapshot:
    frame: object
    gold: int | None = None


class LootController:
    # An invocation is bounded even when labels remain visible or the ground is crowded.
    MAX_OCR_PICKUPS = 42

    def __init__(self, ctl, *, ocr=None, catalog=None, loot_roi=None):
        """Opt in with a local ItemCatalog/path AND a calibrated ground-label ROI.

        Without both options the existing template mode is unchanged. OCR mode never
        falls back to templates when recognition is missing/unsafe.
        """
        self.c = ctl
        self.ocr = ocr if ocr is not None else OfflineOCR()
        if (catalog is None) != (loot_roi is None):
            raise ValueError("OCR loot requires both catalog and loot_roi")
        self.catalog = None
        self.loot_roi = None
        if catalog is not None:
            self.loot_roi = rectangle(loot_roi)
            self.catalog = (
                catalog if isinstance(catalog, ItemCatalog) else ItemCatalog.load(catalog)
            )
            if ctl.cfg.inventory.locked_right_columns < 2:
                raise ValueError("OCR loot requires at least two locked right inventory columns")

    def _scene(self, frame, *, ground=False):
        forbidden = (
            "stash_open",
            "repair_vendor_open",
            "save_exit",
            "online_lobby",
            "create_form",
            "disconnected",
            "character_dead",
            "loading",
            "waypoint_open",
            "cube_open",
            "trade_open",
            "vendor_open",
        )
        if (
            not frame.has("in_game")
            or any(frame.has(name) for name in forbidden)
            or (ground and any(frame.has(name) for name in ("inventory_open", "belt_expanded")))
        ):
            raise Unsafe("loot_scene_unsafe")
        if (
            not isinstance(frame.image, np.ndarray)
            or frame.image.shape != (720, 1280, 3)
            or frame.image.dtype != np.uint8
        ):
            raise Unsafe("loot_frame_unreadable")

    def _close_panels(self):
        c = self.c
        if c.observe().has("belt_expanded"):
            c.key(c.cfg.keys.belt_expand, require="in_game")
            c.wait_absent("belt_expanded")
        if c.observe().has("inventory_open"):
            c.key(c.cfg.keys.inventory, require="in_game")
            c.wait_absent("inventory_open")

    def _measure(self, *, gold=False):
        c = self.c
        try:
            initial = c.observe()
            self._scene(initial)
            if not initial.has("inventory_open"):
                c.key(c.cfg.keys.inventory, require="in_game")
                c.wait_for("inventory_open")
            if not c.observe().has("belt_expanded"):
                c.key(c.cfg.keys.belt_expand, require="in_game")
                c.wait_for("belt_expanded")
            c.move_point((700, 550), require="inventory_open")
            c.sleep(0.15)
            frame = c.observe()
            self._scene(frame)
            if not frame.has("inventory_open") or not frame.has("belt_expanded"):
                raise Unsafe("loot_capacity_scene_unproven")
            value = None
            if gold:
                spec = c.profile.sensors.get("gold")
                if not spec:
                    raise Unsafe("gold_sensor_missing")
                region = crop(frame.image, spec["on_hand"]).copy()
                value = self.ocr.number(region)
                fresh = c.observe()
                self._scene(fresh)
                if (
                    not self._count(value, 100000000)
                    or not fresh.has("inventory_open")
                    or not fresh.has("belt_expanded")
                    or not np.array_equal(region, crop(fresh.image, spec["on_hand"]))
                ):
                    raise Unsafe("loot_gold_unreadable_or_changed")
                frame = fresh
            return CapacitySnapshot(replace(frame, image=frame.image.copy()), value)
        finally:
            self._close_panels()

    @staticmethod
    def _count(value, maximum):
        return type(value) is int and 0 <= value <= maximum

    def _may_pick(self, kind, before):
        frame = before.frame
        return self.c.cfg.inventory.may_pick(
            kind, belt_free=frame.belt_free, inventory_free=frame.inventory_free
        ) and (kind != LootKind.FULL_REJUV or self._count(frame.inventory_free, 32))

    def _verify_pickup(self, kind, before, after):
        self.c.cfg.inventory.verify_locked(before.frame.image, after.frame.image)
        a, b = before.frame, after.frame
        if kind == LootKind.GOLD:
            proven = (
                self._count(before.gold, 100000000)
                and self._count(after.gold, 100000000)
                and after.gold > before.gold
            )
        elif kind == LootKind.FULL_REJUV:
            proven = (
                self._count(b.belt_free, 16)
                and b.belt_free == a.belt_free - 1
                and self._count(b.inventory_free, 32)
                and b.inventory_free == a.inventory_free
            )
        else:
            proven = self._count(b.inventory_free, 32) and b.inventory_free == a.inventory_free - 1
        if not proven:
            raise Unsafe("loot_pickup_unverified")

    def pickup_template(self, name):
        c = self.c
        kind = c.profile.loot_kinds.get(name)
        if kind not in set(LootKind):
            raise Unsafe("loot_kind_not_whitelisted")
        frame = c.observe()
        self._scene(frame, ground=True)
        if not frame.has(name):
            return False
        before = self._measure(gold=kind == LootKind.GOLD)
        if not self._may_pick(kind, before):
            return False
        self._scene(c.observe(), ground=True)
        c.click(name, require="in_game")
        c.sleep(0.25)
        after = self._measure(gold=kind == LootKind.GOLD)
        self._verify_pickup(kind, before, after)
        return True

    def _read_labels(self):
        c = self.c
        frame = c.observe()
        self._scene(frame, ground=True)
        # Keep immutable evidence even if a capture backend reuses its image buffer.
        image = frame.image.copy()
        labels = self.ocr.labels(
            image, self.loot_roi, self.catalog, min_confidence=90, include_boxes=True
        )
        fresh = c.observe()
        self._scene(fresh, ground=True)
        result = []
        seen = set()
        x, y, w, h = self.loot_roi
        if not isinstance(labels, (list, tuple)):
            raise Unsafe("loot_ocr_invalid_result")
        for label in labels:
            if not isinstance(label, (list, tuple)) or len(label) != 4:
                raise Unsafe("loot_ocr_invalid_result")
            item, point, confidence, box = label
            if (
                not isinstance(item, CatalogItem)
                or self.catalog.classify(item.name) != item
                or not isinstance(confidence, (int, float))
                or isinstance(confidence, bool)
                or not math.isfinite(confidence)
                or not 90 <= confidence <= 100
                or not isinstance(point, (tuple, list))
                or len(point) != 2
                or any(type(v) is not int for v in point)
                or not (x <= point[0] < x + w and y <= point[1] < y + h)
            ):
                raise Unsafe("loot_ocr_invalid_result")
            try:
                bx, by, bw, bh = rectangle(box)
            except ValueError:
                raise Unsafe("loot_ocr_invalid_box") from None
            if not (
                x <= bx <= point[0] < bx + bw <= x + w and y <= by <= point[1] < by + bh <= y + h
            ):
                raise Unsafe("loot_ocr_invalid_box")
            # Background animation is irrelevant; the entire recognized label box
            # must still match a new capture after the offline OCR call returns.
            if not np.array_equal(crop(image, box), crop(fresh.image, box)):
                raise Unsafe("loot_ocr_frame_changed")
            point = tuple(point)
            if point in seen:
                raise Unsafe("loot_ocr_ambiguous_target")
            seen.add(point)
            if not c.cfg.inventory.protected_point(point):
                result.append((item, point))
        return fresh, result

    def pickup_ocr(self):
        """Pick at most one item, with two independent recognitions and a receipt."""
        if self.catalog is None:
            raise Unsafe("loot_ocr_not_configured")
        _, candidates = self._read_labels()
        for item, point in candidates:
            before = self._measure(gold=item.kind == LootKind.GOLD)
            if not self._may_pick(item.kind, before):
                continue
            # Opening/closing capacity panels can invalidate label positions. Never
            # click a cached coordinate, nor retarget a moved or changed label.
            frame, confirmed = self._read_labels()
            if (item, point) not in confirmed:
                return False
            # Bind the action to the exact fresh frame whose scene and label pixels
            # were checked. click_point() would capture a different, unchecked frame.
            # Control._deliver still enforces stop, locked-point and input-age guards.
            self.c._deliver(Action("click", "left", point), frame)
            self.c.sleep(0.25)
            after = self._measure(gold=item.kind == LootKind.GOLD)
            self._verify_pickup(item.kind, before, after)
            return True
        return False

    def run(self):
        c = self.c
        self._scene(c.observe(), ground=True)
        # The profile must be calibrated with the game's item-label toggle mode.
        c.key(c.cfg.keys.show_items, require="in_game")
        c.sleep(0.2)
        picked = 0
        if self.catalog is not None:
            for _ in range(self.MAX_OCR_PICKUPS):
                if not self.pickup_ocr():
                    break
                picked += 1
        else:
            for name in c.profile.loot_templates:
                if self.pickup_template(name):
                    picked += 1
        return picked
