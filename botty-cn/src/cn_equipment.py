"""Atomic receipts for only the two approved CN unique bases. No desktop input."""
import json
import os
from pathlib import Path

from d2rbot.inventory import Footprint, InventoryPolicy, LootKind
from d2rbot.model import Unsafe
from d2rbot.ocr import EQUIPMENT_SIZES


class EquipmentJournal:
    def __init__(self, path=Path("log/cn-equipment.json"), policy=None):
        self.path = Path(path)
        self.policy = policy if policy is not None else InventoryPolicy()
        data = {"version": 1, "items": [], "intent": None}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.keys() != {"version", "items", "intent"}
                or type(data["version"]) is not int or data["version"] != 1
                or not isinstance(data["items"], list) or len(data["items"]) > 8):
            raise ValueError("invalid_cn_equipment_journal")
        occupied = set()
        for entry in data["items"]:
            if (not isinstance(entry, dict) or entry.keys() != {"key", "column", "row"}
                    or not isinstance(entry["key"], str) or entry["key"] not in EQUIPMENT_SIZES):
                raise ValueError("invalid_cn_equipment_receipt")
            cells = self.policy.cells(self.footprint(entry))
            if occupied & cells:
                raise ValueError("overlapping_cn_equipment_receipts")
            occupied.update(cells)
        intent = data["intent"]
        if intent is not None:
            if (not isinstance(intent, dict) or intent.keys() != {"key", "before_empty"}
                    or not isinstance(intent["key"], str) or intent["key"] not in EQUIPMENT_SIZES):
                raise ValueError("invalid_cn_equipment_intent")
            empty = self.policy._empty_cells(intent["before_empty"])
            if empty is None or occupied & empty:
                raise ValueError("invalid_cn_equipment_intent_cells")
        self.items = data["items"]
        self.intent = intent

    @property
    def pending(self):
        return bool(self.items) or self.intent is not None

    @staticmethod
    def footprint(entry):
        width, height = EQUIPMENT_SIZES[entry["key"]]
        return Footprint(entry["column"], entry["row"], width, height)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump({"version": 1, "items": self.items, "intent": self.intent}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)

    def prepare(self, item, empty_cells):
        if (item is None or item.kind != LootKind.UNIQUE_EQUIPMENT
                or item.key not in EQUIPMENT_SIZES):
            raise Unsafe("cn_equipment_invalid_item")
        empty = self.policy._empty_cells(empty_cells)
        if (self.intent is not None or empty is None
                or self.policy.find_space(empty, item.width, item.height) is None
                or any(self.policy.cells(self.footprint(entry)) & empty for entry in self.items)):
            raise Unsafe("cn_equipment_pickup_intent_invalid")
        self.intent = {"key": item.key, "before_empty": sorted(empty)}
        self._save()  # Must complete before any ground-item click.

    def confirm(self, reading):
        if reading is None:
            raise Unsafe("cn_equipment_inventory_unreadable")
        if self.intent is None:
            raise Unsafe("cn_equipment_no_pickup_intent")
        width, height = EQUIPMENT_SIZES[self.intent["key"]]
        footprint = self.policy.acquired_footprint(
            self.intent["before_empty"], reading.empty_cells, width, height)
        if footprint is None or any(self.policy.cells(self.footprint(entry)) & self.policy.cells(footprint)
                                    for entry in self.items):
            raise Unsafe("cn_equipment_pickup_unverified")
        entry = {"key": self.intent["key"], "column": footprint.column, "row": footprint.row}
        self.items.append(entry)
        self.intent = None
        self._save()
        return entry

    def recover(self, reading):
        if reading is None or self.policy._empty_cells(reading.empty_cells) is None:
            raise Unsafe("cn_equipment_inventory_unreadable")
        if self.intent is not None:
            if set(map(tuple, self.intent["before_empty"])) == set(reading.empty_cells):
                self.intent = None  # Interrupted before pickup; no item was acquired.
                self._save()
            else:
                self.confirm(reading)
        if any(self.policy.cells(self.footprint(entry)) & set(reading.empty_cells) for entry in self.items):
            raise Unsafe("cn_equipment_pending_source_missing")

    def stored(self, entry):
        if entry not in self.items:
            raise Unsafe("cn_equipment_receipt_missing")
        self.items.remove(entry)
        self._save()
