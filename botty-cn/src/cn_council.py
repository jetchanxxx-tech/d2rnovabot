"""World-only building registration for the CN Council's two combat nodes.

This is geometric evidence, not a relaxed pixel-template confidence score.
No HUD features, monster targeting, input calls, or last-known-position fallback.
"""
import json
import math
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
import cn_runtime


@dataclass(frozen=True)
class CouncilMatch:
    point: tuple[float, float]
    reference: str
    inliers: int
    ratio: float
    median_error: float


class CouncilLocator:
    def __init__(self):
        self._sift = cv2.SIFT_create(nfeatures=5000)
        self._clahe = cv2.createCLAHE(2, (8, 8))
        self._matcher = cv2.BFMatcher(cv2.NORM_L2)
        self._references = []
        directory = cn_runtime.application_root() / "assets/cn_council"
        for name in ("outside", "inside", "outside_landing"):
            image = cv2.imread(str(directory / (name + ".png")), cv2.IMREAD_UNCHANGED)
            if image is None or image.shape != (720, 1280, 4):
                raise RuntimeError("cn_council_reference_invalid:" + name)
            points = json.loads((directory / (name + ".json")).read_text())["nodes"]
            nodes = np.float32([points["227"], points["230"]])
            keypoints, descriptors = self._sift.detectAndCompute(self._gray(image[:, :, :3]), image[:, :, 3])
            if descriptors is None or len(descriptors) < 20 or not np.isfinite(nodes).all():
                raise RuntimeError("cn_council_reference_features_invalid:" + name)
            self._references.append((name, keypoints, descriptors, nodes))
        self._world_mask = np.zeros((720, 1280), dtype=np.uint8)
        self._world_mask[35:570, 70:1210] = 255

    def _gray(self, image):
        return self._clahe.apply(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))

    @staticmethod
    def _geometry(source, target):
        matrix, mask = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC,
                                                 ransacReprojThreshold=3)
        if matrix is None or mask is None or not np.isfinite(matrix).all():
            return None
        inside = mask.ravel().astype(bool)
        count = int(inside.sum())
        ratio = count / len(source)
        if count < 20 or ratio < .50:
            return None
        scale = math.hypot(matrix[0, 0], matrix[1, 0])
        angle = abs(math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])))
        # Live Perspective=1 chamber frames measure 1.052x world scaling.
        if not .94 <= scale <= 1.06 or angle > 2.5:
            return None
        # Reject a single repeated edge even if it has many SIFT keypoints.
        supported = source[inside]
        span = np.ptp(supported, axis=0)
        if span[0] < 180 or span[1] < 100 or cv2.contourArea(cv2.convexHull(supported)) < 8000:
            return None
        predicted = cv2.transform(supported[None], matrix)[0]
        errors = np.linalg.norm(predicted - target[inside], axis=1)
        median = float(np.median(errors))
        if median > 1.8 or float(np.percentile(errors, 95)) > 3:
            return None
        return matrix, count, ratio, median

    def locate(self, image, node):
        if node not in (227, 230) or image is None or image.shape != (720, 1280, 3):
            return None
        keypoints, descriptors = self._sift.detectAndCompute(self._gray(image), self._world_mask)
        if descriptors is None or len(descriptors) < 20:
            return None
        candidates = []
        for name, reference_keys, reference_descriptors, nodes in self._references:
            pairs = self._matcher.knnMatch(reference_descriptors, descriptors, k=2)
            good = [a for a, b in pairs if a.distance < .70 * b.distance]
            # Multiple source features must not claim the same target feature.
            unique = {}
            for match in sorted(good, key=lambda m: m.distance):
                unique.setdefault(match.trainIdx, match)
            good = list(unique.values())
            if len(good) < 20:
                continue
            source = np.float32([reference_keys[m.queryIdx].pt for m in good])
            target = np.float32([keypoints[m.trainIdx].pt for m in good])
            geometry = self._geometry(source, target)
            if geometry is None:
                continue
            matrix, count, ratio, error = geometry
            positions = cv2.transform(nodes[None], matrix)[0]
            candidates.append((positions, name, count, ratio, error))
        if not candidates:
            return None
        # Every registering view must agree, including when more than two exist.
        for index, candidate in enumerate(candidates):
            if any(np.linalg.norm(candidate[0] - other[0], axis=1).max() > 30
                   for other in candidates[index + 1:]):
                return None
        positions, name, count, ratio, error = max(candidates, key=lambda c: c[2])
        point = tuple(float(v) for v in positions[0 if node == 227 else 1])
        return CouncilMatch(point, name, count, ratio, error)


@lru_cache(maxsize=1)
def council_locator():
    # Cache reference descriptors; never cache a live frame's location.
    return CouncilLocator()
