"""Offline OCR only. No HTTP, model calls, fuzzy loot names or shell commands."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .inventory import LootKind
from .model import Unsafe
from .sensors import rectangle


def normalize(text):
    return re.sub(r"\s+", "", re.sub(r"ÿc.", "", text))


@dataclass(frozen=True)
class CatalogItem:
    key: str
    name: str
    kind: str

    @property
    def width(self):
        return EQUIPMENT_SIZES.get(self.key, (1, 1))[0]

    @property
    def height(self):
        return EQUIPMENT_SIZES.get(self.key, (1, 1))[1]


EQUIPMENT_SIZES = {"7wa": (2, 3), "ci3": (2, 2)}

# The local catalog supplies exact labels, but cannot broaden the pickup allowlist.
_ALLOWED_ITEMS = {
    "rvl": ("大紫", LootKind.FULL_REJUV),
    "7wa": ("狂战斧", LootKind.UNIQUE_EQUIPMENT),
    "ci3": ("权冠", LootKind.UNIQUE_EQUIPMENT),
    "gzv": ("无瑕的紫宝石", LootKind.FLAWLESS_GEM),
    "gly": ("无瑕的黄宝石", LootKind.FLAWLESS_GEM),
    "glb": ("无瑕的蓝宝石", LootKind.FLAWLESS_GEM),
    "glg": ("无瑕的绿宝石", LootKind.FLAWLESS_GEM),
    "glr": ("无瑕的红宝石", LootKind.FLAWLESS_GEM),
    "glw": ("无瑕的钻石", LootKind.FLAWLESS_GEM),
    "skl": ("无瑕疵的头骨宝石", LootKind.FLAWLESS_GEM),
}
_ALLOWED_ITEMS.update(
    {
        f"r{n:02d}": (f"{name}符文#{n:02d}", LootKind.RUNE)
        for n, name in enumerate(
            "艾尔 艾德 提尔 奈夫 艾斯 伊司 塔尔 拉尔 欧特 图尔 安姆 索尔 沙伊 多尔 海尔 "
            "艾欧 卢姆 科 法尔 兰姆 普尔 乌姆 玛尔 伊司特 古尔 伐克斯 欧姆 罗 瑟 贝 扎哈 查姆 佐德".split(),
            1,
        )
    }
)


class ItemCatalog:
    def __init__(self, items):
        self.items = tuple(items)
        keys = set()
        for item in self.items:
            if (
                not isinstance(item, CatalogItem)
                or item.key in keys
                or _ALLOWED_ITEMS.get(item.key) != (item.name, item.kind)
            ):
                raise ValueError("invalid or duplicate item catalog entry")
            keys.add(item.key)
        self.names = {normalize(i.name): i for i in self.items}
        if not self.items or len(self.names) != len(self.items):
            raise ValueError("empty or ambiguous item catalog names")

    @classmethod
    def load(cls, path):
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if (
            not isinstance(raw, dict)
            or raw.keys() != {"version", "locale", "items"}
            or type(raw["version"]) is not int
            or raw["version"] != 1
            or raw["locale"] != "zhCN-Will"
            or not isinstance(raw["items"], list)
        ):
            raise ValueError("invalid local item catalog")
        items = []
        for item in raw["items"]:
            if (
                not isinstance(item, dict)
                or item.keys() != {"key", "name", "kind"}
                or not all(isinstance(v, str) and v for v in item.values())
            ):
                raise ValueError("invalid item catalog entry")
            items.append(CatalogItem(**item))
        return cls(items)

    def classify(self, text, *, quality=None):
        if not isinstance(text, str) or any(c in text for c in "\r\n\x00"):
            return None
        name = normalize(text)
        item = self.names.get(name)
        if item is not None:
            # Text-only callers must never broaden this into all qualities.
            if item.kind == LootKind.UNIQUE_EQUIPMENT and quality != "unique":
                return None
            return item
        if re.fullmatch(r"[1-9][0-9]{0,7}金币", name):
            return CatalogItem("gold", name, LootKind.GOLD)
        return None


@dataclass(frozen=True)
class OCRLine:
    text: str
    confidence: float
    box: tuple[int, int, int, int]

    @property
    def point(self):
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


def parse_tsv(text, *, min_confidence=90):
    groups = {}
    try:
        if (
            isinstance(min_confidence, bool)
            or not math.isfinite(min_confidence)
            or not 0 <= min_confidence <= 100
        ):
            return []
        reader = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
        fields = (
            "level page_num block_num par_num line_num word_num left top width height conf text"
        )
        if reader.fieldnames != fields.split():
            return []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                return []
            if row["level"] != "5" or not row.get("text", "").strip():
                continue
            # Check every word: min([96, NaN]) alone can hide unknown confidence.
            confidence = float(row["conf"])
            box = tuple(int(row[n]) for n in ("left", "top", "width", "height"))
            if not math.isfinite(confidence) or not 0 <= confidence <= 100:
                return []
            if min(box[:2]) < 0 or min(box[2:]) <= 0:
                return []
            key = tuple(int(row[n]) for n in ("page_num", "block_num", "par_num", "line_num"))
            if min(key) < 1 or int(row["word_num"]) < 1:
                return []
            groups.setdefault(key, []).append((row["text"].strip(), confidence, box))
        lines = []
        for rows in groups.values():
            confidence = min(row[1] for row in rows)
            if confidence < min_confidence:
                continue
            x = min(row[2][0] for row in rows)
            y = min(row[2][1] for row in rows)
            right = max(row[2][0] + row[2][2] for row in rows)
            bottom = max(row[2][1] + row[2][3] for row in rows)
            lines.append(
                OCRLine("".join(row[0] for row in rows), confidence, (x, y, right - x, bottom - y))
            )
        return lines
    except (ValueError, KeyError, TypeError, csv.Error):
        return []


class OfflineOCR:
    def __init__(self, *, executable=None, tessdata=None, timeout=3):
        found = (
            executable
            or shutil.which("tesseract")
            or str(
                Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                / "Tesseract-OCR/tesseract.exe"
            )
        )
        self.executable = Path(found)
        self.tessdata = Path(tessdata) if tessdata else None
        self.timeout = timeout

    def _run(self, image, *, language="eng", psm=7, digits=False):
        if (
            self.executable.name.lower() not in {"tesseract", "tesseract.exe"}
            or not self.executable.is_file()
        ):
            raise Unsafe("offline_tesseract_missing")
        with TemporaryDirectory(prefix="d2rbot-ocr-") as directory:
            path = Path(directory) / "image.png"
            ok, encoded = cv2.imencode(".png", image)
            if not ok:
                raise Unsafe("ocr_image_encoding_failed")
            encoded.tofile(path)
            args = [str(self.executable), str(path), "stdout", "-l", language, "--psm", str(psm)]
            if self.tessdata:
                args += ["--tessdata-dir", str(self.tessdata)]
            if digits:
                args += ["-c", "tessedit_char_whitelist=0123456789"]
            args += ["-c", "tessedit_create_tsv=1"]
            try:
                result = subprocess.run(
                    args,
                    capture_output=True,
                    timeout=self.timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.TimeoutExpired):
                raise Unsafe("offline_ocr_failed_or_timed_out") from None
            if result.returncode != 0:
                raise Unsafe("offline_ocr_failed")
            try:
                return result.stdout.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                raise Unsafe("offline_ocr_invalid_output") from None

    @staticmethod
    def prepare(image, *, binary=False):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        if binary:
            gray = cv2.threshold(gray, 120, 255, cv2.THRESH_BINARY)[1]
        return cv2.copyMakeBorder(255 - gray, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)

    def _text(self, image, *, binary=False):
        lines = parse_tsv(
            self._run(self.prepare(image, binary=binary), digits=True), min_confidence=80
        )
        return "".join(line.text for line in lines)

    def number(self, image, *, maximum=100000000):
        if image is None or image.ndim != 3 or not image.size:
            return None
        a = self._text(image, binary=False)
        b = self._text(image, binary=True)
        if a != b or not re.fullmatch(r"0|[1-9][0-9]{0,8}", a):
            return None
        value = int(a)
        return value if value <= maximum else None

    def labels(self, image, roi, catalog, *, min_confidence=90, include_boxes=False):
        """Return exact matches; optionally append each label's client-coordinate box."""
        try:
            x, y, w, h = rectangle(roi)
            if (
                isinstance(min_confidence, bool)
                or not math.isfinite(min_confidence)
                or not 90 <= min_confidence <= 100
                or not isinstance(image, np.ndarray)
                or image.shape != (720, 1280, 3)
                or image.dtype != np.uint8
                or not isinstance(catalog, ItemCatalog)
            ):
                return []
        except (ValueError, TypeError):
            return []
        region = image[y : y + h, x : x + w]
        lines = parse_tsv(
            self._run(self.prepare(region), language="chi_sim+eng", psm=11),
            min_confidence=min_confidence,
        )
        result = []
        for line in lines:
            item = catalog.classify(line.text)
            if item is None:
                continue
            left, top, width, height = line.box
            # Reject border/cropped text, not just a center that happens to be in bounds.
            if left < 12 or top < 12 or left + width > 12 + w * 4 or top + height > 12 + h * 4:
                continue
            point = (x + round((left + width / 2 - 12) / 4), y + round((top + height / 2 - 12) / 4))
            if x <= point[0] < x + w and y <= point[1] < y + h:
                match = (item, point, line.confidence)
                if include_boxes:
                    bx = x + math.floor((left - 12) / 4)
                    by = y + math.floor((top - 12) / 4)
                    right = x + math.ceil((left + width - 12) / 4)
                    bottom = y + math.ceil((top + height - 12) / 4)
                    match += ((bx, by, right - bx, bottom - by),)
                result.append(match)
        return result
