from dataclasses import replace

import pytest

from d2rbot.config import Config, Profile
from d2rbot.model import Action, Evidence, Unsafe
from tests.test_config_state import config_data
from tests.test_control import control
from tests.test_runner import setup


def test_user_inventory_and_maintenance_options_are_loaded_and_validated(tmp_path):
    raw = config_data()
    raw["inventory"] = {"locked_right_columns": 2, "grid": [845, 367, 328, 132]}
    raw["maintenance"] = {"enabled": True, "every_successful_runs": 20, "gold_keep": 800000}
    cfg = Config.from_dict(raw, tmp_path)
    assert cfg.inventory.locked_right_columns == 2
    assert cfg.maintenance.every_successful_runs == 20
    raw["inventory"]["locked_right_columns"] = 0
    with pytest.raises(ValueError):
        Config.from_dict(raw, tmp_path)


@pytest.mark.parametrize("action_kind", ["point", "template", "raw"])
def test_every_click_delivery_path_blocks_the_protected_inventory_area(tmp_path, action_kind):
    ctl, port, _ = control(tmp_path)
    evidence = dict(port.frame.evidence)
    evidence["inventory_open"] = Evidence(1, (100, 100))
    evidence["dangerous_item"] = Evidence(1, (1125, 385))
    port.frame = replace(port.frame, evidence=evidence)
    with pytest.raises(Unsafe, match="locked_inventory"):
        if action_kind == "point":
            ctl.click_point((1125, 385))
        elif action_kind == "template":
            ctl.click("dangerous_item")
        else:
            ctl._deliver(Action("click", "left", (1125, 385)), ctl.observe())
    assert not port.actions


def test_success_counter_requires_both_kill_and_save_exit(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch)
    results = runner.run(max_games=2)
    assert len(results) == 2
    assert store.load().successful_runs == 2


def test_unconfirmed_kill_is_not_counted_for_twenty_run_maintenance(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch, kill_proof=False)
    runner.run(max_games=1)
    assert store.load().successful_runs == 0


def test_enabling_loot_requires_inventory_and_town_safety_calibration(tmp_path):
    raw = config_data()
    raw["loot"]["enabled"] = True
    cfg = Config.from_dict(raw, tmp_path)
    issues = Profile(False, {}, {}, {}).live_issues(cfg)
    assert any("inventory" in x for x in issues)
    assert any("loot kind" in x or "catalog" in x for x in issues)
