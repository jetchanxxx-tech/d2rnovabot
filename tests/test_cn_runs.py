import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "botty-cn/src"))
from cn_runs import RunCycle, RunSettings, apply_settings


def test_default_kp_and_no_file_created(tmp_path):
    settings = RunSettings(tmp_path / "runs.json")
    assert settings.load() == ("run_pindle",)
    assert not settings.path.exists()


@pytest.mark.parametrize("routes,expected", [
    (["run_pindle"], ("run_pindle",)),
    (["run_trav"], ("run_trav",)),
    (["run_trav", "run_pindle"], ("run_trav", "run_pindle")),
])
def test_settings_roundtrip(tmp_path, routes, expected):
    settings = RunSettings(tmp_path / "runs.json")
    settings.save(routes, log_dir=tmp_path / "log")
    assert settings.load() == expected
    data = json.loads(settings.path.read_text(encoding="utf-8"))
    assert data["character_policy"] == "first_online"


@pytest.mark.parametrize("routes", [[], ["run_diablo"], ["run_trav", "run_trav"], "run_trav", [True], None])
def test_bad_routes_rejected(routes):
    with pytest.raises(ValueError):
        RunSettings.validate(routes)


def test_invalid_or_future_settings_never_fall_back(tmp_path):
    settings = RunSettings(tmp_path / "runs.json")
    for text in ("{broken", '{}', '{"version":true,"routes":["run_pindle"],"character_policy":"first_online"}'):
        settings.path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            settings.load()


def test_running_and_worker_lock_reject_changes(tmp_path):
    from cn_gui_model import InstanceLock
    settings = RunSettings(tmp_path / "runs.json")
    settings.save(["run_pindle"], log_dir=tmp_path / "log")
    before = settings.path.read_bytes()
    with pytest.raises(ValueError):
        settings.save(["run_trav"], log_dir=tmp_path / "log", running=True)
    guard = InstanceLock(tmp_path / "log/worker.lock")
    guard.acquire()
    try:
        with pytest.raises(RuntimeError):
            settings.save(["run_trav"], log_dir=tmp_path / "log")
    finally:
        guard.close()
    assert settings.path.read_bytes() == before


def test_apply_only_overrides_route_configuration(tmp_path):
    from types import SimpleNamespace
    cfg = SimpleNamespace(routes={"run_pindle": True}, routes_order=["run_pindle"], general={"randomize_runs": True, "name": "test"})
    settings = RunSettings(tmp_path / "runs.json")
    settings.save(["run_trav", "run_pindle"], log_dir=tmp_path / "log")
    apply_settings(cfg, settings)
    assert cfg.routes_order == ["run_trav", "run_pindle"]
    assert cfg.routes == {"run_pindle": True, "run_trav": True}
    assert cfg.general == {"randomize_runs": False, "name": "test"}


def test_combined_cycle_needs_both_routes_and_a5_return():
    cycle = RunCycle(["run_pindle", "run_trav"])
    assert not cycle.completed
    cycle.record("run_pindle", True)
    assert not cycle.completed
    cycle.record("run_trav", True, returned_a5=False)
    assert not cycle.completed


def test_combined_cycle_completes_only_after_confirmed_return():
    cycle = RunCycle(["run_pindle", "run_trav"])
    cycle.record("run_pindle", True)
    cycle.record("run_trav", True, returned_a5=True)
    assert cycle.completed


@pytest.mark.parametrize("route", ["run_pindle", "run_trav"])
def test_failed_or_unproven_route_never_completes(route):
    for result in (False, None, 1, "yes"):
        cycle = RunCycle([route])
        cycle.record(route, result, returned_a5=True)
        assert not cycle.completed


def test_kp_only_and_no_duplicate_or_foreign_results():
    cycle = RunCycle(["run_pindle"])
    cycle.record("run_pindle", True)
    assert cycle.completed
    with pytest.raises(ValueError):
        cycle.record("run_pindle", True)
    with pytest.raises(ValueError):
        cycle.record("run_trav", True)


def test_legacy_persistent_cadence_counts_combined_as_one(tmp_path):
    from cn_state import CNState
    state = CNState(tmp_path / "state.json")
    cycle = RunCycle(["run_pindle", "run_trav"])
    cycle.record("run_pindle", True)
    state.finish(route_completed=cycle.completed, failed=False, exited=True)
    assert state.completed_routes == 0
    cycle.record("run_trav", True, returned_a5=True)
    state.finish(route_completed=cycle.completed, failed=False, exited=True)
    assert state.completed_routes == 1
