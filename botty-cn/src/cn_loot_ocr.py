"""CPU-only Chinese ground-label OCR, with the existing exact pickup allowlist.

RapidOCR 1.4.4 ships its ONNX models in the wheel; no service/model API or
runtime model download is used. This replaces only label recognition.
"""

import math
import re

import cv2
import numpy as np

from d2rbot.inventory import LootKind
from d2rbot.ocr import normalize


class CNLabelReader:
    def __init__(self, catalog, engine=None, *, min_gold=0):
        if type(min_gold) is not int or min_gold < 0:
            raise ValueError("min_gold must be a nonnegative integer")
        self.min_gold = min_gold
        self.catalog = catalog
        self.aliases = {
            normalize(item.name.split("#")[0]): item
            for item in catalog.items
            if item.kind == LootKind.RUNE
        }
        full = next((item for item in catalog.items if item.key == "rvl"), None)
        if full is not None:
            self.aliases["全面复苏药水"] = full
            self.aliases["完全复苏药水"] = full
        if engine is None:
            from rapidocr_onnxruntime import RapidOCR

            engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        self.engine = engine

    def classify(self, text, *, quality=None):
        if not isinstance(text, str) or any(c in text for c in "\r\n\x00"):
            return None
        return self.catalog.classify(text, quality=quality) or self.aliases.get(normalize(text))

    def number(self, image):
        if image is None or image.ndim != 3 or not image.size:
            return None
        rows, _ = self.engine(
            cv2.resize(image, None, fx=3, fy=3), use_det=False, use_cls=False, use_rec=True
        )
        if not rows or len(rows) != 1:
            return None
        text, score = rows[0]
        if (
            not math.isfinite(score)
            or not 0.98 <= score <= 1
            or not re.fullmatch(r"0|[1-9][0-9]{0,7}", text)
        ):
            return None
        return int(text)

    @staticmethod
    def _unique_colour(image, points):
        # Same HSV gold range as upstream config/game.ini, distinct from rare
        # yellow. Require a dominant, distributed text colour, not one gold pixel.
        left, top = np.floor(points.min(axis=0)).astype(int)
        right, bottom = np.ceil(points.max(axis=0)).astype(int)
        crop = image[top:bottom, left:right]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        polygon = np.zeros(crop.shape[:2], np.uint8)
        cv2.fillConvexPoly(polygon, np.rint(points - (left, top)).astype(np.int32), 255)
        # Compare glyph cores at the same minimum V as upstream gold. Counting
        # dark anti-aliased outlines as non-gold rejected genuine gold text.
        bright = (hsv[:, :, 2] >= 140) & (polygon > 0)
        gold = (cv2.inRange(hsv, np.array((20, 75, 140)), np.array((26, 95, 230))) > 0) & bright
        count = int(gold.sum())
        covered_columns = np.flatnonzero(gold.any(axis=0))
        return (count >= 12 and count >= int(bright.sum()) * 0.75
                and len(covered_columns) >= 3
                and covered_columns[-1] - covered_columns[0] >= (right - left) * 0.6)

    def labels(self, image, roi, *, upscale=False):
        if (
            not isinstance(image, np.ndarray)
            or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8
        ):
            return []
        x, y, w, h = roi
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1280 or y + h > 720:
            return []
        crop = image[y : y + h, x : x + w]
        factor = 2 if upscale else 1
        if upscale:
            crop = cv2.resize(crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        rows, _ = self.engine(crop)
        result = []
        for box, text, score in rows or []:
            if not math.isfinite(score) or not 0.9 <= score <= 1:
                continue
            item = self.classify(text, quality="unique")
            if item is not None and item.kind == LootKind.GOLD and self.min_gold > 0:
                amount = re.fullmatch(r"([1-9][0-9]{0,8})金币", normalize(text))
                if amount is None or score < 0.98 or int(amount.group(1)) < self.min_gold:
                    continue
            points = np.asarray(box, dtype=float) / factor
            if item is None or points.shape != (4, 2) or not np.isfinite(points).all():
                continue
            left, top = points.min(axis=0)
            right, bottom = points.max(axis=0)
            if not (0 <= left < right < w and 0 <= top < bottom < h):
                continue
            if item.kind == LootKind.UNIQUE_EQUIPMENT and (
                score < 0.97 or not self._unique_colour(image, points + (x, y))
            ):
                continue
            point = (x + round((left + right) / 2), y + round((top + bottom) / 2))
            result.append((item, point, float(score) * 100))
        return result
