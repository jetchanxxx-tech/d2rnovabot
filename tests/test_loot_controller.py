from dataclasses import replace

import numpy as np
import pytest

from d2rbot.config import Profile
from d2rbot.inventory import LootKind
from d2rbot.loot import LootController
from d2rbot.model import Evidence, Unsafe
from tests.test_control import control


class LootUI:
    def __init__(
        self, tmp_path, kind, *, inventory_free=32, belt_free=4, confirm=True, locked_changes=False
    ):
        ctl, _, _ = control(tmp_path)
        self.cfg = ctl.cfg
        self.events = []
        self.inv = False
        self.belt = False
        self.kind = kind
        self.inventory_free = inventory_free
        self.belt_free = belt_free
        self.confirm = confirm
        self.locked_changes = locked_changes
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.base = ctl.port.frame
        self.clicks = []
        self.profile = Profile(False, {}, {}, {}, ("item",), {"item": kind})

    def observe(self):
        ev = {"in_game": Evidence(1, (100, 100)), "item": Evidence(1, (600, 400))}
        if self.inv:
            ev["inventory_open"] = Evidence(1, (100, 100))
        if self.belt:
            ev["belt_expanded"] = Evidence(1, (100, 100))
        return replace(
            self.base,
            evidence=ev,
            image=self.image.copy(),
            inventory_free=self.inventory_free if self.inv else None,
            belt_free=self.belt_free if self.belt else None,
        )

    def key(self, key, **kwargs):
        if key == self.cfg.keys.inventory:
            self.inv = not self.inv
        if key == self.cfg.keys.belt_expand:
            self.belt = not self.belt

    def wait_for(self, name, **kwargs):
        f = self.observe()
        assert f.has(name)
        return f

    def wait_absent(self, name, **kwargs):
        assert not self.observe().has(name)

    def move_point(self, *a, **kw):
        pass

    def sleep(self, s):
        pass

    def click(self, name, **kwargs):
        assert not self.inv and not self.belt
        self.clicks.append(name)
        if self.confirm:
            if self.kind == LootKind.FULL_REJUV:
                self.belt_free -= 1
            else:
                self.inventory_free -= 1
        if self.locked_changes:
            self.image[370:390, 1114:1134] = 255


@pytest.mark.parametrize(
    "kind,inv,belt",
    [
        (LootKind.FULL_REJUV, 32, 0),
        (LootKind.RUNE, 0, 4),
        (LootKind.FLAWLESS_GEM, None, 4),
        (LootKind.FULL_REJUV, 32, None),
    ],
)
def test_no_pickup_without_proven_allowed_capacity(tmp_path, kind, inv, belt):
    ui = LootUI(tmp_path, kind, inventory_free=inv, belt_free=belt)
    assert LootController(ui).pickup_template("item") is False
    assert not ui.clicks
    assert not ui.inv and not ui.belt


@pytest.mark.parametrize("kind", [LootKind.FULL_REJUV, LootKind.RUNE, LootKind.FLAWLESS_GEM])
def test_pickup_checks_actual_destination_change_and_preserves_locks(tmp_path, kind):
    ui = LootUI(tmp_path, kind)
    assert LootController(ui).pickup_template("item") is True
    assert ui.clicks == ["item"]
    assert not ui.inv and not ui.belt


@pytest.mark.parametrize(
    "confirm,changed,reason",
    [(False, False, "pickup_unverified"), (True, True, "locked_inventory_changed")],
)
def test_disappearance_or_changed_protected_items_is_not_success(
    tmp_path, confirm, changed, reason
):
    ui = LootUI(tmp_path, LootKind.RUNE, confirm=confirm, locked_changes=changed)
    with pytest.raises(Unsafe, match=reason):
        LootController(ui).pickup_template("item")


def test_runner_uses_guarded_loot_controller(tmp_path, monkeypatch):
    import d2rbot.loot
    from d2rbot.runner import Runner
    from d2rbot.state import StateStore

    ctl, _, _ = control(tmp_path)
    ctl.cfg = replace(ctl.cfg, loot=replace(ctl.cfg.loot, enabled=True))
    called = []
    monkeypatch.setattr(d2rbot.loot.LootController, "run", lambda self: called.append(True) or 2)
    assert Runner(ctl, StateStore(tmp_path / "state.json"))._loot() == 2
    assert called == [True]


def test_destination_sensor_receipts_replace_the_old_generic_pickup_icon(tmp_path):
    from d2rbot.config import Profile

    ctl, _, _ = control(tmp_path)
    cfg = replace(ctl.cfg, loot=replace(ctl.cfg.loot, enabled=True))
    assert not any(
        "loot_pickup_confirmed" in issue for issue in Profile(False, {}, {}, {}).live_issues(cfg)
    )


def test_default_run_remains_template_compatible(tmp_path):
    ui = LootUI(tmp_path, LootKind.RUNE)
    assert LootController(ui).run() == 1
    assert ui.clicks == ["item"]


def test_rvl_needs_readable_inventory_to_prove_no_inventory_fallback(tmp_path):
    ui = LootUI(tmp_path, LootKind.FULL_REJUV, inventory_free=None)
    assert LootController(ui).pickup_template("item") is False
    assert not ui.clicks


def test_unsafe_scene_does_not_start_template_pickup(tmp_path):
    ui = LootUI(tmp_path, LootKind.RUNE)
    original = ui.observe

    def observe():
        frame = original()
        return replace(frame, evidence={**frame.evidence, "stash_open": Evidence(1, (1, 1))})

    ui.observe = observe
    with pytest.raises(Unsafe, match="scene"):
        LootController(ui).pickup_template("item")
    assert not ui.clicks
