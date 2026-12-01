"""Verified town operations. Never falls back to personal storage or auto-selling."""

from __future__ import annotations

import numpy as np

from .inventory import Footprint, deposit_amount
from .model import Unsafe
from .ocr import OfflineOCR
from .vision import crop


class MaintenanceController:
    def __init__(self, ctl, *, ocr=None):
        self.c = ctl
        self.ocr = ocr or OfflineOCR()

    def _gold(self):
        c = self.c
        spec = c.profile.sensors.get("gold")
        if not spec:
            raise Unsafe("gold_sensors_missing")
        frame = c.observe()
        if not frame.has("stash_open") or not frame.has("shared_stash_selected"):
            raise Unsafe("shared_stash_not_confirmed")
        balances = []
        for name in ("on_hand", "shared"):
            balances.append(
                self.ocr.number(crop(frame.image, spec[name]), maximum=spec["shared_capacity"])
            )
        fresh = c.observe()
        if (
            any(v is None for v in balances)
            or not fresh.has("shared_stash_selected")
            or not fresh.has("stash_open")
            or any(
                not np.array_equal(crop(frame.image, spec[n]), crop(fresh.image, spec[n]))
                for n in ("on_hand", "shared")
            )
        ):
            raise Unsafe("gold_balances_unreadable_or_changed")
        return fresh, *balances

    def _entered_amount(self):
        c = self.c
        spec = c.profile.sensors.get("gold", {})
        roi = spec.get("dialog_amount")
        if not roi:
            raise Unsafe("gold_dialog_sensor_missing")
        frame = c.wait_for("gold_deposit_dialog")
        value = self.ocr.number(crop(frame.image, roi))
        fresh = c.observe()
        if not fresh.has("gold_deposit_dialog") or not np.array_equal(
            crop(frame.image, roi), crop(fresh.image, roi)
        ):
            raise Unsafe("gold_deposit_amount_changed")
        return value

    def deposit_surplus(self):
        c = self.c
        c.wait_for("shared_stash_selected")
        before, on_hand, shared = self._gold()
        amount = deposit_amount(
            on_hand,
            shared_gold=shared,
            shared_capacity=c.profile.sensors["gold"]["shared_capacity"],
            shared_selected=before.has("shared_stash_selected"),
            keep=c.cfg.maintenance.gold_keep,
        )
        if not amount:
            return 0
        c.click("gold_deposit_button", require="shared_stash_selected")
        c.wait_for("gold_deposit_dialog")
        c.click("gold_deposit_amount", require="gold_deposit_dialog")
        c.key("a", modifiers=("ctrl",), require="gold_deposit_dialog")
        c.text(str(amount), require="gold_deposit_dialog")
        if self._entered_amount() != amount:
            raise Unsafe("gold_deposit_amount_unverified")
        c.click("gold_deposit_confirm", require="gold_deposit_dialog")
        c.wait_absent("gold_deposit_dialog")
        after, remaining, new_shared = self._gold()
        c.cfg.inventory.verify_locked(before.image, after.image)
        if remaining != on_hand - amount or new_shared != shared + amount:
            raise Unsafe("gold_deposit_unverified")
        return amount

    def _stack_count(self, target):
        c = self.c
        frame = c.wait_for(target.page)
        value = self.ocr.number(crop(frame.image, target.counter), maximum=target.maximum)
        fresh = c.observe()
        if (
            value is None
            or not fresh.has(target.page)
            or not np.array_equal(
                crop(frame.image, target.counter), crop(fresh.image, target.counter)
            )
        ):
            raise Unsafe("stack_counter_unreadable_or_changed")
        return value

    def stack_items(self):
        c = self.c
        count = 0
        for _ in range(33):
            frame = c.wait_for("inventory_open")
            if frame.inventory_free is None:
                raise Unsafe("inventory_capacity_unknown")
            if frame.inventory_free == 32:
                return count
            choices = [n for n in c.profile.storage if frame.has(n)]
            if not choices:
                raise Unsafe("unclassified_inventory_items_no_transfer")
            name = choices[0]
            target = c.profile.storage[name]
            c.click(
                "gem_stash_tab" if target.page == "gem_stash_selected" else "rune_stash_tab",
                require="stash_open",
            )
            before = c.wait_for(target.page)
            old_count = self._stack_count(target)
            if old_count >= target.maximum:
                raise Unsafe("stack_capacity_insufficient")
            before = c.observe()
            if not before.has(name) or before.inventory_free is None:
                raise Unsafe("stack_source_changed")
            px, py = before.evidence[name].point
            x, y, w, h = c.cfg.inventory.grid
            item = Footprint(int((px - x) * 10 / w), int((py - y) * 4 / h))
            point = c.cfg.inventory.point(item)
            c.click_point(point, modifiers=("ctrl",), require=target.page)
            c.move_point((700, 550), require=target.page)
            c.sleep(0.25)
            new_count = self._stack_count(target)
            after = c.observe()
            c.cfg.inventory.verify_locked(before.image, after.image)
            if (
                after.inventory_free != before.inventory_free + 1
                or new_count != old_count + 1
                or not after.has(target.page)
            ):
                raise Unsafe("stack_transfer_unverified")
            # Counter and exact source cell, not only total free space, must change.
            spec = c.profile.sensors.get("inventory")
            if spec:
                from .sensors import GridSensor, GridSpec

                cells = GridSensor(GridSpec.from_dict(spec, c.profile.base)).read(
                    after.image, after.evidence
                )
                if cells is None or (item.column, item.row) not in cells.empty_cells:
                    raise Unsafe("stack_source_not_empty")
            count += 1
        raise Unsafe("stack_transfer_budget_exhausted")

    def repair(self):
        c = self.c
        before = c.wait_for("repair_vendor_open")
        if before.has("repair_failed"):
            raise Unsafe("repair_failed")
        c.click("repair_all", require="repair_vendor_open")
        after = c.wait_for("repair_confirmed", stable=0.3)
        if after.has("repair_failed"):
            raise Unsafe("repair_failed")
        c.cfg.inventory.verify_locked(before.image, after.image)
