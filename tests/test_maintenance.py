from dataclasses import replace

import numpy as np
import pytest

from d2rbot.maintenance import MaintenanceController
from d2rbot.model import Evidence, Unsafe
from tests.test_control import control


class GoldUI:
    def __init__(self, tmp_path, on_hand, shared=1000, *, selected=True, confirm=True):
        ctl, _, _ = control(tmp_path)
        self.cfg = ctl.cfg
        self.cfg = replace(self.cfg, maintenance=replace(self.cfg.maintenance, enabled=True))
        self.base = ctl.port.frame
        self.on_hand = on_hand
        self.shared = shared
        self.selected = selected
        self.confirm = confirm
        self.dialog = False
        self.typed = ""
        self.calls = []
        self.profile = replace(
            ctl.profile,
            sensors={
                "gold": {
                    "on_hand": [0, 0, 1, 1],
                    "shared": [1, 0, 1, 1],
                    "shared_capacity": 10000000,
                }
            },
        )
        self.image = np.zeros((720, 1280, 3), np.uint8)

    def observe(self):
        names = ["in_game", "inventory_open", "stash_open", "gold_deposit_button"]
        if self.selected:
            names += ["shared_stash_selected"]
        if self.dialog:
            names += ["gold_deposit_dialog", "gold_deposit_amount", "gold_deposit_confirm"]
        return replace(
            self.base, image=self.image.copy(), evidence={n: Evidence(1, (10, 10)) for n in names}
        )

    def wait_for(self, name, **kw):
        f = self.observe()
        if not f.has(name):
            raise Unsafe("missing:" + name)
        return f

    def wait_absent(self, name, **kw):
        assert not self.observe().has(name)

    def click(self, name, **kw):
        self.calls.append(name)
        if name == "gold_deposit_button":
            self.dialog = True
        if name == "gold_deposit_confirm":
            self.dialog = False
            if self.confirm:
                self.on_hand -= int(self.typed)
                self.shared += int(self.typed)

    def move_point(self, *a, **kw):
        pass

    def key(self, *args, **kw):
        pass

    def text(self, value, **kw):
        self.typed = value

    def sleep(self, *a):
        pass


class GoldController(MaintenanceController):
    def _gold(self):
        return self.c.observe(), self.c.on_hand, self.c.shared

    def _entered_amount(self):
        return int(self.c.typed)


@pytest.mark.parametrize("amount", [151570, 799999, 800000])
def test_gold_at_or_below_threshold_never_opens_deposit(tmp_path, amount):
    ui = GoldUI(tmp_path, amount)
    assert GoldController(ui).deposit_surplus() == 0
    assert ui.calls == []


def test_deposit_keeps_exactly_eight_hundred_thousand_and_verifies_both_balances(tmp_path):
    ui = GoldUI(tmp_path, 820001)
    assert GoldController(ui).deposit_surplus() == 20001
    assert ui.typed == "20001"
    assert (ui.on_hand, ui.shared) == (800000, 21001)


@pytest.mark.parametrize(
    "selected,shared,confirm,reason",
    [
        (False, 0, True, "shared_stash"),
        (True, 9999999, True, "capacity"),
        (True, 0, False, "unverified"),
    ],
)
def test_private_stash_capacity_and_failed_receipts_stop(
    tmp_path, selected, shared, confirm, reason
):
    ui = GoldUI(tmp_path, 800002, shared, selected=selected, confirm=confirm)
    with pytest.raises(Unsafe, match=reason):
        GoldController(ui).deposit_surplus()
    if not selected or shared == 9999999:
        assert ui.calls == []


def test_typed_gold_amount_is_read_back_before_confirming(tmp_path):
    ui = GoldUI(tmp_path, 900000)
    ctl = GoldController(ui)
    ctl._entered_amount = lambda: 999999
    with pytest.raises(Unsafe, match="amount_unverified"):
        ctl.deposit_surplus()
    assert "gold_deposit_confirm" not in ui.calls


def test_stack_transfer_requires_matching_page_count_source_and_unchanged_locks(tmp_path):
    from d2rbot.config import StackTarget
    from d2rbot.inventory import Footprint

    ui = GoldUI(tmp_path, 151570)
    ui.page = "shared_stash_selected"
    ui.free = 31
    ui.count = 7
    ui.present = True
    ui.profile = replace(
        ui.profile,
        storage={
            "stored_rune": StackTarget("r01", "rune_stash_selected", (100, 100, 20, 20), 9999)
        },
    )
    old_observe = ui.observe

    def observe():
        f = old_observe()
        ev = dict(f.evidence)
        ev[ui.page] = Evidence(1, (400, 128))
        if ui.present:
            ev["stored_rune"] = Evidence(1, ui.cfg.inventory.point(Footprint(0, 0)))
        return replace(f, evidence=ev, inventory_free=ui.free)

    ui.observe = observe
    old_click = ui.click

    def click(name, **kw):
        if name == "rune_stash_tab":
            ui.page = "rune_stash_selected"
        else:
            old_click(name, **kw)

    ui.click = click

    def click_point(point, **kw):
        assert ui.page == "rune_stash_selected" and kw["modifiers"] == ("ctrl",)
        ui.present = False
        ui.free += 1
        ui.count += 1

    ui.click_point = click_point
    ctl = MaintenanceController(ui)
    ctl._stack_count = lambda target: ui.count
    assert ctl.stack_items() == 1


def test_maintenance_scheduler_checkpoints_only_verified_operations(tmp_path, monkeypatch):
    from d2rbot.runner import Runner
    from d2rbot.state import PersistentState, StateStore

    ctl, _, _ = control(tmp_path)
    ctl.cfg = replace(ctl.cfg, maintenance=replace(ctl.cfg.maintenance, enabled=True))
    store = StateStore(tmp_path / "state.json")
    store.save(PersistentState(successful_runs=20))
    runner = Runner(ctl, store)
    trace = []
    monkeypatch.setattr(ctl, "route", lambda n: trace.append(n))
    monkeypatch.setattr(ctl, "wait_for", lambda *a, **k: ctl.last)
    monkeypatch.setattr(ctl, "wait_absent", lambda *a, **k: ctl.last)
    monkeypatch.setattr(ctl, "click", lambda *a, **k: None)
    monkeypatch.setattr(ctl, "key", lambda *a, **k: None)
    monkeypatch.setattr(MaintenanceController, "deposit_surplus", lambda self: 0)
    monkeypatch.setattr(MaintenanceController, "stack_items", lambda self: 2)

    def repair(self):
        raise Unsafe("repair_not_verified")

    monkeypatch.setattr(MaintenanceController, "repair", repair)
    with pytest.raises(Unsafe, match="repair_not_verified"):
        runner._town_maintenance(revived=False)
    assert store.load().last_stash_run == 20
    assert store.load().last_repair_run == 0
    assert trace == ["town_to_stash", "stash_to_repair"]


def test_maintenance_readiness_cannot_ignore_the_actual_runtime_routes_or_storage(tmp_path):
    from d2rbot.config import Profile

    ctl, _, _ = control(tmp_path)
    cfg = replace(ctl.cfg, maintenance=replace(ctl.cfg.maintenance, enabled=True))
    issues = Profile(False, {}, {}, {}).live_issues(cfg)
    for name in [
        "stash_to_repair",
        "merc_to_stash",
        "shared_stash_tab",
        "gold_deposit_amount",
        "gold_deposit_confirm",
        "repair_failed",
    ]:
        assert any(name in issue for issue in issues)
    assert any("stack item mapping" in issue for issue in issues)


def test_repair_failure_is_not_overridden_by_a_simultaneous_success_icon(tmp_path):
    ui = GoldUI(tmp_path, 151570)
    old_observe = ui.observe

    def observe():
        f = old_observe()
        ev = {
            **f.evidence,
            **{
                n: Evidence(1, (20, 20))
                for n in ["repair_vendor_open", "repair_all", "repair_confirmed", "repair_failed"]
            },
        }
        return replace(f, evidence=ev)

    ui.observe = observe
    with pytest.raises(Unsafe, match="repair_failed"):
        MaintenanceController(ui).repair()
    assert ui.calls == []
