"""Exercise direct CN stash transfers; replace only game/OCR I/O."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from d2rbot.inventory import Footprint, InventoryPolicy
from d2rbot.model import Unsafe
from d2rbot.sensors import GridReading

ROOT = Path(__file__).resolve().parents[1]


class StashScene:
    def __init__(self, items, *, policy=None, blocked=False):
        self.policy = policy or InventoryPolicy()
        self.items = [set(item) for item in items]
        self.blocked = blocked
        self.keys = set()
        self.point = None
        self.clicks = []
        self.frames = []
        self.readings = {}
        self.visible = True
        self.page = "shared_stash_selected"
        self.seconds = 0

    def grab(self, **kwargs):
        image = np.zeros((720, 1280, 3), np.uint8)
        occupied = set().union(self.policy.locked_cells, *self.items)
        x, y, width, height = self.policy.grid
        for col, row in occupied:
            left, right = int(x + col * width / 10), int(x + (col + 1) * width / 10)
            top, bottom = int(y + row * height / 4), int(y + (row + 1) * height / 4)
            image[top:bottom, left:right] = 100
        self.frames.append(image)
        self.readings[id(image)] = GridReading(tuple(
            (c, r) for r in range(4)
            for c in range(10 - self.policy.locked_right_columns)
            if (c, r) not in occupied))
        return image

    def move(self, x, y):
        self.point = (x, y)

    def click(self, *, button):
        assert button == "left" and self.keys == {"ctrl"}
        x, y, width, height = self.policy.grid
        cell = (int((self.point[0] - x) * 10 / width),
                int((self.point[1] - y) * 4 / height))
        assert cell not in self.policy.locked_cells
        self.clicks.append((cell, self.page))
        for item in self.items:
            if cell in item:
                if not self.blocked:
                    self.items.remove(item)
                return
        raise AssertionError("clicked an empty inventory cell")

    def wait(self, seconds):
        self.seconds += seconds


def service_for(scene):
    def no_ocr(*args, **kwargs):
        raise AssertionError("maintenance must not classify item names")

    namespace = {
        "cv2": SimpleNamespace(imwrite=lambda *args: True), "np": np,
        "Unsafe": Unsafe, "Footprint": Footprint, "Logger": Mock(),
        "mouse": SimpleNamespace(move=scene.move, click=scene.click),
        "keyboard": SimpleNamespace(press=scene.keys.add, release=scene.keys.discard),
        "convert_screen_to_monitor": lambda point: point,
        "wait": scene.wait, "grab": scene.grab,
    }
    tree = ast.parse((ROOT / "botty-cn/src/cn_maintenance.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CNMaintenance")
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "cn_maintenance.py", "exec"), namespace)
    service = namespace["CNMaintenance"].__new__(namespace["CNMaintenance"])
    service.profile = SimpleNamespace(
        policy=scene.policy, inventory=lambda image: scene.readings[id(image)],
        catalog=SimpleNamespace(items=()), native_reader=SimpleNamespace(labels=no_ocr),
        visible=lambda name, image: scene.visible)

    def wait_for(name, **kwargs):
        if not scene.visible:
            raise Unsafe("cn_ui_unproven:" + name)
        return scene.grab()

    service._wait = wait_for
    return service


def test_unlocked_items_transfer_without_name_ocr_or_repeated_pre_click_parking():
    scene = StashScene([{(0, 0)}, {(1, 0)}, {(0, 1)}])
    service = service_for(scene)
    assert service.stack_items() == 3
    assert scene.items == []
    assert [cell for cell, _ in scene.clicks] == [(0, 0), (1, 0), (0, 1)]
    assert scene.keys == set()
    # One initial park and one post-click park per item; no extra hover delays.
    assert scene.seconds == pytest.approx(4 + 3 * (.08 + .25))


def test_scheduler_respects_user_extra_locks_and_configured_right_columns():
    policy = InventoryPolicy(locked_right_columns=1, extra_locked_cells=((0, 0),))
    scene = StashScene([{(8, 0)}, {(1, 1)}], policy=policy)
    assert service_for(scene).stack_items() == 2
    assert [cell for cell, _ in scene.clicks] == [(8, 0), (1, 1)]


def test_empty_inventory_has_no_clicks_or_name_ocr():
    scene = StashScene([])
    assert service_for(scene).stack_items() == 0
    assert scene.clicks == []


@pytest.mark.parametrize("cells", [
    {(0, 0), (1, 0), (0, 1), (1, 1)},
    {(0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (1, 2)},
])
def test_multicell_item_is_clicked_once_then_remaining_material_is_stored(cells):
    scene = StashScene([cells, {(3, 0)}])
    assert service_for(scene).stack_items() == 2
    assert [cell for cell, _ in scene.clicks] == [(0, 0), (3, 0)]


def test_full_stash_or_failed_click_stops_instead_of_claiming_transfer():
    scene = StashScene([{(0, 0)}], blocked=True)
    with pytest.raises(Unsafe, match="cn_stack_transfer_unverified"):
        service_for(scene).stack_items()
    assert len(scene.clicks) == 1
    assert scene.items == [{(0, 0)}]
    assert scene.keys == set()


@pytest.mark.parametrize("remaining", [
    [{(2, 0)}],  # An originally empty cell becomes occupied.
    [],  # A separate, nonadjacent item also vanishes.
])
def test_unrelated_inventory_changes_are_rejected(remaining):
    scene = StashScene([{(0, 0)}, {(4, 0)}])
    service = service_for(scene)
    before = scene.grab()
    scene.items = remaining
    with pytest.raises(Unsafe, match="cn_stack_transfer_unverified"):
        service._verify_stack_transfer(before, scene.grab(), Footprint(0, 0))


def test_locked_cell_pixel_change_is_still_rejected():
    scene = StashScene([{(0, 0)}])
    service = service_for(scene)
    before = scene.grab()
    scene.items = []
    after = scene.grab()
    after[372:392, 1112:1130] = 0
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        service._verify_stack_transfer(before, after, Footprint(0, 0))


def test_second_proof_must_show_the_same_freed_cells():
    scene = StashScene([{(0, 0)}, {(1, 0)}])
    service = service_for(scene)
    original = scene.grab

    def changed_on_second_proof(**kwargs):
        if len(scene.frames) == 2:
            scene.items = []
        return original(**kwargs)

    service.stack_items.__globals__["grab"] = changed_on_second_proof
    with pytest.raises(Unsafe, match="cn_stack_transfer_unverified"):
        service.stack_items()


def test_missing_inventory_reading_stops_before_input():
    scene = StashScene([{(0, 0)}])
    service = service_for(scene)
    service.profile.inventory = lambda image: None
    with pytest.raises(Unsafe, match="cn_stack_inventory_unreadable"):
        service.stack_items()
    assert scene.clicks == []


def test_locked_source_is_refused_before_input():
    scene = StashScene([{(0, 0)}])
    service = service_for(scene)
    with pytest.raises(Unsafe, match="locked_or_invalid_inventory_footprint"):
        service._transfer_stack(Footprint(8, 0), scene.grab())
    assert scene.clicks == []


def test_ctrl_is_released_if_click_delivery_fails():
    scene = StashScene([{(0, 0)}])
    service = service_for(scene)

    def fail_click(**kwargs):
        raise RuntimeError("input failed")

    service.stack_items.__globals__["mouse"].click = fail_click
    with pytest.raises(RuntimeError, match="input failed"):
        service.stack_items()
    assert scene.keys == set()


def test_lost_stash_on_second_proof_is_not_accepted():
    scene = StashScene([{(0, 0)}])
    service = service_for(scene)
    original = scene.grab

    def lost_on_second_proof(**kwargs):
        scene.visible = False
        return original(**kwargs)

    service.stack_items.__globals__["grab"] = lost_on_second_proof
    with pytest.raises(Unsafe, match="cn_stack_transfer_unverified"):
        service.stack_items()


@pytest.mark.parametrize("blocked", [False, True])
def test_unique_receipt_transfer_uses_shared_stash_without_name_ocr(tmp_path, blocked):
    import sys
    sys.path.insert(0, str(ROOT / "botty-cn/src"))
    from cn_equipment import EquipmentJournal

    scene = StashScene([{(0, 0), (1, 0), (0, 1), (1, 1)}], blocked=blocked)
    service = service_for(scene)
    service.equipment = EquipmentJournal(tmp_path / "equipment.json", scene.policy)
    service.equipment.items.append({"key": "ci3", "column": 0, "row": 0})
    service.equipment._save()
    service._select_stash = lambda page: setattr(scene, "page", page)
    results = []
    service._log_equipment = lambda entry, result: results.append(result)
    if blocked:
        with pytest.raises(Unsafe, match="cn_equipment_transfer_unverified"):
            service.store_equipment()
        assert service.equipment.pending
        assert EquipmentJournal(service.equipment.path, scene.policy).pending
    else:
        assert service.store_equipment() == 1
        assert not service.equipment.pending
        assert not EquipmentJournal(service.equipment.path, scene.policy).pending
        assert results == ["verified"]
    assert scene.clicks == [((0, 0), "shared_stash_selected")]
    assert scene.keys == set()
