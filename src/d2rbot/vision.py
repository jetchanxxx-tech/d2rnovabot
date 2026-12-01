from __future__ import annotations

import cv2
import numpy as np

from .config import MeterSpec, Profile
from .model import Evidence, Observation, WindowInfo
from .sensors import GridSensor, GridSpec


def read_image(path):
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("cannot decode template/image")
    return image


def write_image(path, image):
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("cannot encode screenshot")
    encoded.tofile(path)


def crop(image, roi):
    x, y, w, h = roi
    if image.ndim != 3 or image.shape[2] != 3 or image.shape[0] < y + h or image.shape[1] < x + w:
        raise ValueError("image does not cover the configured ROI")
    return image[y : y + h, x : x + w]


def read_meter(image: np.ndarray, spec: MeterSpec) -> float | None:
    try:
        region = crop(image, spec.roi)
    except ValueError:
        return None
    if spec.color_space == "hsv":
        region = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    elif spec.color_space != "bgr":
        return None

    def mask(low, high):
        if spec.color_space == "hsv" and low[0] > high[0]:
            lower = cv2.inRange(region, np.array((0, *low[1:])), np.array(high))
            upper = cv2.inRange(region, np.array(low), np.array((179, *high[1:])))
            return (lower | upper) > 0
        return cv2.inRange(region, np.array(low), np.array(high)) > 0

    filled = mask(spec.fill_bgr_min, spec.fill_bgr_max)
    empty = mask(spec.empty_bgr_min, spec.empty_bgr_max)
    if np.any(filled & empty) or float((filled | empty).mean()) < spec.min_coverage:
        return None
    fraction = float(filled.mean())
    result = (fraction - spec.empty_fraction) / (spec.full_fraction - spec.empty_fraction)
    if result < -0.05 or result > 1.05:
        return None
    return float(np.clip(result, 0, 1))


class Vision:
    def __init__(self, profile: Profile, *, sensor_base=None):
        self.profile = profile
        self.grids = {
            name: GridSensor(GridSpec.from_dict(profile.sensors[name], sensor_base or profile.base))
            for name in ("inventory", "belt")
            if name in profile.sensors
        }
        self.images = {}
        for name, spec in profile.templates.items():
            image = read_image(spec.file)
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if min(gray.shape) < 5 or gray.std() < 3:
                raise ValueError(f"flat or too-small template: {name}")
            if gray.shape[1] > spec.roi[2] or gray.shape[0] > spec.roi[3]:
                raise ValueError(f"template exceeds search ROI: {name}")
            self.images[name] = gray

    def inspect(self, image: np.ndarray, timestamp: float, window: WindowInfo) -> Observation:
        if image.shape != (720, 1280, 3):
            raise ValueError("frame must be a 1280x720 BGR client screenshot")
        evidence = {}
        for name, template in self.images.items():
            spec = self.profile.templates[name]
            region = cv2.cvtColor(crop(image, spec.roi), cv2.COLOR_BGR2GRAY)
            scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, point = cv2.minMaxLoc(scores)
            if not np.isfinite(score) or score < spec.threshold:
                continue
            px, py = point
            h, w = template.shape
            # Remove the same overlapping peak; any second distinct match is ambiguous.
            remaining = scores.copy()
            remaining[max(0, py - h + 1) : py + h, max(0, px - w + 1) : px + w] = -1
            if remaining.size and np.max(remaining) >= spec.threshold:
                continue
            evidence[name] = Evidence(
                float(score), (spec.roi[0] + px + w // 2, spec.roi[1] + py + h // 2)
            )
        vitals = {name: read_meter(image, spec) for name, spec in self.profile.meters.items()}
        capacities = {name: sensor.read(image, evidence) for name, sensor in self.grids.items()}
        return Observation(
            timestamp,
            window,
            evidence,
            vitals.get("health"),
            vitals.get("mana"),
            vitals.get("merc_health"),
            image,
            inventory_free=capacities["inventory"].free
            if capacities.get("inventory") is not None
            else None,
            belt_free=capacities["belt"].free if capacities.get("belt") is not None else None,
        )
