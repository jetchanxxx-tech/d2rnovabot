from pathlib import Path

import pytest

from d2rbot.config import MeterSpec, Profile
from d2rbot.vision import read_image, read_meter

FIXTURE = Path(__file__).parent / "fixtures/calibration/vitals-full.png"


def specs():
    return {
        "health": MeterSpec(
            (302, 608, 6, 105),
            (170, 80, 25),
            (15, 255, 255),
            (0, 0, 0),
            (179, 79, 255),
            0.85,
            0,
            0.98,
            color_space="hsv",
        ),
        "mana": MeterSpec(
            (966, 608, 6, 105),
            (90, 80, 25),
            (135, 255, 255),
            (0, 0, 0),
            (179, 79, 255),
            0.85,
            0,
            0.99,
            color_space="hsv",
        ),
        "merc_health": MeterSpec(
            (16, 14, 39, 5),
            (35, 100, 50),
            (85, 255, 255),
            (0, 0, 0),
            (179, 99, 255),
            0.85,
            0,
            1,
            color_space="hsv",
        ),
    }


def test_real_full_orbs_and_merc_read_close_to_one():
    image = read_image(FIXTURE)
    for name, spec in specs().items():
        assert read_meter(image, spec) == pytest.approx(1, abs=0.03), name


@pytest.mark.parametrize("fraction", [0.08, 0.15, 0.2, 0.3, 0.5, 0.75])
def test_hsv_orb_percentage_tracks_surface_height_not_glare_brightness(fraction):
    for name in ("health", "mana"):
        spec = specs()[name]
        image = read_image(FIXTURE)
        x, y, w, h = spec.roi
        image[y : y + round(h * (1 - fraction)), x : x + w] = [15, 15, 15]
        assert read_meter(image, spec) == pytest.approx(fraction, abs=0.025), name


def test_poison_or_wrong_colored_orb_is_unknown_not_healthy():
    image = read_image(FIXTURE)
    spec = specs()["health"]
    x, y, w, h = spec.roi
    image[y : y + h, x : x + w] = [0, 200, 0]
    assert read_meter(image, spec) is None


def test_profile_supports_hue_wrap_but_rejects_unknown_color_space(tmp_path):
    raw = {
        "version": 1,
        "calibrated": False,
        "templates": {},
        "routes": {},
        "meters": {
            "health": {
                "roi": [302, 608, 6, 105],
                "fill_bgr_min": [170, 80, 25],
                "fill_bgr_max": [15, 255, 255],
                "empty_bgr_min": [0, 0, 0],
                "empty_bgr_max": [179, 79, 255],
                "color_space": "hsv",
            }
        },
    }
    assert Profile.from_dict(raw, tmp_path).meters["health"].color_space == "hsv"
    raw["meters"]["health"]["color_space"] = "unknown"
    with pytest.raises(ValueError):
        Profile.from_dict(raw, tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [
        ("fill_bgr_min", [180, 80, 25]),
        ("fill_bgr_min", [170, 256, 25]),
        ("fill_bgr_max", [15, 70, 255]),
    ],
)
def test_profile_rejects_invalid_hsv_channels(tmp_path, field, value):
    raw = {
        "version": 1,
        "calibrated": False,
        "templates": {},
        "meters": {
            "health": {
                "roi": [302, 608, 6, 105],
                "fill_bgr_min": [170, 80, 25],
                "fill_bgr_max": [15, 255, 255],
                "empty_bgr_min": [0, 0, 0],
                "empty_bgr_max": [179, 79, 255],
                "color_space": "hsv",
            }
        },
    }
    raw["meters"]["health"][field] = value
    with pytest.raises(ValueError):
        Profile.from_dict(raw, tmp_path)


@pytest.mark.parametrize(
    "empty_low,empty_high",
    [
        ([175, 80, 25], [179, 255, 255]),
        ([0, 80, 25], [10, 255, 255]),
        ([178, 80, 25], [5, 255, 255]),
    ],
)
def test_profile_rejects_overlap_on_both_sides_of_wrapped_hue(tmp_path, empty_low, empty_high):
    raw = {
        "version": 1,
        "calibrated": False,
        "templates": {},
        "meters": {
            "health": {
                "roi": [302, 608, 6, 105],
                "fill_bgr_min": [170, 80, 25],
                "fill_bgr_max": [15, 255, 255],
                "empty_bgr_min": empty_low,
                "empty_bgr_max": empty_high,
                "color_space": "hsv",
            }
        },
    }
    with pytest.raises(ValueError, match="overlap"):
        Profile.from_dict(raw, tmp_path)
