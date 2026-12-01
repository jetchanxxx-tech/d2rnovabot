from pathlib import Path

import numpy as np
import pytest

from d2rbot.sensors import GridSensor, GridSpec, validate_sensors
from d2rbot.vision import read_image

BASE = Path(__file__).resolve().parents[1] / "tests/fixtures/calibration"


def inventory_spec():
    return {
        "scene": "inventory_open",
        "grid": [845, 367, 328, 132],
        "columns": 10,
        "rows": 4,
        "usable_columns": 8,
        "reference": "references/inventory-grid.png",
        "empty_cells": [[c, r] for r in range(4) for c in range(8)],
        "mode": "per_cell",
        "max_mean_error": 8.0,
        "inset": 4,
    }


def belt_spec():
    return {
        "scene": "belt_expanded",
        "grid": [724, 563, 162, 152],
        "columns": 4,
        "rows": 4,
        "usable_columns": 4,
        "reference": "references/belt-grid.png",
        "empty_cells": [[2, 0], [3, 0], [3, 1], [3, 2]],
        "mode": "prototype",
        "max_mean_error": 8.0,
        "inset": 5,
    }


@pytest.mark.parametrize("factory,expected", [(inventory_spec, 32), (belt_spec, 4)])
def test_real_calibration_pixels_count_confirmed_empty_cells(factory, expected):
    spec = GridSpec.from_dict(factory(), BASE)
    sensor = GridSensor(spec)
    frame = np.zeros((720, 1280, 3), np.uint8)
    x, y, w, h = spec.grid
    frame[y : y + h, x : x + w] = read_image(spec.reference)
    result = sensor.read(frame, {spec.scene})
    assert result.free == expected
    assert sensor.read(frame, set()) is None


def test_inventory_sensor_never_counts_the_protected_right_two_columns():
    sensor = GridSensor(GridSpec.from_dict(inventory_spec(), BASE))
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[367:499, 845:1173] = read_image(sensor.spec.reference)
    frame[370:395, 848:874] = 255  # occupied/occluded first slot must not be called empty
    result = sensor.read(frame, {"inventory_open"})
    assert result.free == 31
    assert all(c < 8 for c, r in result.empty_cells)


@pytest.mark.parametrize(
    "change",
    [
        {"reference": "../escape.png"},
        {"unknown": 1},
        {"empty_cells": [[8, 0]]},
        {"max_mean_error": 90},
        {"grid": [0, 0, 2000, 100]},
    ],
)
def test_grid_calibration_rejects_unsafe_or_unknown_settings(change):
    raw = inventory_spec()
    raw.update(change)
    with pytest.raises(ValueError):
        GridSpec.from_dict(raw, BASE)


def test_profile_sensor_validation_is_strict():
    with pytest.raises(ValueError):
        validate_sensors({"inventory": {"typo": 1}}, BASE)
    with pytest.raises(ValueError):
        validate_sensors({"mystery": {}}, BASE)


def test_vision_exposes_capacity_only_on_a_confirmed_scene(tmp_path):
    from d2rbot.config import Profile, TemplateSpec
    from d2rbot.vision import Vision, write_image
    from tests.test_vision_protection import obs

    # Real pixels, independent scene template: an inventory grid alone is not scene evidence.
    im = np.zeros((720, 1280, 3), np.uint8)
    reference = read_image(BASE / "references/inventory-grid.png")
    im[367:499, 845:1173] = reference
    im[10:25, 10:25] = np.arange(675, dtype=np.uint8).reshape(15, 15, 3)
    write_image(tmp_path / "scene.png", im[10:25, 10:25])
    profile = Profile(
        False,
        {"inventory_open": TemplateSpec(tmp_path / "scene.png", (10, 10, 15, 15), 0.99)},
        {},
        {},
        sensors={"inventory": inventory_spec()},
    )
    vision = Vision(profile, sensor_base=BASE)
    found = vision.inspect(im, 0, obs().window)
    assert found.inventory_free == 32
    im[10:25, 10:25] = 0
    assert vision.inspect(im, 0, obs().window).inventory_free is None


def test_profile_rejects_unvalidated_sensor_dict(tmp_path):
    from d2rbot.config import Profile

    with pytest.raises(ValueError):
        Profile.from_dict(
            {
                "version": 1,
                "calibrated": False,
                "templates": {},
                "meters": {},
                "routes": {},
                "sensors": {"inventory": {"typo": 1}},
            },
            tmp_path,
        )


def test_unobscured_real_stash_pages_agree_on_all_thirty_two_free_cells():
    sensor = GridSensor(GridSpec.from_dict(inventory_spec(), BASE))
    for name in ["cal-stash-shared-stable.png", "cal-stash-gems.png", "cal-stash-runes.png"]:
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[367:499, 845:1173] = read_image(BASE / name)
        assert sensor.read(frame, {"inventory_open"}).free == 32, name
