"""Fail-closed character identity proof, independent of desktop interaction."""
import re
import math
import unicodedata

import numpy as np


def first_entry_name(frame, region, list_roi, name_roi):
    if (not isinstance(frame, np.ndarray) or frame.shape != (720, 1280, 3)
            or frame.dtype != np.uint8 or len(region) != 4):
        raise RuntimeError("cn_character_first_entry_unproven")
    x, y, w, h = region
    lx, ly, lw, lh = list_roi
    nx, ny, nw, nh = name_roi
    if (abs(x-lx) > 12 or not 0 <= y-ly <= 12 or h < ny+nh or w < nx+nw
            or x+w > lx+lw+12 or y+h > ly+lh
            or min(nx, ny) < 0 or min(nw, nh) <= 0):
        raise RuntimeError("cn_character_first_entry_unproven")
    crop = frame[y+ny:y+ny+nh, x+nx:x+nx+nw]
    if crop.shape != (nh, nw, 3):
        raise RuntimeError("cn_character_first_entry_crop_invalid")
    return crop.copy()


class CharacterLock:
    def __init__(self):
        self.name = None
        self.reference = None

    @property
    def locked(self):
        return self.name is not None and self.reference is not None

    @staticmethod
    def _name(value):
        if not isinstance(value, str):
            raise RuntimeError("cn_character_name_unverified")
        value = unicodedata.normalize("NFC", value.strip())
        if not re.fullmatch(r"[\w-]{1,32}", value):
            raise RuntimeError("cn_character_name_unverified")
        return value

    @staticmethod
    def _glyphs(image):
        if (not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[2] != 3
                or image.dtype != np.uint8 or min(image.shape[:2]) < 8):
            raise RuntimeError("cn_character_name_image_invalid")
        glyphs = image.max(axis=2) >= 120
        count = int(glyphs.sum())
        if count < 12 or count > glyphs.size * .75:
            raise RuntimeError("cn_character_name_image_blank")
        return glyphs

    @staticmethod
    def _same(a, b):
        return a.shape == b.shape and np.logical_and(a, b).sum() / np.logical_or(a, b).sum() >= .98

    def accept(self, first, second, first_name, second_name, *, online=True):
        if online is not True:
            raise RuntimeError("online_character_required")
        name = self._name(first_name)
        if name != self._name(second_name):
            raise RuntimeError("cn_character_name_unverified")
        a, b = self._glyphs(first), self._glyphs(second)
        if not self._same(a, b):
            raise RuntimeError("cn_character_name_image_unstable")
        if self.locked:
            if name != self.name or not self._same(self.reference, b):
                raise RuntimeError("cn_character_identity_changed")
        else:
            self.name, self.reference = name, b.copy()
        return True


def decoded_name(rows):
    if not rows or len(rows) != 1 or len(rows[0]) != 2:
        return ""
    text, score = rows[0]
    if (not isinstance(text, str) or not text or not isinstance(score, (int, float))
            or not math.isfinite(score) or not .98 <= score <= 1):
        return ""
    try:
        return CharacterLock._name(text)
    except RuntimeError:
        return ""
