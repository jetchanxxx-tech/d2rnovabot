import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "botty-cn/src"))
from cn_trav import WaypointCalibration


def fixture(base, **overrides):
    base.mkdir(exist_ok=True)
    template = np.random.default_rng(42).integers(0, 255, (36, 50, 3), dtype=np.uint8)
    cv2.imwrite(str(base / "wp.png"), template)
    data = {"version": 1, "template": "wp.png", "threshold": 0.94,
            "search_roi": [0, 0, 1280, 620], "click_offset": [0, 0]}
    data.update(overrides)
    (base / "trav-waypoint.json").write_text(json.dumps(data), encoding="utf-8")
    return template


def test_missing_calibration_refuses_without_writing(tmp_path):
    with pytest.raises(ValueError, match="尚未校准"):
        WaypointCalibration(tmp_path).load()
    assert list(tmp_path.iterdir()) == []


def test_locate_translated_waypoint_and_reject_wrong_frame(tmp_path):
    template = fixture(tmp_path)
    calibration = WaypointCalibration(tmp_path).load()
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[250:286, 400:450] = template
    assert calibration.locate(frame) == (425, 268)
    assert calibration.locate(np.zeros_like(frame)) is None
    assert calibration.locate(frame[:400]) is None


@pytest.mark.parametrize("overrides", [
    {"threshold": 0.8}, {"threshold": float("nan")}, {"version": True},
    {"template": "../outside.png"}, {"search_roi": [0, 0, 1280, 720]},
    {"click_offset": [1000, 0]}, {"search_roi": [-1, 0, 1280, 620]},
])
def test_unsafe_calibration_rejected(tmp_path, overrides):
    fixture(tmp_path, **overrides)
    with pytest.raises(ValueError):
        WaypointCalibration(tmp_path).load()


def test_ambiguous_duplicate_waypoint_rejected(tmp_path):
    template = fixture(tmp_path)
    calibration = WaypointCalibration(tmp_path).load()
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[250:286, 400:450] = template
    frame[350:386, 600:650] = template
    assert calibration.locate(frame) is None


def test_colored_spatially_constant_template_is_rejected(tmp_path):
    fixture(tmp_path,search_roi=[300,200,20,20])
    template=np.full((20,20,3),(16,48,96),dtype=np.uint8)
    cv2.imwrite(str(tmp_path/"wp.png"),template)
    with pytest.raises(ValueError):
        WaypointCalibration(tmp_path).load()
