"""Botty PickIt interface backed by the existing exact, offline Chinese OCR.

No English pickit fallback. High-value collection uses calibrated sensors,
not label disappearance. K3C gold is explicitly logged as a best-effort attempt.
"""

import json
import math
import time
from pathlib import Path

import cv2
import keyboard
from cn_support import CNProfile, LootKind
from config import Config
from health_manager import set_panel_check_paused
from inventory import belt, common, personal
from logger import Logger
from screen import convert_screen_to_monitor, grab
from utils.custom_mouse import mouse
from utils.misc import wait


class CNPickIt:
    def __init__(self):
        from cn_equipment import EquipmentJournal

        self.profile = CNProfile()
        self.equipment = EquipmentJournal(policy=self.profile.policy)
        self.label_reader = self.profile.native_reader
        self.label_reader.min_gold = Config().cn.get("min_gold_pickup", 5000)
        self.timeout = 30

    def _log(self, item, result):
        record = {
            "time": time.time(),
            "event": "cn_pickup",
            "key": item.key,
            "name": item.name,
            "result": result,
        }
        if item.kind == LootKind.UNIQUE_EQUIPMENT:
            record.update(quality="unique", width=item.width, height=item.height)
        path = Path("log/cn-events.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        Logger.info(f"CN pickup {item.name}: {result}")

    def _labels(self, roi=(180, 75, 920, 475)):
        keyboard.press(Config().char["show_items"])
        try:
            wait(0.2)
            image = grab()
        finally:
            keyboard.release(Config().char["show_items"])
        cv2.imwrite("log/screenshots/info/cn-latest-loot.png", image)
        rows = self.label_reader.labels(image, roi)
        Logger.info(
            f"CN visible whitelist labels: {[(item.key, confidence) for item, point, confidence in rows]}"
        )
        return rows

    def _capacity(self, kind):
        set_panel_check_paused(True)
        try:
            if kind == LootKind.FULL_REJUV:
                opened = belt.open()
                image = grab(force_new=True) if opened is not None else None
                reading = self.profile.belt(image)
                fresh_frame = grab(force_new=True)
                fresh = self.profile.belt(fresh_frame)
                belt.close()
                if reading is None or fresh is None or reading.empty_cells != fresh.empty_cells:
                    for name, frame in (("first", image), ("second", fresh_frame)):
                        if frame is not None:
                            cv2.imwrite(f"log/screenshots/info/cn-belt-unreadable-{name}.png", frame)
                    details = {name: {"frame": self.profile.belt_frame_metrics(frame),
                                      "empty_cells": list(value.empty_cells) if value is not None else None}
                               for name, frame, value in (("first", image, reading),
                                                          ("second", fresh_frame, fresh))}
                    try:
                        Path("log/screenshots/info/cn-belt-unreadable.json").write_text(
                            json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
                    except OSError as error:
                        Logger.warning(f"CN belt diagnostic could not be saved: {error}")
                    Logger.warning(f"CN belt capacity unreadable/unstable; full rejuvenation pickup skipped; {details}")
                    return None, None, None, None
                return None, reading.free, None, None
            image = personal.open()
            mouse.move(*convert_screen_to_monitor((700, 550)))
            wait(0.06)
            image = grab()
            reading = self.profile.inventory(image)
            fresh = self.profile.inventory(grab())
            if kind == LootKind.GOLD:
                gold = self.profile.gold(image)
                if gold != self.profile.gold(grab()):
                    gold = None
            else:
                gold = None
            common.close()
            if reading is None or fresh is None or reading.empty_cells != fresh.empty_cells:
                return None, None, None, None
            return reading, None, gold, image
        finally:
            common.close()
            set_panel_check_paused(False)

    def _pickup(self, item, char, *, row=None, best_effort=False, deadline=None,
                _rune_attempt=1, _rune_receipt=None):
        self._last_pickup_row = row
        if deadline is not None and time.monotonic() >= deadline:
            self._log(item, "deferred_time_budget")
            return False
        fast_gold = best_effort and item.kind == LootKind.GOLD
        # Gold uses neither inventory cells nor belt slots. K3C must not open
        # inventory / run balance OCR twice for every pile of optional gold.
        before, belt_before, gold_before, image_before = (
            (None, None, None, None) if fast_gold else self._capacity(item.kind)
        )
        if _rune_receipt is not None:
            original, original_image = _rune_receipt
            if original_image is not None and image_before is not None:
                self.profile.policy.verify_locked(original_image, image_before)
            # A delayed first receipt must be counted once, not followed by a
            # second click on another same-name drop with a reset baseline.
            if before is not None and self.profile.policy.acquired_footprint(
                    original.empty_cells, before.empty_cells, 1, 1) is not None:
                Logger.info(f"CN rune pickup {item.key}: delayed inventory receipt confirmed")
                self._log(item, "verified")
                return True
            if before is None or set(before.empty_cells) != set(original.empty_cells):
                self._log(item, "unverified_stopping")
                raise RuntimeError("cn_pickup_unverified:" + item.key)
        free = before.free if before is not None else None
        equipment = item.kind == LootKind.UNIQUE_EQUIPMENT
        if equipment:
            allowed = before is not None and self.profile.policy.find_space(
                before.empty_cells, item.width, item.height) is not None
        else:
            allowed = self.profile.policy.may_pick(item.kind, belt_free=belt_before, inventory_free=free)
        if not allowed:
            if item.kind == LootKind.FULL_REJUV:
                reason = "skipped_belt_full" if belt_before == 0 else "skipped_belt_unreadable"
            else:
                reason = "skipped_capacity_unknown_or_full"
            self._log(item, reason)
            return False
        if item.kind == LootKind.GOLD and not fast_gold and gold_before is None:
            self._log(item, "skipped_gold_unreadable")
            return False
        # A supplied row is an APPROACH hint only, never a click coordinate.
        # K3C reuses its scan, then always re-identifies after the first TP.
        choices = [row] if row is not None else [
            candidate for candidate in self._labels() if candidate[0].key == item.key
        ]
        if not choices:
            return False
        found, point, confidence = min(
            choices, key=lambda row: (row[1][0] - 640) ** 2 + (row[1][1] - 360) ** 2
        )
        self._last_pickup_row = (found, point, confidence)
        # Like upstream PickIt, approach loot before clicking. CN Trav stairs
        # can block a walk even inside upstream's 267px radius: click near only.
        # Re-read after each TP: old label coordinates are not world positions.
        # Always TP once before clicking, then use a freshly recognized label.
        for attempt in range(3):
            if deadline is not None and time.monotonic() >= deadline:
                self._log(item, "deferred_time_budget")
                return False
            if attempt > 0 and math.dist(point, (640, 360)) <= min(Config().cn.get("pickup_click_dist", 100), Config().ui_pos["item_dist"]):
                break
            if attempt == 2 or (best_effort and attempt > 0) or not char.capabilities.can_teleport_natively:
                self._log(item, "skipped_out_of_reach")
                return False
            Logger.debug(f"CN loot approach {item.key}: point={point}, attempt={attempt + 1}")
            char.pre_move()
            char.move(convert_screen_to_monitor(point), force_tp=True)
            wait(.15)
            # After TP the target must be near the character. Recognize this
            # smaller region first; only critical loot gets a full-frame retry.
            near_rows = self._labels((440, 220, 400, 280)) if row is not None else self._labels()
            choices = [candidate for candidate in near_rows if candidate[0].key == item.key]
            if (not choices and row is not None and not best_effort
                    and (deadline is None or time.monotonic() < deadline)):
                choices = [candidate for candidate in self._labels() if candidate[0].key == item.key]
            if not choices:
                # Movement/label disappearance is never collection evidence.
                self._log(item, "skipped_label_after_approach")
                return False
            found, point, confidence = min(
                choices, key=lambda row: (row[1][0] - 640) ** 2 + (row[1][1] - 360) ** 2
            )
            self._last_pickup_row = (found, point, confidence)
        if deadline is not None and time.monotonic() >= deadline:
            self._log(item, "deferred_time_budget")
            return False
        if equipment:
            self.equipment.prepare(item, before.empty_cells)
        keyboard.press(Config().char["show_items"])
        try:
            wait(0.1)
            Logger.debug(f"CN pickup click {item.key}: point={point}, label_confidence={confidence:.2f}")
            if not fast_gold:
                cv2.imwrite("log/screenshots/info/cn-pickup-click-before.png", grab(force_new=True))
            char.pick_up_item(convert_screen_to_monitor(point), found.key)
        finally:
            keyboard.release(Config().char["show_items"])
        if fast_gold:
            self._log(found, "attempted_best_effort")
            return False  # A click is not verified acquisition; do not inflate counts.
        wait(0.4)
        cv2.imwrite("log/screenshots/info/cn-pickup-click-after.png", grab(force_new=True))
        after, belt_after, gold_after, image_after = self._capacity(item.kind)
        if item.kind == LootKind.FULL_REJUV:
            proved = type(belt_after) is int and belt_after == belt_before - 1
        elif item.kind == LootKind.GOLD:
            proved = type(gold_after) is int and gold_after > gold_before
        elif equipment:
            proved = before is not None and after is not None and self.profile.policy.acquired_footprint(
                before.empty_cells, after.empty_cells, item.width, item.height) is not None
        elif item.kind == LootKind.RUNE:
            proved = before is not None and after is not None and self.profile.policy.acquired_footprint(
                before.empty_cells, after.empty_cells, 1, 1) is not None
        else:
            proved = before is not None and after is not None and after.free == before.free - 1
        if image_before is not None and image_after is not None:
            self.profile.policy.verify_locked(image_before, image_after)
        if not proved:
            Logger.warning(
                f"CN pickup proof failed {item.key}: gold={gold_before}->{gold_after}; belt={belt_before}->{belt_after}; inventory={free}->{after.free if after is not None else None}"
            )
            for name, frame in (("before", image_before), ("after", image_after)):
                if frame is not None:
                    cv2.imwrite(f"log/screenshots/info/cn-pickup-unverified-{name}.png", frame)
            if best_effort:
                self._log(item, "attempted_unverified_best_effort")
                return False
            # Only the deadline-bounded council rune path retries, at most
            # three clicks. Unknown capacity, changed cells or lock failures
            # never authorize another attempt. Uniques keep their journal flow.
            if (item.kind == LootKind.RUNE and _rune_attempt < 3
                    and deadline is not None and time.monotonic() < deadline
                    and before is not None and after is not None
                    and set(before.empty_cells) == set(after.empty_cells)):
                self._log(item, f"unverified_retry_{_rune_attempt + 1}_of_3")
                Logger.info(f"CN rune pickup {item.key}: re-scan and TP for attempt {_rune_attempt + 1}/3")
                # No old row: re-identify before TP and again before clicking.
                if self._pickup(item, char, deadline=deadline,
                                _rune_attempt=_rune_attempt + 1,
                                _rune_receipt=_rune_receipt or (before, image_before)):
                    return True
            self._log(item, "unverified_stopping")
            raise RuntimeError("cn_pickup_unverified:" + item.key)
        if equipment:
            self.equipment.confirm(after)
        self._log(item, "verified")
        return True

    @staticmethod
    def _unattempted(rows, attempted):
        # A failed label is not a blacklist for every drop of that item type.
        # Tolerate small OCR shifts, but retain separate nearby label instances.
        return [row for row in rows if not any(
            row[0].key == old[0].key and row[0].name == old[0].name
            and math.dist(row[1], old[1]) <= 12
            for old in attempted)]

    def pick_up_council(self, char, move_to_landing, *, deadline):
        """Both landings: critical loot first, then optional loot while time remains.

        The target deadline never aborts an in-flight inventory proof or a safe
        return. Verified critical pickups renew the progress window, within ONE
        30s cap shared by both landings. Optional loot gets a short independent
        allowance even when travel/combat already used up the route target.
        None means the other landing could not be reached, not an empty loot scan.
        """
        started = time.monotonic()
        progress_window = Config().cn["trav_priority_pickup_s"]
        critical_limit = started + self.timeout
        critical_deadline = min(critical_limit, max(deadline, started + progress_window))
        critical = (LootKind.UNIQUE_EQUIPMENT, LootKind.RUNE)
        picked = False
        rows = []
        try:
            for node in (230, 227):
                if node == 227 and not move_to_landing(node):
                    return None
                Logger.info(f"CN K3C priority loot scan node={node}")
                rows = self._labels()
                skipped = []
                for _ in range(32):
                    candidates = self._unattempted([r for r in rows if r[0].kind in critical], skipped)
                    if not candidates:
                        break
                    if time.monotonic() >= critical_deadline:
                        for item, _, _ in candidates:
                            self._log(item, "deferred_priority_budget")
                        break
                    row = min(candidates, key=lambda r: math.dist(r[1], (640, 360)))
                    item = row[0]
                    if self._pickup(item, char, row=row, deadline=critical_deadline):
                        picked = True
                        critical_deadline = min(critical_limit, max(
                            critical_deadline, time.monotonic() + progress_window))
                    else:
                        skipped.append(self._last_pickup_row or row)
                    # A mandatory post-click proof may finish past the deadline.
                    if time.monotonic() >= critical_deadline:
                        break
                    rows = self._labels()
            # Do not spend optional-loot time before BOTH critical scans. Stay
            # at 227 instead of another round trip just for a few gold piles.
            optional_deadline = max(deadline, time.monotonic() + Config().cn.get("trav_optional_pickup_s", 6))
            Logger.info(f"CN K3C optional loot window={optional_deadline - time.monotonic():.2f}s; "
                        "gold uses fast attempts without balance OCR")
            attempted = []
            priority = {LootKind.GOLD: 0, LootKind.FULL_REJUV: 1, LootKind.FLAWLESS_GEM: 2}
            for _ in range(16):
                if time.monotonic() + 2.5 >= optional_deadline:
                    Logger.info("CN K3C optional loot allowance exhausted; returning to A5")
                    break
                candidates = self._unattempted([r for r in rows if r[0].kind in priority], attempted)
                if not candidates:
                    break
                row = min(candidates, key=lambda r: (priority[r[0].kind], math.dist(r[1], (640, 360))))
                item = row[0]
                picked |= self._pickup(item, char, row=row, best_effort=True, deadline=optional_deadline)
                attempted.append(self._last_pickup_row or row)
                if time.monotonic() + 2.5 >= optional_deadline:
                    break
                rows = self._labels()
            return picked
        finally:
            keyboard.release(Config().char["show_items"])
            Logger.info(f"CN K3C two-point loot elapsed={time.monotonic() - started:.2f}s; "
                        "gold attempts are not verified pickup counts")

    def pick_up_items(self, char):
        started = time.monotonic()
        picked = False
        skipped = []
        try:
            for _ in range(32):
                if time.monotonic() - started > self.timeout:
                    break
                rows = self._unattempted(self._labels(), skipped)
                if not rows:
                    break
                row = rows[0]
                item = row[0]
                if self._pickup(item, char, row=row):
                    picked = True
                else:
                    skipped.append(self._last_pickup_row or row)
            return picked
        finally:
            keyboard.release(Config().char["show_items"])
