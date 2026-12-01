"""Runtime OCR pickup tests: fake frames/input, real TSV/catalog recognition only."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from d2rbot.inventory import LootKind
from d2rbot.loot import LootController
from d2rbot.model import Evidence, StopRequested, Unsafe
from d2rbot.ocr import ItemCatalog, OfflineOCR
from tests.test_control import FakeClock, control
from tests.test_loot_controller import LootUI
from tests.test_ocr import label_tsv

CATALOG_PATH = Path(__file__).parent / "fixtures/calibration/item-catalog.json"
ROI = (500, 300, 200, 180)
POINT = (600, 400)


class GroundUI(LootUI):
    def __init__(self, tmp_path, kind=LootKind.RUNE, **kwargs):
        super().__init__(tmp_path, kind, **kwargs)
        self.clock = FakeClock()
        self.ground = [("佐德符文#33", POINT)]
        self.gold = 1000
        self.gold_delta = 800
        self.scene = {"in_game": Evidence(1, (100, 100))}
        self.frames = []
        self.on_close = None
        self.on_observe = None
        self.disappear = True
        self.receipt_inventory = None
        self.receipt_belt = None
        self.profile = replace(self.profile, sensors={"gold": {"on_hand": (850, 510, 80, 20)}})

    def observe(self):
        self.clock.sleep(0.001)
        if self.on_observe:
            self.on_observe(self)
        frame = super().observe()
        evidence = dict(self.scene)
        if self.inv:
            evidence["inventory_open"] = Evidence(1, (100, 100))
        if self.belt:
            evidence["belt_expanded"] = Evidence(1, (100, 100))
        frame = replace(frame, evidence=evidence, timestamp=self.clock.now())
        self.frames.append(frame)
        return frame

    def key(self, key, **kwargs):
        super().key(key, **kwargs)
        self.events.append(("key", key))
        if key == self.cfg.keys.inventory and not self.inv and self.on_close:
            self.on_close(self)

    def _deliver(self, action, frame):
        assert frame is self.frames[-1]
        self.click_point(action.point, require="in_game")

    def click_point(self, point, **kwargs):
        assert kwargs.get("require") == "in_game"
        assert not self.inv and not self.belt
        assert not self.cfg.inventory.protected_point(point)
        self.clicks.append(point)
        self.events.append(("click", point))
        if self.confirm:
            if self.kind == LootKind.FULL_REJUV:
                self.belt_free -= 1
            elif self.kind == LootKind.GOLD:
                self.gold += self.gold_delta
            else:
                self.inventory_free -= 1
        if self.receipt_inventory is not None:
            self.inventory_free = self.receipt_inventory
        if self.receipt_belt is not None:
            self.belt_free = self.receipt_belt
        if self.locked_changes:
            self.image[370:390, 1114:1134] = 255
        if self.disappear:
            self.ground = [(text, p) for text, p in self.ground if p != point]


class GroundOCR(OfflineOCR):
    def __init__(self, ui, *, roi=ROI):
        self.ui = ui
        self.roi = roi
        self.calls = []
        self.confidence = "96"
        self.on_read = None

    def _run(self, image, **kwargs):
        self.calls.append(self.ui.frames[-1])
        assert not self.ui.inv and not self.ui.belt
        if self.on_read:
            self.on_read(self, len(self.calls))
        x, y, _, _ = self.roi
        rows = []
        header = label_tsv().splitlines()[0]
        for n, (text, (px, py)) in enumerate(self.ui.ground, 1):
            row = label_tsv(
                text, confidence=self.confidence, left=(px - x) * 4 + 2, top=(py - y) * 4 + 6
            ).splitlines()[1]
            fields = row.split("\t")
            fields[4] = str(n)
            rows.append("\t".join(fields))
        return header + "\n" + "\n".join(rows) + "\n"

    def number(self, image, **kwargs):
        assert self.ui.inv and self.ui.belt
        return self.ui.gold


def controller(ui, **kwargs):
    engine = GroundOCR(ui, roi=kwargs.get("loot_roi", ROI))
    return LootController(
        ui, ocr=engine, catalog=CATALOG_PATH, loot_roi=kwargs.get("loot_roi", ROI)
    ), engine


@pytest.mark.parametrize("item", ItemCatalog.load(CATALOG_PATH).items)
def test_runtime_ocr_picks_every_exact_catalog_entry(tmp_path, item):
    ui = GroundUI(tmp_path, item.kind)
    ui.ground = [(item.name, POINT)]
    loot, engine = controller(ui)
    assert loot.run() == 1
    assert ui.clicks == [POINT]
    assert len(engine.calls) >= 2
    assert engine.calls[0] is not engine.calls[1]
    assert engine.calls[0].timestamp < engine.calls[1].timestamp
    assert not ui.inv and not ui.belt


def test_gold_requires_independent_readable_increase(tmp_path):
    ui = GroundUI(tmp_path, LootKind.GOLD, inventory_free=0, belt_free=0)
    ui.ground = [("800 金币", POINT)]
    loot, _ = controller(ui)
    assert loot.run() == 1
    assert ui.gold == 1800


@pytest.mark.parametrize(
    "text",
    ["小紫", "完美的紫宝石", "[x2+无瑕的红宝石]", "无瑕疵的头骨宝石配方", "未知物品", "0 金币"],
)
def test_unapproved_labels_never_click_or_fall_back_to_templates(tmp_path, text):
    ui = GroundUI(tmp_path)
    ui.ground = [(text, POINT)]
    loot, _ = controller(ui)
    assert loot.run() == 0
    assert not ui.clicks
    assert ui.events == [("key", ui.cfg.keys.show_items)]


@pytest.mark.parametrize("confidence", ["89", "nan", "inf", "101", "unknown"])
def test_untrusted_ocr_confidence_never_clicks(tmp_path, confidence):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)
    engine.confidence = confidence
    assert loot.run() == 0
    assert not ui.clicks


@pytest.mark.parametrize("belt", [0, None, True, -1, 17, 1.0])
def test_rvl_requires_proven_belt_space_even_when_inventory_empty(tmp_path, belt):
    ui = GroundUI(tmp_path, LootKind.FULL_REJUV, belt_free=belt)
    ui.ground = [("大紫", POINT)]
    loot, _ = controller(ui)
    assert loot.run() == 0
    assert not ui.clicks


@pytest.mark.parametrize("inventory", [0, None, True, -1, 33, 1.0])
def test_inventory_items_require_proven_usable_capacity(tmp_path, inventory):
    ui = GroundUI(tmp_path, inventory_free=inventory)
    loot, _ = controller(ui)
    assert loot.run() == 0
    assert not ui.clicks


@pytest.mark.parametrize("change", ["disappear", "different_item", "moved", "low_confidence"])
def test_fresh_independent_recheck_after_capacity_measurement(tmp_path, change):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)

    def close(frame_ui):
        if change == "disappear":
            frame_ui.ground = []
        elif change == "different_item":
            frame_ui.ground = [("大紫", POINT)]
        elif change == "moved":
            frame_ui.ground = [("佐德符文#33", (610, 410))]
        else:
            engine.confidence = "85"

    ui.on_close = close
    assert loot.run() == 0
    assert len(engine.calls) == 2
    assert not ui.clicks


@pytest.mark.parametrize(
    "scene",
    [
        "inventory_open",
        "belt_expanded",
        "stash_open",
        "repair_vendor_open",
        "save_exit",
        "online_lobby",
        "disconnected",
        "character_dead",
    ],
)
def test_no_ground_ocr_or_input_with_unsafe_scene(tmp_path, scene):
    ui = GroundUI(tmp_path)
    ui.scene[scene] = Evidence(1, POINT)
    loot, engine = controller(ui)
    with pytest.raises(Unsafe, match="scene"):
        loot.run()
    assert not engine.calls
    assert not ui.events
    assert not ui.clicks


def test_scene_is_checked_again_after_ocr_returns(tmp_path):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)
    engine.on_read = lambda *a: ui.scene.update(stash_open=Evidence(1, POINT))
    with pytest.raises(Unsafe, match="scene"):
        loot.run()
    assert not ui.clicks


def test_image_change_during_final_ocr_aborts_click(tmp_path):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)

    def change(ocr, count):
        if count == 2:
            ui.image[390:410, 590:610] = 255

    engine.on_read = change
    with pytest.raises(Unsafe, match="changed"):
        loot.run()
    assert not ui.clicks


def test_protected_right_two_columns_never_become_ground_clicks(tmp_path):
    ui = GroundUI(tmp_path)
    ui.ground = [("佐德符文#33", (1120, 380))]
    loot, _ = controller(ui, loot_roi=(500, 300, 700, 180))
    assert loot.run() == 0
    assert not ui.clicks


@pytest.mark.parametrize(
    "kind,text",
    [(LootKind.RUNE, "佐德符文#33"), (LootKind.FULL_REJUV, "大紫"), (LootKind.GOLD, "800金币")],
)
def test_disappearance_without_destination_change_is_not_pickup(tmp_path, kind, text):
    ui = GroundUI(tmp_path, kind, confirm=False)
    ui.ground = [(text, POINT)]
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="pickup_unverified"):
        loot.run()
    assert ui.clicks == [POINT]


def test_changed_locked_inventory_is_failure_even_with_capacity_receipt(tmp_path):
    ui = GroundUI(tmp_path, locked_changes=True)
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        loot.run()


def test_capacity_proof_does_not_require_label_disappearance(tmp_path):
    ui = GroundUI(tmp_path)
    ui.disappear = False
    loot, _ = controller(ui)
    assert loot.pickup_ocr() is True
    assert ui.ground


def test_rvl_cannot_fall_back_to_inventory(tmp_path):
    ui = GroundUI(tmp_path, LootKind.FULL_REJUV)
    ui.ground = [("大紫", POINT)]
    ui.receipt_belt = ui.belt_free
    ui.receipt_inventory = ui.inventory_free - 1
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="pickup_unverified"):
        loot.run()


def test_blocked_rvl_does_not_hide_other_allowed_inventory_items(tmp_path):
    ui = GroundUI(tmp_path, LootKind.RUNE, belt_free=0)
    ui.ground = [("大紫", (580, 380)), ("佐德符文#33", POINT)]
    loot, _ = controller(ui)
    assert loot.run() == 1
    assert ui.clicks == [POINT]


@pytest.mark.parametrize("delta", [0, -1])
def test_gold_disappearance_requires_positive_not_equal_or_negative_delta(tmp_path, delta):
    ui = GroundUI(tmp_path, LootKind.GOLD)
    ui.ground = [("800金币", POINT)]
    ui.gold_delta = delta
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="pickup_unverified"):
        loot.run()


def test_offline_ocr_failure_never_falls_back_to_template(tmp_path):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)

    def fail(*args):
        raise Unsafe("offline_ocr_failed")

    engine.on_read = fail
    with pytest.raises(Unsafe, match="offline_ocr_failed"):
        loot.run()
    assert not ui.clicks


@pytest.mark.parametrize(
    "options",
    [
        {"catalog": CATALOG_PATH},
        {"loot_roi": ROI},
        {"catalog": CATALOG_PATH, "loot_roi": (-1, 0, 10, 10)},
    ],
)
def test_ocr_injection_must_be_complete_and_valid(tmp_path, options):
    with pytest.raises(ValueError):
        LootController(GroundUI(tmp_path), **options)


def test_click_is_bound_to_the_verified_frame_not_a_new_unchecked_capture(tmp_path):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)
    delivered = []

    def deliver(action, frame):
        assert frame is ui.frames[-1]
        assert frame.timestamp > engine.calls[-1].timestamp
        assert action.kind == "click" and action.value == "left"
        delivered.append(frame)
        ui.click_point(action.point, require="in_game")

    ui._deliver = deliver
    assert loot.run() == 1
    assert len(delivered) == 1


def real_click_control(tmp_path, ui):
    ctl, port, clock = control(tmp_path)
    ui.clock = clock
    ctl.cfg, ctl.profile = ui.cfg, ui.profile
    for method in ("observe", "key", "sleep", "move_point", "wait_for", "wait_absent"):
        setattr(ctl, method, getattr(ui, method))
    port.after = lambda action: ui.click_point(action.point, require="in_game")
    return ctl, port, clock


@pytest.mark.parametrize("failure", ["stop", "stale"])
def test_ocr_dispatch_keeps_controls_final_stop_and_staleness_guards(tmp_path, failure):
    ui = GroundUI(tmp_path)
    ctl, port, clock = real_click_control(tmp_path, ui)
    engine = GroundOCR(ui)
    loot = LootController(ctl, ocr=engine, catalog=CATALOG_PATH, loot_roi=ROI)
    if failure == "stop":

        def stop(ocr, count):
            if count == 2:
                port.signal = "stop"

        engine.on_read = stop
        error, message = StopRequested, "stop_requested_before_input"
    else:
        ctl.event_sink = lambda event: clock.sleep(ctl.cfg.timing.frame_max_age + 1)
        error, message = Unsafe, "stale_frame_after_logging"
    with pytest.raises(error, match=message):
        loot.run()
    assert not port.actions
    assert not ui.clicks


def test_no_pickup_if_ground_scene_lost_after_capacity_panels_close(tmp_path):
    ui = GroundUI(tmp_path)
    ui.on_close = lambda state: state.scene.clear()
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="scene"):
        loot.run()
    assert not ui.clicks


@pytest.mark.parametrize("invalid", [None, True, -1, 100000001])
def test_invalid_gold_reading_refuses_click(tmp_path, invalid):
    ui = GroundUI(tmp_path, LootKind.GOLD)
    ui.ground = [("800金币", POINT)]
    ui.gold = invalid
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="gold_unreadable"):
        loot.run()
    assert not ui.clicks


def test_ocr_loop_is_bounded_and_rechecks_after_each_success(tmp_path):
    ui = GroundUI(tmp_path, LootKind.GOLD)
    ui.ground = [("800金币", POINT)]
    ui.disappear = False
    loot, engine = controller(ui)
    loot.MAX_OCR_PICKUPS = 2
    assert loot.run() == 2
    assert ui.clicks == [POINT, POINT]
    assert len(engine.calls) == 4


def test_ambiguous_duplicate_ground_label_is_not_clickable(tmp_path):
    ui = GroundUI(tmp_path)
    ui.ground.append(("大紫", POINT))
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="ambiguous"):
        loot.run()
    assert not ui.clicks


@pytest.mark.parametrize(
    "image", [None, np.zeros((100, 100, 3), np.uint8), np.zeros((720, 1280, 3), np.float32)]
)
def test_unreadable_frame_causes_no_ocr_or_input(tmp_path, image):
    ui = GroundUI(tmp_path)
    original = ui.observe
    ui.observe = lambda: replace(original(), image=image)
    loot, engine = controller(ui)
    with pytest.raises(Unsafe, match="frame_unreadable"):
        loot.run()
    assert not ui.events and not ui.clicks and not engine.calls


def test_caller_cannot_reduce_the_two_locked_right_columns(tmp_path):
    ui = GroundUI(tmp_path)
    ui.cfg = replace(ui.cfg, inventory=replace(ui.cfg.inventory, locked_right_columns=1))
    with pytest.raises(ValueError, match="locked"):
        controller(ui)


def test_fresh_label_proof_does_not_require_static_unrelated_background(tmp_path):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)

    def animate(ocr, count):
        if count == 2:
            ui.image[310:320, 510:520] = 255

    engine.on_read = animate
    assert loot.run() == 1
    assert ui.clicks == [POINT]


def reuse_capture_buffer(ui):
    observe = ui.observe

    def reused():
        frame = observe()
        frame.image = ui.image
        return frame

    ui.observe = reused


def test_reused_capture_buffer_does_not_erase_locked_before_image(tmp_path):
    ui = GroundUI(tmp_path, locked_changes=True)
    reuse_capture_buffer(ui)
    loot, _ = controller(ui)
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        loot.run()


def test_gold_pixels_changed_during_read_are_not_hidden_by_buffer_reuse(tmp_path):
    ui = GroundUI(tmp_path, LootKind.GOLD)
    ui.ground = [("800金币", POINT)]
    reuse_capture_buffer(ui)
    loot, engine = controller(ui)

    def number(image, **kwargs):
        ui.image[510:530, 850:930] = 255
        return 1000

    engine.number = number
    with pytest.raises(Unsafe, match="gold_unreadable_or_changed"):
        loot.run()
    assert not ui.clicks


@pytest.mark.parametrize(
    "result", [None, "unknown", [("missing",)], [(None, POINT, 96, (597, 398, 6, 4))]]
)
def test_invalid_injected_recognizer_result_is_a_safe_failure(tmp_path, result):
    ui = GroundUI(tmp_path)
    loot, engine = controller(ui)
    engine.labels = lambda *a, **k: result
    with pytest.raises(Unsafe, match="invalid_result"):
        loot.run()
    assert not ui.clicks
