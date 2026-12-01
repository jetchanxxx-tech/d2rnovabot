from __future__ import annotations

import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2

from .config import CALIBRATION_ROUTES, Config, Profile, box, load_profile
from .vision import Vision, crop, read_image, write_image


def read_raw(path: Path):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        Profile.from_dict(raw, path.resolve().parent)
        return raw
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise ValueError("invalid calibration profile") from None


def save_raw(path: Path, raw):
    Profile.from_dict(raw, path.resolve().parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as file:
        temp = Path(file.name)
        try:
            json.dump(raw, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def add_template(
    profile_path: Path,
    screenshot: Path,
    name: str,
    rect,
    search_roi,
    *,
    threshold=0.95,
    force=False,
):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name):
        raise ValueError("template name must use lowercase ASCII letters/digits/underscores")
    raw = read_raw(profile_path)
    rect, search_roi = box(rect), box(search_roi)
    x, y, w, h = rect
    sx, sy, sw, sh = search_roi
    if x < sx or y < sy or x + w > sx + sw or y + h > sy + sh:
        raise ValueError("template crop must be inside search ROI")
    target = profile_path.parent / "templates" / f"{name}.png"
    if not force and (name in raw["templates"] or target.exists()):
        raise ValueError("template already exists; pass --force to replace it")
    image = read_image(screenshot)
    if image.shape != (720, 1280, 3):
        raise ValueError("source must be a 1280x720 game-client screenshot")
    template = crop(image, rect)
    if min(template.shape[:2]) < 5 or cv2.cvtColor(template, cv2.COLOR_BGR2GRAY).std() < 3:
        raise ValueError("template is flat or too small; include a distinctive visual detail")
    raw["templates"][name] = {
        "file": f"templates/{name}.png",
        "roi": list(search_roi),
        "threshold": threshold,
    }
    raw["calibrated"] = False
    Profile.from_dict(raw, profile_path.resolve().parent)
    write_image(target, template)
    save_raw(profile_path, raw)


def add_meter(profile_path, name, spec):
    raw = read_raw(profile_path)
    raw["meters"][name] = spec
    raw["calibrated"] = False
    save_raw(profile_path, raw)


def add_route(profile_path, name, steps):
    if name not in CALIBRATION_ROUTES:
        raise ValueError("unsupported route name")
    raw = read_raw(profile_path)
    raw["routes"][name] = steps
    raw["calibrated"] = False
    save_raw(profile_path, raw)


def seal_profile(path: Path, cfg: Config):
    raw = read_raw(path)
    raw["calibrated"] = True
    profile = Profile.from_dict(raw, path.resolve().parent)
    issues = profile.live_issues(cfg)
    if issues:
        raise ValueError("cannot seal incomplete profile: " + "; ".join(issues))
    Vision(profile)  # Decode, size and distinctive-template checks too.
    save_raw(path, raw)
    return load_profile(path)
