"""Explicit field-waypoint calibration. Importing this module cannot send input."""
import json
import math
from pathlib import Path

import cv2
import numpy as np
from cn_runtime import profile_root


class WaypointCalibration:
    def __init__(self, base=None):
        self.base = Path(base) if base is not None else profile_root()
        self.template = None

    def load(self):
        path = self.base / "trav-waypoint.json"
        if not path.exists():
            raise ValueError("K3C返程传送点尚未校准；保留KP可用，需实机补充模板后才能启动K3C")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if (not isinstance(data, dict)
                    or data.keys() != {"version", "template", "threshold", "search_roi", "click_offset"}
                    or type(data["version"]) is not int or data["version"] != 1
                    or type(data["threshold"]) not in (float, int)
                    or not math.isfinite(data["threshold"]) or not .90 <= data["threshold"] <= 1):
                raise ValueError("invalid schema/threshold")
            target = (self.base / data["template"]).resolve()
            target.relative_to(self.base.resolve())
            template = cv2.imdecode(np.fromfile(target, dtype=np.uint8), cv2.IMREAD_COLOR)
            if template is None or min(template.shape[:2]) < 16 or max(template.shape[:2]) > 360 or float(template.std(axis=(0, 1)).max()) < 5:
                raise ValueError("invalid waypoint template")
            roi, offset = data["search_roi"], data["click_offset"]
            if (not isinstance(roi, list) or len(roi) != 4 or any(type(n) is not int for n in roi)
                    or not 0 <= roi[0] < roi[0] + roi[2] <= 1280
                    or not 0 <= roi[1] < roi[1] + roi[3] <= 620
                    or roi[2] < template.shape[1] or roi[3] < template.shape[0]
                    or not isinstance(offset, list) or len(offset) != 2 or any(type(n) is not int for n in offset)
                    or abs(offset[0]) >= template.shape[1] / 2 or abs(offset[1]) >= template.shape[0] / 2):
                raise ValueError("invalid waypoint geometry")
            self.template, self.roi, self.offset, self.threshold = template, roi, offset, data["threshold"]
            return self
        except (ValueError, KeyError, TypeError, OSError, cv2.error) as exc:
            raise ValueError("K3C传送点校准无效，未使用猜测坐标：" + str(path)) from exc

    def locate(self, frame):
        if (self.template is None or not isinstance(frame, np.ndarray)
                or frame.shape != (720, 1280, 3) or frame.dtype != np.uint8):
            return None
        x, y, w, h = self.roi
        scores = cv2.matchTemplate(frame[y:y+h, x:x+w], self.template, cv2.TM_CCOEFF_NORMED)
        _, score, _, position = cv2.minMaxLoc(scores)
        if not math.isfinite(score) or score < self.threshold:
            return None
        px, py = position
        th, tw = self.template.shape[:2]
        # Two distinct pads/false positives are ambiguous, never a click target.
        remaining = scores.copy()
        remaining[max(0, py-th+1):py+th, max(0, px-tw+1):px+tw] = -1
        if cv2.minMaxLoc(remaining)[1] >= self.threshold:
            return None
        return (x + px + tw // 2 + self.offset[0], y + py + th // 2 + self.offset[1])
