"""Read-only failure evidence for client geometry and navigation templates."""
import json
import re
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from logger import Logger
import screen
import template_finder


def save_scene_diagnostic(stage, *, image=None, references=None, context=None,
                          output_dir=None, use_grayscale=False, threshold=.68):
    """Never act on the game or turn a diagnostic error into a successful route."""
    try:
        if not re.fullmatch(r"[a-z0-9-]+", stage):
            raise ValueError("invalid diagnostic stage")
        frame = screen.grab(force_new=True) if image is None else image
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.dtype != np.uint8:
            raise ValueError("invalid diagnostic frame")
        bank = template_finder.stored_templates()
        assets = {id(value): name for name, value in bank.items()}
        refs = references if references is not None else [
            name for name in bank if name.startswith("A5_TOWN_") and "__CN_" not in name
        ] + ["A5_RED_PORTAL"]
        rows = []
        for template in template_finder._process_template_refs(refs):
            match = template_finder._single_template_match(template, frame, use_grayscale=use_grayscale)
            limit = max(threshold, template.min_score)
            rows.append({"anchor": template.name, "asset": assets[id(template)],
                         "score": float(match.score), "threshold": limit,
                         "accepted": bool(match.valid and match.score >= limit),
                         "region": match.region})
        rows.sort(key=lambda row: row["score"], reverse=True)
        directory = Path(output_dir) if output_dir is not None else Path("log/screenshots/info")
        directory.mkdir(parents=True, exist_ok=True)
        stem = "cn-vision-" + stage + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        screenshot = (directory / (stem + ".png")).resolve()
        if not cv2.imwrite(str(screenshot), frame):
            raise OSError("diagnostic screenshot could not be saved")
        report = {"stage": stage, "client_shape": list(frame.shape),
                  "expected_client_size": [1280, 720],
                  "client_rect": {key: int(value) for key, value in screen.monitor_roi.items()},
                  "grayscale": use_grayscale, "scores": rows, "context": context or {},
                  "screenshot": str(screenshot), "input_sent": False}
        path = directory / (stem + ".json")
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        best = rows[0] if rows else None
        Logger.warning(f"CN vision diagnostic: {path}; best={best}")
        return path
    except Exception as error:
        Logger.warning(f"CN vision diagnostic could not be saved: {error}")
        return None
