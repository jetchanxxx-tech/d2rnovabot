"""Exercise the real pickup scheduler without sending game input or hooks."""
import ast
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "botty-cn/src"))
from cn_loot_ocr import CNLabelReader
from d2rbot.inventory import InventoryPolicy, LootKind
from d2rbot.model import Unsafe
from d2rbot.ocr import CatalogItem, ItemCatalog
from d2rbot.sensors import GridReading

RUNE = CatalogItem("r07", "塔尔符文#07", LootKind.RUNE)
GOLD = CatalogItem("gold", "12000金币", LootKind.GOLD)
GEM = CatalogItem("gly", "无瑕的黄宝石", LootKind.FLAWLESS_GEM)
UNIQUE = CatalogItem("ci3", "权冠", LootKind.UNIQUE_EQUIPMENT)


def row(item, point=(640, 360)):
    return item, point, 99.0


class Scene:
    """Deterministic lower-level I/O: labels, movement, and pickup receipts."""
    def __init__(self, rows, *, pickup_seconds=0, blocked=()):
        self.rows = list(rows)
        self.now = 100.0
        self.pickup_seconds = pickup_seconds
        self.blocked = set(blocked)
        self.attempts = []
        self.collected = []
        self.events = []

    def labels(self):
        self.now += 1
        return list(self.rows)

    def pickup(self, item, char, *, row=None, deadline=None, best_effort=False):
        if row is None:
            row = min((r for r in self.rows if r[0].key == item.key),
                      key=lambda r: math.dist(r[1], (640, 360)))
        self.attempts.append((item.key, row[1], best_effort))
        # The real picker checks its deadline again after approaching/OCR.
        self.now += self.pickup_seconds
        if (deadline is not None and self.now >= deadline) or row[1] in self.blocked:
            return False
        self.rows.remove(row)
        self.collected.append(item.key)
        self.now += .5  # post-click receipt
        return not (best_effort and item.kind == LootKind.GOLD)


def picker(scene, **settings):
    tree = ast.parse((ROOT / "botty-cn/src/cn_pickit.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CNPickIt")
    cn = {"trav_priority_pickup_s": 20, "trav_optional_pickup_s": 6, **settings}
    namespace = {
        "time": SimpleNamespace(monotonic=lambda: scene.now),
        "math": math,
        "Config": lambda: SimpleNamespace(cn=cn, char={"show_items": "alt"}),
        "LootKind": LootKind,
        "Logger": Mock(),
        "keyboard": Mock(),
    }
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "cn_pickit.py", "exec"), namespace)
    instance = namespace["CNPickIt"].__new__(namespace["CNPickIt"])
    instance.timeout = 30
    instance._last_pickup_row = None
    instance._labels = scene.labels
    instance._pickup = scene.pickup
    instance._log = lambda item, result: scene.events.append((item.key, result))
    return instance


def test_gold_gets_bounded_attempt_when_route_target_already_expired():
    scene = Scene([row(GOLD)])
    service = picker(scene)
    result = service.pick_up_council(None, lambda node: True, deadline=90)
    assert scene.collected == ["gold"]
    assert scene.attempts[0][2] is True
    assert result is False  # attempted gold is not a verified receipt
    assert scene.now < 112


def test_verified_first_rune_leaves_time_to_pick_second_identical_rune():
    scene = Scene([row(RUNE, (620, 360)), row(RUNE, (700, 360))], pickup_seconds=6)
    service = picker(scene)
    assert service.pick_up_council(None, lambda node: True, deadline=90)
    assert scene.collected == ["r07", "r07"]


def test_unreachable_rune_does_not_blacklist_another_rune_of_same_name():
    scene = Scene([row(RUNE, (640, 360)), row(RUNE, (740, 360))], blocked={(640, 360)})
    service = picker(scene)
    assert service.pick_up_council(None, lambda node: True, deadline=90)
    assert scene.collected == ["r07"]
    assert ("r07", (740, 360), False) in scene.attempts
    assert len(scene.attempts) <= 4


def test_standard_pickup_does_not_skip_all_same_name_runes_after_one_failure():
    scene = Scene([row(RUNE, (640, 360)), row(RUNE, (740, 360))], blocked={(640, 360)})
    service = picker(scene)
    assert service.pick_up_items(None)
    assert scene.collected == ["r07"]
    assert [attempt[1] for attempt in scene.attempts] == [(640, 360), (740, 360)]


def test_two_equal_gold_piles_are_not_deduplicated_by_amount():
    scene = Scene([row(GOLD, (640, 360)), row(GOLD, (700, 360))])
    service = picker(scene)
    service.pick_up_council(None, lambda node: True, deadline=120)
    assert scene.collected == ["gold", "gold"]


def test_failed_target_uses_its_new_position_after_teleport():
    scene = Scene([row(RUNE, (660, 360)), row(RUNE, (740, 360))])
    service = picker(scene)
    original = scene.pickup
    def pickup(item, char, **kwargs):
        target = kwargs["row"]
        service._last_pickup_row = target
        if target[1] == (660, 360):
            scene.attempts.append((item.key, target[1], False))
            scene.rows = [row(RUNE, (640, 360)), row(RUNE, (710, 360))]
            service._last_pickup_row = scene.rows[0]
            return False
        return original(item, char, **kwargs)
    service._pickup = pickup
    def move(node):
        scene.rows.clear()  # other landing has no loot in this scenario
        return True
    assert service.pick_up_council(None, move, deadline=90)
    assert [attempt[1] for attempt in scene.attempts] == [(660, 360), (710, 360)]


def test_optional_gold_is_not_starved_by_inventory_checks_for_gems():
    scene = Scene([row(GEM), row(GOLD, (700, 360))], pickup_seconds=2)
    service = picker(scene)
    service.pick_up_council(None, lambda node: True, deadline=90)
    assert scene.attempts
    assert scene.attempts[0][0] == "gold"


def test_runes_and_whitelisted_uniques_stay_ahead_of_optional_gold():
    scene = Scene([row(UNIQUE, (720, 360)), row(RUNE), row(GOLD, (760, 360))])
    service = picker(scene)
    service.pick_up_council(None, lambda node: True, deadline=90)
    assert scene.collected == ["r07", "ci3", "gold"]
    assert [attempt[2] for attempt in scene.attempts] == [False, False, True]


def test_priority_window_cannot_extend_indefinitely_on_success():
    scene = Scene([row(RUNE, (640 + n, 360)) for n in range(8)], pickup_seconds=6)
    service = picker(scene)
    service.pick_up_council(None, lambda node: True, deadline=90)
    assert 2 <= len(scene.collected) < 8
    assert scene.now < 145


def test_failed_second_landing_still_refuses_complete_scan():
    scene = Scene([row(GOLD)])
    service = picker(scene)
    assert service.pick_up_council(None, lambda node: False, deadline=90) is None
    assert not scene.attempts


def test_critical_pickup_error_is_not_hidden_by_optional_collection():
    scene = Scene([row(RUNE)])
    service = picker(scene)
    def fail(*args, **kwargs):
        raise RuntimeError("cn_pickup_unverified:r07")
    service._pickup = fail
    with pytest.raises(RuntimeError, match="cn_pickup_unverified"):
        service.pick_up_council(None, lambda node: True, deadline=90)


def test_native_reader_preserves_two_identical_runes_and_gold_threshold():
    catalog = ItemCatalog((RUNE,))
    def engine(image):
        return [
            ([[20, 20], [160, 20], [160, 40], [20, 40]], "塔尔符文", .99),
            ([[20, 60], [160, 60], [160, 80], [20, 80]], "塔尔符文", .99),
            ([[20, 100], [160, 100], [160, 120], [20, 120]], "8999金币", .99),
            ([[20, 140], [160, 140], [160, 160], [20, 160]], "12000金币", .99),
        ], None
    reader = CNLabelReader(catalog, engine=engine, min_gold=9000)
    rows = reader.labels(np.zeros((720, 1280, 3), np.uint8), (180, 75, 920, 475))
    assert [(item.key, point) for item, point, _ in rows] == [
        ("r07", (270, 105)), ("r07", (270, 145)), ("gold", (270, 225))]


def pickup_io(service, scene, item):
    """Keep the real _pickup; replace only game input/captures/capacity sensors."""
    namespace = type(service)._pickup.__globals__
    namespace.update(
        wait=lambda *args: None,
        convert_screen_to_monitor=lambda point: point,
        cv2=SimpleNamespace(imwrite=lambda *args: True),
        grab=lambda **kwargs: None,
    )
    service.profile = SimpleNamespace(policy=InventoryPolicy())
    service._labels = lambda *args: [row(item)]
    actions = []
    char = SimpleNamespace(
        capabilities=SimpleNamespace(can_teleport_natively=True),
        pre_move=lambda: None,
        move=lambda *args, **kwargs: actions.append("tp"),
        pick_up_item=lambda *args: actions.append("click"),
    )
    cn = namespace["Config"]().cn
    namespace["Config"] = lambda: SimpleNamespace(
        cn={**cn, "pickup_click_dist": 120}, ui_pos={"item_dist": 267}, char={"show_items": "alt"})
    service._pickup = type(service)._pickup.__get__(service)
    return char, actions


def test_real_fast_gold_branch_does_not_read_inventory_or_balance():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, GOLD)
    def forbidden(*args):
        raise AssertionError("fast gold must not read capacity or balance")
    service._capacity = forbidden
    result = type(service)._pickup(service, GOLD, char, row=row(GOLD), best_effort=True, deadline=120)
    assert actions == ["tp", "click"]
    assert result is False
    assert scene.events == [("gold", "attempted_best_effort")]


def test_real_rune_branch_still_stops_if_inventory_receipt_is_unchanged():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    service._capacity = lambda kind: (GridReading(((0, 0), (1, 0), (2, 0), (3, 0))), None, None, None)
    with pytest.raises(RuntimeError, match="cn_pickup_unverified:r07"):
        type(service)._pickup(service, RUNE, char, row=row(RUNE), deadline=120)
    assert actions == ["tp", "click"] * 3
    assert scene.events[-1] == ("r07", "unverified_stopping")


def test_real_council_reidentifies_missed_rune_then_collects_both_same_name_drops():
    scene = Scene([row(RUNE, (620, 360)), row(RUNE, (720, 360))])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    service._labels = lambda *args: scene.labels()
    destinations = []
    def move(point, **kwargs):
        destinations.append(point)
        dx, dy = 640 - point[0], 360 - point[1]
        scene.rows = [row(item, (p[0] + dx, p[1] + dy)) for item, p, _ in scene.rows]
    def click(point, key):
        actions.append("click")
        if len(actions) == 1:
            # First click was blocked; labels have moved before the retry.
            scene.rows = [row(item, (p[0] + 60, p[1])) for item, p, _ in scene.rows]
            return
        target = next(r for r in scene.rows if r[1] == point)
        scene.rows.remove(target)
        scene.collected.append(key)
    char.move, char.pick_up_item = move, click
    service._capacity = lambda kind: (
        GridReading(tuple((c, 0) for c in range(4 - len(scene.collected)))), None, None, None)
    assert service.pick_up_council(char, lambda node: True, deadline=90) is True
    assert scene.collected == ["r07", "r07"]
    assert destinations == [(620, 360), (700, 360), (740, 360)]
    assert actions == ["click"] * 3
    assert scene.events.count(("r07", "verified")) == 2
    assert ("r07", "unverified_stopping") not in scene.events


def test_priority_window_allows_slow_first_rune_before_success_renews_it():
    scene = Scene([row(RUNE)], pickup_seconds=14)
    service = picker(scene)
    assert service.pick_up_council(None, lambda node: True, deadline=90) is True
    assert scene.collected == ["r07"]


def test_real_rune_delayed_receipt_is_confirmed_without_second_click():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    unchanged = GridReading(((0, 0), (1, 0), (2, 0), (3, 0)))
    received = GridReading(((1, 0), (2, 0), (3, 0)))
    readings = iter((unchanged, unchanged, received))
    service._capacity = lambda kind: (next(readings), None, None, None)
    assert service._pickup(RUNE, char, row=row(RUNE), deadline=120) is True
    assert actions == ["tp", "click"]
    assert scene.events.count(("r07", "verified")) == 1


@pytest.mark.parametrize("reading", [
    None,
    GridReading(((4, 0), (1, 0), (2, 0), (3, 0))),  # same count, different cells
    GridReading(((2, 0), (3, 0))),  # unexplained two-cell change
])
def test_real_rune_does_not_retry_unknown_or_changed_inventory(reading):
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    readings = iter((GridReading(((0, 0), (1, 0), (2, 0), (3, 0))), reading))
    service._capacity = lambda kind: (next(readings), None, None, None)
    with pytest.raises(RuntimeError, match="cn_pickup_unverified:r07"):
        service._pickup(RUNE, char, row=row(RUNE), deadline=120)
    assert actions == ["tp", "click"]


def test_real_rune_does_not_retry_after_locked_cell_changes():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    before = np.zeros((720, 1280, 3), np.uint8)
    changed = before.copy()
    changed[370:397, 1111:1135] = 255  # locked column 8, row 0
    images = iter((before, changed))
    service._capacity = lambda kind: (
        GridReading(((0, 0), (1, 0), (2, 0), (3, 0))), None, None, next(images))
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        service._pickup(RUNE, char, row=row(RUNE), deadline=120)
    assert actions == ["tp", "click"]


def test_real_rune_retry_stops_at_deadline_without_second_click():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    def capacity(kind):
        if actions:
            scene.now = 120
        return GridReading(((0, 0), (1, 0), (2, 0), (3, 0))), None, None, None
    service._capacity = capacity
    with pytest.raises(RuntimeError, match="cn_pickup_unverified:r07"):
        service._pickup(RUNE, char, row=row(RUNE), deadline=120)
    assert actions == ["tp", "click"]


def test_real_rune_label_disappearance_after_miss_is_not_acquisition_proof():
    scene = Scene([])
    service = picker(scene)
    char, actions = pickup_io(service, scene, RUNE)
    service._capacity = lambda kind: (
        GridReading(((0, 0), (1, 0), (2, 0), (3, 0))), None, None, None)
    service._labels = lambda *args: [] if "click" in actions else [row(RUNE)]
    with pytest.raises(RuntimeError, match="cn_pickup_unverified:r07"):
        service._pickup(RUNE, char, row=row(RUNE), deadline=120)
    assert actions == ["tp", "click"]
