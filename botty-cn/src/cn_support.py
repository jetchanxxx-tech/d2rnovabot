"""Thin reuse of the existing exact CN catalog, sensors and protected-grid rules.

No Windows imports, input, hooks, HTTP or model calls. Also usable by tests.
"""

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from cn_gui_model import LockSettings
from cn_runtime import ocr_root, profile_root, tesseract_executable

WORKSPACE = Path(__file__).resolve().parents[2]
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(WORKSPACE / "src"))
from d2rbot.inventory import InventoryPolicy  # noqa: E402 - source checkout path above
from d2rbot.inventory import LootKind as LootKind  # noqa: E402
from d2rbot.model import Unsafe  # noqa: E402
from d2rbot.ocr import ItemCatalog, OfflineOCR  # noqa: E402
from d2rbot.sensors import GridSensor, GridSpec  # noqa: E402


class CNProfile:
    def __init__(self, base=None):
        self.base = Path(base or profile_root())
        self.data = json.loads((self.base / "cn-720p.json").read_text(encoding="utf-8-sig"))
        self.catalog = ItemCatalog.load(self.base / "item-catalog.json")
        self.ocr = OfflineOCR(executable=tesseract_executable(), tessdata=ocr_root() / "tessdata", timeout=8)
        self.policy = InventoryPolicy(grid=tuple(self.data["sensors"]["inventory"]["grid"]),
                                      extra_locked_cells=LockSettings(self.base / "inventory-lock.json").load())
        self.templates = {}
        for name, entry in self.data["templates"].items():
            image = cv2.imdecode(np.fromfile(self.base / entry["file"], np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise Unsafe("cn_template_missing:" + name)
            self.templates[name] = (entry, image)
        self.sensors = {
            name: GridSensor(GridSpec.from_dict(self.data["sensors"][name], self.base))
            for name in ("inventory", "belt")
        }

    @property
    def native_reader(self):
        if not hasattr(self, "_native_reader"):
            from cn_loot_ocr import CNLabelReader

            self._native_reader = CNLabelReader(self.catalog)
        return self._native_reader

    def visible(self, name, image):
        if name not in self.templates or image is None or image.shape != (720, 1280, 3):
            return False
        spec, template = self.templates[name]
        x, y, w, h = spec["roi"]
        region = image[y : y + h, x : x + w]
        if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
            return False
        score = float(cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1])
        return math.isfinite(score) and score >= spec["threshold"]

    def pindle_target(self, image):
        """Read only the exactly named Pindle HUD; absent/other targets are unknown."""
        if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
                or image.dtype != np.uint8 or "pindle_name" not in self.templates):
            return None
        spec, template = self.templates["pindle_name"]
        x, y, w, h = spec["roi"]
        def glyphs(frame):
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            return (gray > 140).astype(np.uint8) * 255
        scores = cv2.matchTemplate(glyphs(image[y:y+h, x:x+w]), glyphs(template), cv2.TM_CCOEFF_NORMED)
        _, score, _, offset = cv2.minMaxLoc(scores)
        if not math.isfinite(score) or score < spec["threshold"]:
            return None
        left, top = x + offset[0], y + offset[1]
        # Calibrated 92x23 HUD, above/below glyphs so text cannot add red health.
        bar = image[top:top+23, left:left+92]
        samples = bar[[1, 2, 21, 22]].astype(float)
        red = (samples[:, :, 2] > 70) & (samples[:, :, 2] > samples[:, :, 1] * 1.6) & (samples[:, :, 2] > samples[:, :, 0] * 1.6)
        filled = red.mean(axis=0) >= .75
        # Fill must begin at the known left edge; isolated red pixels are not HP.
        gap = np.flatnonzero(~filled)
        width = int(gap[0]) if gap.size else 92
        return {"name": "暴躁外皮", "name_score": float(score), "health": width / 92,
                "bar": (left, top, 92, 23)}

    def equipment_restored(self, image):
        # Check occupied slots, not the artwork of a particular loadout. The
        # references contain only the game's EMPTY slot silhouettes. Weapon banks
        # stay excluded so switching to/from CTA does not look like a lost corpse.
        if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
                or not self.visible("inventory_open", image)):
            return False
        for slot in ("helm", "armor", "gloves", "boots"):
            entry = self.templates.get("recovery_empty_" + slot)
            if entry is None:
                return False  # Missing empty-slot calibration is not equipment evidence.
            spec, empty = entry
            x, y, w, h = spec["roi"]
            region = image[y:y+h, x:x+w]
            if region.shape != empty.shape:
                return False
            value = region.max(axis=2).astype(np.int16)
            background = empty.max(axis=2).astype(np.int16)
            # An empty/dark/corrupt crop cannot prove recovery merely because it
            # differs from the reference. Require visible, non-flat foreground.
            # 4% is below the sparsest tested item (old dark armor: over 14%).
            foreground = (value >= 45) & (value - background >= 20)
            if float(foreground.mean()) < 0.04 or float(value.std()) < 8:
                return False
        return True

    def inventory(self, image):
        if not (self.visible("inventory_open", image) or self.visible("stash_open", image)):
            return None
        reading = self.sensors["inventory"].read(image, {"inventory_open"})
        if reading is None:
            return None
        # In-game auto placement cannot reserve an empty cell. Refuse an empty
        # user-locked cell instead of silently letting a pickup fill it.
        if set(reading.empty_cells) & set(self.policy.extra_locked_cells):
            return None
        return reading

    def belt_frame_metrics(self, image):
        """Validate all four belt rows using frame pixels, never potion contents.

        The historical 7px header includes bottle/glow pixels and can reject an
        expanded belt after the potion layout changes. Reuse the existing full
        grid calibration, mask only the horizontal rails, and keep both a strict
        correlation floor and the calibrated absolute-error limit.
        """
        if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
                or image.dtype != np.uint8):
            return None
        sensor = self.sensors["belt"]
        spec = sensor.spec
        x, y, width, height = spec.grid
        region = image[y:y + height, x:x + width]
        reference = sensor.reference
        mask = np.zeros((height, width), np.uint8)
        for row in range(spec.rows):
            edge = int(row * height / spec.rows)
            mask[edge:edge + 2, :] = 255
        mask[-2:, :] = 255
        score = float(cv2.minMaxLoc(cv2.matchTemplate(
            region, reference, cv2.TM_CCOEFF_NORMED, mask=mask))[1])
        error = float(np.abs(region.astype(np.int16) - reference.astype(np.int16))[mask > 0].mean())
        threshold = max(.97, self.data["templates"]["belt_expanded"]["threshold"])
        return {"score": score, "threshold": threshold, "mean_error": error,
                "max_mean_error": spec.max_mean_error,
                "visible": bool(math.isfinite(score) and score >= threshold
                                and error <= spec.max_mean_error)}

    def belt(self, image):
        metrics = self.belt_frame_metrics(image)
        if metrics is None or not metrics["visible"]:
            return None
        return self.sensors["belt"].read(image, {"belt_expanded"})

    def gold(self, image):
        if not (self.visible("inventory_open", image) or self.visible("stash_open", image)):
            return None
        # Match the complete calibrated field, including blank trailing space.
        # A glyph-only match could mistake a zero within a nonzero balance.
        if any(self.visible(name, image) for name in ("on_hand_zero_gold", "on_hand_zero_gold_recovery")):
            return 0
        x, y, w, h = self.data["sensors"]["gold"]["on_hand"]
        crop = image[y : y + h, x : x + w]
        value = self.ocr.number(crop, maximum=10000000)
        if value is not None:
            return value
        value = self.native_reader.number(crop)
        if value is not None:
            return value if value <= 10000000 else None
        # A single digit followed by the field's blank space can defeat both
        # readers. Retry the same glyphs with tight margins, never a lower
        # confidence threshold or an assumed-zero balance.
        bright = cv2.inRange(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 140, 255)
        points = cv2.findNonZero(bright)
        if points is None:
            return None
        left, top, width, height = cv2.boundingRect(points)
        tight = crop[max(0, top - 2):min(h, top + height + 2),
                     max(0, left - 2):min(w, left + width + 2)]
        tight = cv2.copyMakeBorder(tight, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        value = self.ocr.number(tight, maximum=10000000)
        native = self.native_reader.number(tight)
        return value if value is not None and value == native else None


class MercPresence:
    """Debounce portrait disappearance only across continuously active game frames."""

    def __init__(self, grace=0.8):
        self.grace = grace
        self.missing_since = None

    def dead(self, *, visible, active, now):
        if not active or visible:
            self.missing_since = None
            return False
        if self.missing_since is None:
            self.missing_since = now
        return now - self.missing_since >= self.grace
