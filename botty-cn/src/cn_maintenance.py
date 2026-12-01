"""Reuse upstream town/Pather; never invoke generic stash/sell/transmute."""

import json
import math
import re
import time
from pathlib import Path

import cv2
import keyboard
import numpy as np
import template_finder
from cn_support import Unsafe
from config import Config
from inventory import common, personal, vendor
from logger import Logger
from item import consumables
from screen import convert_screen_to_monitor, grab
from ui_manager import ScreenObjects, is_visible
from utils.custom_mouse import mouse
from utils.misc import wait

from d2rbot.inventory import Footprint


class CNMaintenance:
    def __init__(self, bot):
        self.bot = bot
        self.profile = bot._pickit.profile
        self.equipment = bot._pickit.equipment

    def _wait(self, name, *, present=True, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            image = grab()
            if self.profile.visible(name, image) is present:
                return image
            wait(0.1)
        raise Unsafe("cn_ui_unproven:" + name)

    def _click(self, name):
        self._wait(name)
        roi = self.profile.templates[name][0]["roi"]
        point = (roi[0] + roi[2] // 2, roi[1] + roi[3] // 2)
        mouse.move(*convert_screen_to_monitor(point))
        mouse.click(button="left")
        wait(0.15)

    def deposit_shared(self):
        # run() already checks the >800000 trigger. Let the client deposit its
        # default (all carried gold, limited by stash capacity); do not edit or
        # OCR the amount. Keep only the shared-page and dialog UI checks.
        self._select_stash("shared_stash_selected")
        self._click("gold_deposit_button")
        self._wait("gold_deposit_dialog")
        self._click("gold_deposit_confirm")
        self._wait("gold_deposit_dialog", present=False)
        Logger.info("CN shared-gold deposit confirmed with client default amount; no amount/balance readback")
        return True

    def _park(self):
        mouse.move(*convert_screen_to_monitor((1000, 555)))
        # Let the client clear its software-cursor highlight before grid sensing.
        wait(1.0)

    def _select_stash(self, page):
        if page not in ("gem_stash_selected", "rune_stash_selected", "shared_stash_selected"):
            raise Unsafe("cn_stack_invalid_page")
        self._wait("stash_open")
        x, y, w, h = self.profile.templates[page][0]["roi"]
        mouse.move(*convert_screen_to_monitor((x + w // 2, y + h // 2)))
        mouse.click(button="left")
        self._park()
        self._wait(page)

    def _verify_stack_transfer(self, before, after, footprint):
        self.profile.policy.point(footprint)
        self.profile.policy.verify_locked(before, after)
        a, b = self.profile.inventory(before), self.profile.inventory(after)
        cell = (footprint.column, footprint.row)
        valid = False
        if a is not None and b is not None:
            old_empty, new_empty = set(a.empty_cells), set(b.empty_cells)
            freed = new_empty - old_empty
            if old_empty <= new_empty and cell in freed:
                columns, rows = zip(*freed)
                moved = Footprint(min(columns), min(rows),
                                  max(columns) - min(columns) + 1,
                                  max(rows) - min(rows) + 1)
                # A single Ctrl+click may clear a multi-cell unique, not just a rune.
                valid = (self.profile.policy.may_transfer(moved)
                         and freed == self.profile.policy.cells(moved))
        if not valid or not self.profile.visible("stash_open", after):
            Logger.warning(
                f"CN stack proof failed at {cell}: "
                f"free={a.free if a else None}->{b.free if b else None}; "
                f"empty_before={a.empty_cells if a else None}; "
                f"empty_after={b.empty_cells if b else None}"
            )
            raise Unsafe("cn_stack_transfer_unverified")
        return freed

    def _transfer_stack(self, footprint, before):
        source = self.profile.policy.point(footprint)
        reading = self.profile.inventory(before)
        if (not self.profile.visible("stash_open", before) or reading is None
                or (footprint.column, footprint.row) in reading.empty_cells):
            raise Unsafe("cn_stack_source_changed")
        cv2.imwrite("log/screenshots/info/cn-stack-before.png", before)
        # Ground pickup already applies the whitelist. Let the client route and
        # stack Ctrl+clicked items; do not classify tooltips or search destinations.
        mouse.move(*convert_screen_to_monitor(source))
        try:
            keyboard.press("ctrl")
            wait(0.08)
            mouse.click(button="left")
            wait(0.25)
        finally:
            keyboard.release("ctrl")
        self._park()
        after = self._wait("stash_open")
        cv2.imwrite("log/screenshots/info/cn-stack-after.png", after)
        freed = self._verify_stack_transfer(before, after, footprint)
        fresh = grab(force_new=True)
        if self._verify_stack_transfer(before, fresh, footprint) != freed:
            raise Unsafe("cn_stack_transfer_unverified")
        Logger.info(
            f"CN inventory Ctrl+click stored: source={source}; cleared_cells={sorted(freed)}; "
            "locked cells unchanged; no tooltip OCR"
        )
        return fresh

    def stack_items(self):
        transferred = 0
        self._park()
        image = self._wait("stash_open")
        for _ in range(self.profile.policy.capacity + 1):
            reading = self.profile.inventory(image)
            if reading is None:
                raise Unsafe("cn_stack_inventory_unreadable")
            occupied = [
                (c, r) for r in range(self.profile.policy.rows)
                for c in range(self.profile.policy.columns)
                if self.profile.policy.may_transfer(Footprint(c, r)) and (c, r) not in reading.empty_cells
            ]
            for cell in occupied:
                footprint = Footprint(*cell)
                # Reuse the last verified grid; refresh after each successful move
                # so a multi-cell item is never clicked again at an emptied cell.
                image = self._transfer_stack(footprint, image)
                transferred += 1
                break
            else:
                return transferred
        raise Unsafe("cn_stack_transfer_budget_exhausted")

    def _log_equipment(self, entry, result):
        item = next(item for item in self.profile.catalog.items if item.key == entry["key"])
        record = {"time": time.time(), "event": "cn_equipment_stash", "key": item.key,
                  "name": item.name, "quality": "unique", "result": result,
                  "source_column": entry["column"], "source_row": entry["row"],
                  "destination": "shared_normal"}
        with Path("log/cn-events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        Logger.info(f"CN unique equipment {item.name}: {result}")

    def store_equipment(self):
        stored = 0
        for entry in tuple(self.equipment.items):
            footprint = self.equipment.footprint(entry)
            cells = self.profile.policy.cells(footprint)
            self._select_stash("shared_stash_selected")
            source = self.profile.policy.point(footprint)
            # The pickup receipt already identifies this unique and its footprint.
            before = self._wait("shared_stash_selected")
            if not self.profile.visible("stash_open", before):
                raise Unsafe("cn_equipment_stash_lost")
            reading = self.profile.inventory(before)
            if reading is None or cells & set(reading.empty_cells):
                raise Unsafe("cn_equipment_source_unverified")
            expected = set(reading.empty_cells) | cells
            mouse.move(*convert_screen_to_monitor(source))
            try:
                keyboard.press("ctrl")
                wait(0.08)
                mouse.click(button="left")
                wait(0.25)
            finally:
                keyboard.release("ctrl")
            self._park()
            for index in range(2):
                image = self._wait("stash_open") if index == 0 else grab(force_new=True)
                if not self.profile.visible("shared_stash_selected", image):
                    self._log_equipment(entry, "unverified_stopping")
                    raise Unsafe("cn_equipment_shared_unverified")
                self.profile.policy.verify_locked(before, image)
                after = self.profile.inventory(image)
                if after is None or set(after.empty_cells) != expected:
                    self._log_equipment(entry, "unverified_stopping")
                    raise Unsafe("cn_equipment_transfer_unverified")
            self.equipment.stored(entry)  # Never clear a receipt on failed/full storage.
            self._log_equipment(entry, "verified")
            stored += 1
        return stored

    def _open_stash(self):
        bot = self.bot
        act = bot._town_manager.get_act_from_location(bot._curr_loc)
        bot._curr_loc = bot._town_manager._acts[act].open_stash(bot._curr_loc)
        if not bot._curr_loc:
            raise Unsafe("cn_stash_open_failed")
        self._wait("stash_open")

    def inventory(self):
        personal.open()
        mouse.move(*convert_screen_to_monitor((1000, 555)))
        wait(0.1)
        image = grab()
        reading = self.profile.inventory(image)
        gold = self.profile.gold(image)
        common.close()
        if reading is None or gold is None:
            import cv2

            cv2.imwrite("log/screenshots/info/cn-inventory-unreadable.png", image)
            raise Unsafe("cn_inventory_or_gold_unreadable")
        return reading, gold

    def ensure_merc(self):
        self._require_a5()
        if not Config().char["use_merc"]:
            return
        if not is_visible(ScreenObjects.MercIcon):
            Logger.info("CN merc missing in town; requesting upstream resurrection")
            self.bot._curr_loc = self.bot._town_manager.resurrect(self.bot._curr_loc)
            if not self.bot._curr_loc:
                raise Unsafe("cn_merc_revive_failed")
            common.close()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if is_visible(ScreenObjects.MercIcon):
                    wait(0.3)
                    if is_visible(ScreenObjects.MercIcon):
                        cv2.imwrite("log/screenshots/info/cn-merc-resurrection-verified.png", grab())
                        Logger.info("CN merc resurrection verified by two portrait frames")
                        return
                wait(0.1)
            raise Unsafe("cn_merc_revive_unverified")

    def _tome_inventory(self, opened):
        """Use the inventory hotkey, not generic Escape/panel recovery."""
        image = grab(force_new=True)
        if self.profile.visible("inventory_open", image) != opened:
            keyboard.send(Config().char["inventory_screen"])
        image = self._wait("inventory_open", present=opened)
        Logger.debug(f"CN TP check inventory {'opened' if opened else 'closed'} with inventory hotkey")
        return image

    def town_portal_count(self):
        """Read the actual named tome tooltip twice; unknown is not zero."""
        self._tome_inventory(True)
        try:
            self._park()
            image = grab(force_new=True)
            tome = template_finder.search(
                ["CN_TP_TOME", "TP_TOME", "TP_TOME_RED"], image,
                roi=[840, 365, 345, 140], threshold=.85,
                best_match=True, use_grayscale=True)
            if not tome.valid:
                raise Unsafe("cn_tp_tome_missing")
            mouse.move(*tome.center_monitor, randomize=0)
            wait(.35)
            values = []
            for _ in range(2):
                frame = grab(force_new=True)
                rows, _ = self.profile.native_reader.engine(frame[:570, 800:1280])
                lines = [re.sub(r"\s+", "", text) for _, text, score in rows or []
                         if math.isfinite(score) and score >= .90]
                if "城镇传送之书" not in lines:
                    raise Unsafe("cn_tp_tome_name_unverified")
                quantities = [int(m.group(1)) for text in lines
                              if (m := re.fullmatch(r"数量[:：]?(0|[1-9]|1[0-9]|20)/20", text))]
                if len(quantities) != 1:
                    cv2.imwrite("log/screenshots/info/cn-tp-count-unreadable.png", frame)
                    raise Unsafe("cn_tp_count_unreadable")
                values.append(quantities[0])
                wait(.1)
            if values[0] != values[1]:
                raise Unsafe("cn_tp_count_unstable")
            cv2.imwrite("log/screenshots/info/cn-tp-count-latest.png", frame)
            Logger.info(f"CN town portal tome: {values[0]}/20")
            return values[0]
        finally:
            self._tome_inventory(False)

    def ensure_town_portals(self):
        self._require_a5()
        count = self.town_portal_count()
        consumables.set_needs("tp", 20 - count)
        if count > 0:
            return
        Logger.info("CN empty town portal tome; buy full 20 from A5 Malah before combat")
        bot = self.bot
        act = bot._town_manager.get_act_from_location(bot._curr_loc)
        location = bot._town_manager._acts[act].open_trade_menu(bot._curr_loc)
        if not location:
            raise Unsafe("cn_tp_malah_trade_failed")
        bot._curr_loc = location
        try:
            deadline = time.monotonic() + 5
            while True:
                image = grab(force_new=True)
                title = template_finder.search("CN_MALAH_VENDOR_TITLE", image,
                                               roi=[230, 78, 90, 45], threshold=.97)
                tab = template_finder.search("CN_MALAH_MISC_TAB", image,
                                             roi=[350, 115, 90, 40], threshold=.90)
                if title.valid and tab.valid and self.profile.visible("inventory_open", image):
                    break
                if time.monotonic() >= deadline:
                    cv2.imwrite("log/screenshots/info/cn-tp-vendor-unverified.png", image)
                    raise Unsafe("cn_tp_vendor_unverified")
                wait(.1)
            mouse.move(*tab.center_monitor, randomize=0)
            mouse.click(button="left")
            wait(.3)
            if not vendor.buy_item("INV_SCROLL_TP", shift_click=True, roi=[108, 146, 330, 332]):
                raise Unsafe("cn_tp_refill_purchase_failed")
        finally:
            if common.close() is None:
                raise Unsafe("cn_tp_vendor_close_failed")
        if self.town_portal_count() != 20:
            raise Unsafe("cn_tp_refill_not_full")
        consumables.set_needs("tp", 0)
        Logger.info("CN town portal refill verified: 20/20; ready for combat")

    def _require_a5(self):
        location = getattr(self.bot, "_curr_loc", None)
        if not isinstance(location, str) or not location.lower().startswith("a5_"):
            raise Unsafe("cn_maintenance_requires_a5")

    def run(self):
        self._require_a5()
        bot = self.bot
        bot._char._cn_in_town = True
        common.close()
        self.ensure_merc()
        reading, gold = self.inventory()
        if self.equipment.pending:
            self.equipment.recover(reading)
            if self.equipment.items:
                self._open_stash()
                self.store_equipment()
                common.close()
                reading, gold = self.inventory()
        if gold > 800000:
            self._open_stash()
            self.deposit_shared()
            common.close()
        if bot._cn_state.due:
            if gold <= 800000:
                Logger.info(f"CN scheduled shared-gold deposit skipped: on_hand={gold}, trigger is >800000")
            if reading.free != self.profile.policy.capacity:
                self._open_stash()
                transferred = self.stack_items()
                Logger.info(f"CN scheduled inventory maintenance: {transferred} items stored")
                common.close()
                reading, _ = self.inventory()
                if reading.free != self.profile.policy.capacity:
                    raise Unsafe("cn_stack_unexpected_inventory_after_maintenance")
            act = bot._town_manager.get_act_from_location(bot._curr_loc)
            bot._curr_loc = bot._town_manager._acts[act].open_trade_and_repair_menu(bot._curr_loc)
            if not bot._curr_loc or not vendor.repair():
                raise Unsafe("cn_repair_unverified")
            common.close()
            bot._cn_state.maintained()
        if reading.free == 0:
            raise Unsafe("cn_inventory_full")
        # Every A5 pre-route maintenance, not only the 20-game interval.
        self.ensure_town_portals()
