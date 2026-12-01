"""Register original A3 town landmarks when CN perspective changes their pixels."""
import math
from functools import lru_cache

import cv2
import numpy as np
import template_finder
import cn_runtime
from cn_council import CouncilLocator
from logger import Logger


@lru_cache(maxsize=1)
def _tools():
    return cv2.SIFT_create(nfeatures=4000), cv2.createCLAHE(2, (8, 8)), cv2.BFMatcher()


def _gray(image):
    return _tools()[1].apply(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))


@lru_cache(maxsize=64)
def _reference(key):
    template = template_finder.stored_templates()[key]
    keys, descriptors = _tools()[0].detectAndCompute(_gray(template.img_bgr), template.alpha_mask)
    return template, keys, descriptors


@lru_cache(maxsize=1)
def _portal_reference():
    path = cn_runtime.application_root() / 'assets/cn_a3/portal-arrival.png'
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None or image.shape != (720, 1280, 4):
        raise RuntimeError('cn_a3_portal_reference_invalid')
    return _tools()[0].detectAndCompute(_gray(image[:, :, :3]), image[:, :, 3])


def portal_arrived(image):
    """Recognize the town layout, not the blue portal shared with Travincal."""
    if image is None or image.shape != (720, 1280, 3):
        return False
    reference_keys, reference_descriptors = _portal_reference()
    mask = np.zeros(image.shape[:2], np.uint8)
    mask[40:570, 70:1210] = 255
    keys, descriptors = _tools()[0].detectAndCompute(_gray(image), mask)
    if reference_descriptors is None or descriptors is None or len(descriptors) < 20:
        return False
    pairs = _tools()[2].knnMatch(reference_descriptors, descriptors, k=2)
    unique = {}
    for pair in pairs:
        if len(pair) == 2 and pair[0].distance < .70 * pair[1].distance:
            match = pair[0]
            if match.trainIdx not in unique or match.distance < unique[match.trainIdx].distance:
                unique[match.trainIdx] = match
    good = list(unique.values())
    if len(good) < 20:
        return False
    source = np.float32([reference_keys[m.queryIdx].pt for m in good])
    target = np.float32([keys[m.trainIdx].pt for m in good])
    geometry = CouncilLocator._geometry(source, target)
    if geometry is None:
        return False
    _, count, ratio, error = geometry
    Logger.debug(f'CN A3 portal arrival: static town layout inliers={count}, '
                 f'ratio={ratio:.3f}, error={error:.3f}')
    return True


def locate_node(image, node):
    mask = np.zeros(image.shape[:2], np.uint8)
    mask[40:570, 70:1210] = 255
    keys, descriptors = _tools()[0].detectAndCompute(_gray(image), mask)
    if descriptors is None or len(descriptors) < 12:
        return None
    candidates = []
    for key, entry in template_finder.stored_templates().items():
        if entry.name not in node:
            continue
        template, reference_keys, reference_descriptors = _reference(key)
        if reference_descriptors is None:
            continue
        pairs = _tools()[2].knnMatch(reference_descriptors, descriptors, k=2)
        unique = {}
        for pair in pairs:
            if len(pair) == 2 and pair[0].distance < .70 * pair[1].distance:
                match = pair[0]
                if match.trainIdx not in unique or match.distance < unique[match.trainIdx].distance:
                    unique[match.trainIdx] = match
        good = list(unique.values())
        if len(good) < 12:
            continue
        source = np.float32([reference_keys[m.queryIdx].pt for m in good])
        target = np.float32([keys[m.trainIdx].pt for m in good])
        matrix, inside = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC,
                                                   ransacReprojThreshold=3)
        if matrix is None or inside is None or not np.isfinite(matrix).all():
            continue
        inside = inside.ravel().astype(bool)
        count = int(inside.sum())
        scale = math.hypot(matrix[0, 0], matrix[1, 0])
        angle = abs(math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])))
        if count < 12 or count / len(good) < .65 or not .90 <= scale <= 1.10 or angle > 3:
            continue
        span = np.ptp(source[inside], axis=0)
        if span[0] < 30 or span[1] < 20:
            continue
        h, w = template.img_bgr.shape[:2]
        dx, dy = node[entry.name]
        point = cv2.transform(np.float32([[[w / 2 + dx, h / 2 + dy]]]), matrix)[0, 0]
        candidates.append((count, key, tuple(float(v) for v in point)))
    if not candidates:
        return None
    best = max(candidates)
    if any(math.dist(best[2], other[2]) > 100 for other in candidates):
        return None
    Logger.debug(f"CN A3 original-node landmark={best[1]}, inliers={best[0]}, target={best[2]}")
    return best[2]
