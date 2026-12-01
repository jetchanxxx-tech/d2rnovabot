"""Exercise actual CN accounting/recovery without game input or real threads."""
import ast
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "botty-cn/src"))
from cn_runs import RunCycle
from cn_state import CNState


def load_class(filename, name, namespace):
    tree = ast.parse((ROOT / "botty-cn/src" / filename).read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    module = ast.fix_missing_locations(ast.Module(body=[future, cls], type_ignores=[]))
    exec(compile(module, filename, "exec"), namespace)
    return namespace[name]


class Stopped(Exception):
    pass


def stop(code=0):
    raise Stopped(code)


def config():
    return SimpleNamespace(cn={"enabled": True, "stop_at_route": None}, general={
        "max_consecutive_fails": 3, "max_game_length_s": 360,
        "info_screenshots": False, "restart_d2r_when_stuck": False,
        "max_runtime_before_break_m": 0, "break_length_m": 0,
        "randomize_runs": False, "discord_status_count": 0, "name": "BottyCN",
        "discord_log_chicken": False,
    })


def stats_for(cfg):
    cls = load_class("game_stats.py", "GameStats", {
        "Messenger": lambda: SimpleNamespace(enabled=False), "time": time,
        "Logger": Mock(), "Config": lambda: cfg,
    })
    stats = cls()
    stats._save_stats_to_file = lambda: None  # Replace unrelated stats-file I/O.
    return stats


def bot_for(path, stats, cfg, *, started=True):
    cls = load_class("bot.py", "Bot", {
        "Config": lambda: cfg, "Logger": Mock(), "RunCycle": RunCycle,
        "safe_exit": stop, "set_pause_state": lambda *args: None,
        "view": SimpleNamespace(save_and_exit=lambda: True),
        "copy": lambda value: value.copy(),
    })
    bot = cls.__new__(cls)
    bot._game_stats = stats
    bot._cn_state = CNState(path)
    bot._cn_cycle = RunCycle(["run_pindle"])
    bot._cn_route_complete = False
    bot._cn_game_started = started
    bot._cn_game_accounted = False
    bot._stopping = False
    bot._do_runs_reset = {"run_pindle": True}
    bot.events = []
    bot.trigger_or_stop = lambda *args, **kwargs: bot.events.append((args, kwargs))
    return bot


@pytest.mark.parametrize("completed,failed,exited,want_finished,want_completed", [
    (False, True, True, 1, 0),
    (True, True, True, 1, 0),
    (True, False, True, 1, 1),
    (False, False, True, 1, 0),
    (True, False, False, 0, 0),
])
def test_finished_games_are_separate_from_success_and_kill_evidence(
        tmp_path, completed, failed, exited, want_finished, want_completed):
    state = CNState(tmp_path / "state.json")
    state.finish(route_completed=completed, failed=failed, exited=exited, kill_confirmed=True)
    loaded = CNState(state.path)
    assert loaded.finished_games == want_finished
    assert loaded.completed_routes == want_completed
    assert loaded.confirmed_kills == want_completed


def test_twentieth_game_can_be_a_failure_and_maintenance_survives_reload(tmp_path):
    state = CNState(tmp_path / "state.json")
    for _ in range(19):
        state.finish(route_completed=True, failed=False, exited=True)
    assert not state.due
    state.finish(route_completed=False, failed=True, exited=True)
    state = CNState(state.path)
    assert state.finished_games == 20 and state.completed_routes == 19
    assert state.due
    state.maintained()
    loaded = CNState(state.path)
    assert not loaded.due
    assert loaded.last_finished_maintenance == 20
    assert loaded.last_maintenance == 19


@pytest.mark.parametrize("old", [
    {"completed_routes": 2556, "last_maintenance": 2540},
    {"schema_version": 2, "completed_routes": 2556, "last_maintenance": 2540,
     "confirmed_kills": 11, "last_confirmed_maintenance": 11},
])
def test_old_state_retains_pending_cadence_without_inventing_historical_failures(tmp_path, old):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    state = CNState(path)
    assert state.finished_games == 2556
    assert state.last_finished_maintenance == 2540
    assert state.confirmed_kills == old.get("confirmed_kills", 0)
    for _ in range(4):
        state.finish(route_completed=False, failed=True, exited=True)
    loaded = CNState(path)
    assert loaded.finished_games == 2560 and loaded.completed_routes == 2556
    assert loaded.due


@pytest.mark.parametrize("payload", [[], {"schema_version": 3, "completed_routes": 0},
    {"schema_version": 3, "completed_routes": 1, "last_maintenance": 0,
     "confirmed_kills": 0, "last_confirmed_maintenance": 0,
     "finished_games": 0, "last_finished_maintenance": 0}])
def test_corrupt_state_is_not_reset(tmp_path, payload):
    path = tmp_path / "state.json"
    raw = json.dumps(payload)
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        CNState(path)
    assert path.read_text(encoding="utf-8") == raw


@pytest.mark.parametrize("previous_failures", [0, 1, 2])
def test_normal_failed_exit_counts_once_and_third_failure_does_not_start_next_game(
        tmp_path, previous_failures):
    cfg = config()
    stats = stats_for(cfg)
    stats.log_start_game()
    stats._consecutive_runs_failed = previous_failures
    bot = bot_for(tmp_path / "state.json", stats, cfg)
    bot.on_end_game(failed=True)
    assert CNState(bot._cn_state.path).finished_games == 1
    assert stats.get_consecutive_runs_failed() == previous_failures + 1
    assert bot._cn_game_accounted
    # Controller recovery must not count a normally saved failure a second time.
    assert bot._cn_finish_game(failed=True, exited=True) is False
    assert CNState(bot._cn_state.path).finished_games == 1
    assert stats.get_consecutive_runs_failed() == previous_failures + 1
    if previous_failures == 2:
        assert bot._stopping and bot.events == []
    else:
        assert bot.events == [(("init",), {})]


def test_success_resets_failure_streak_and_combined_routes_count_one_game(tmp_path):
    cfg = config()
    stats = stats_for(cfg)
    stats.log_start_game()
    stats._consecutive_runs_failed = 2
    bot = bot_for(tmp_path / "state.json", stats, cfg)
    bot._cn_cycle = RunCycle(["run_trav", "run_pindle"])
    bot._cn_cycle.record("run_trav", True, returned_a5=True)
    bot._cn_cycle.record("run_pindle", True)
    bot.on_end_game()
    assert stats.get_consecutive_runs_failed() == 0
    assert bot._cn_state.finished_games == 1
    assert bot._cn_state.completed_routes == 1
    assert bot._cn_state.confirmed_kills == 0


def controller_for(tmp_path, outcomes, *, recovered=True):
    cfg = config()
    stats = stats_for(cfg)
    outcomes = iter(outcomes)
    created = []

    def factory(game_stats):
        outcome = next(outcomes)
        bot = bot_for(tmp_path / "state.json", game_stats, cfg,
                      started=outcome != "not_created")
        bot.outcome = outcome

        def start():
            stats.log_start_game()
            if outcome == "success":
                bot._cn_cycle.record("run_pindle", True)
                bot._cn_finish_game(failed=False, exited=True)
                bot.stop()
        bot.start = start
        created.append(bot)
        return bot

    class Worker:
        def __init__(self, *, target):
            self.target = target
        def start(self):
            self.target()
        def is_alive(self):
            return created[-1].outcome in ("death", "chicken", "timeout")
        def join(self):
            pass

    death = SimpleNamespace(set_callback=lambda *args: None,
        died=lambda: created[-1].outcome == "death", reset_death_flag=lambda: None,
        _last_death_screenshot=None)
    health = SimpleNamespace(set_callback=lambda *args: None,
        did_chicken=lambda: created[-1].outcome == "chicken", reset_chicken_flag=lambda: None,
        _last_chicken_screenshot=None)
    namespace = {
        "Config": lambda: cfg, "Bot": factory, "Logger": Mock(), "safe_exit": stop,
        "Messenger": lambda: SimpleNamespace(enabled=False),
        "threading": SimpleNamespace(Thread=Worker), "kill_thread": lambda *args: None,
        "time": SimpleNamespace(sleep=lambda *args: None),
    }
    cls = load_class("game_controller.py", "GameController", namespace)
    controller = cls()
    controller.game_stats = stats
    controller.death_manager, controller.health_manager = death, health
    controller.game_recovery = SimpleNamespace(go_to_hero_selection=lambda: recovered)
    original_length = stats.get_current_game_length
    stats.get_current_game_length = lambda: (
        361 if created[-1].outcome == "timeout" else original_length())
    return controller, created, stats


@pytest.mark.parametrize("outcomes", [
    ["worker", "worker", "worker"],
    ["death", "chicken", "timeout"],
    ["worker", "worker", "success", "worker", "worker", "worker"],
])
def test_recovery_counts_failed_games_and_stops_before_creating_after_third_failure(
        tmp_path, outcomes):
    controller, created, stats = controller_for(tmp_path, outcomes)
    with pytest.raises(Stopped) as result:
        controller.run_bot()
    assert result.value.args == (1,)
    assert len(created) == len(outcomes)
    assert stats.get_consecutive_runs_failed() == 3
    loaded = CNState(tmp_path / "state.json")
    assert loaded.finished_games == len(outcomes)
    assert loaded.completed_routes == outcomes.count("success")
    assert stats._runs_failed == len(outcomes) - outcomes.count("success")


@pytest.mark.parametrize("restart_enabled", [False, True])
def test_unverified_recovery_stops_without_counting_an_ended_game(tmp_path, restart_enabled):
    controller, created, stats = controller_for(tmp_path, ["worker"], recovered=False)
    controller.run_bot.__globals__["Config"]().general["restart_d2r_when_stuck"] = restart_enabled
    with pytest.raises(Stopped):
        controller.run_bot()
    assert len(created) == 1
    assert CNState(tmp_path / "state.json").finished_games == 0
    assert stats._runs_failed == 0


def test_create_game_failures_do_not_increment_maintenance_games(tmp_path):
    controller, created, stats = controller_for(tmp_path, ["not_created"] * 3)
    with pytest.raises(Stopped):
        controller.run_bot()
    assert len(created) == 3
    assert stats.get_consecutive_runs_failed() == 3
    assert CNState(tmp_path / "state.json").finished_games == 0


def test_accounting_write_failure_stops_instead_of_recovering_and_counting_twice(tmp_path):
    cfg = config()
    stats = stats_for(cfg)
    stats.log_start_game()
    bot = bot_for(tmp_path / "state.json", stats, cfg)
    bot._cn_state._save = Mock(side_effect=PermissionError("state write denied"))
    with pytest.raises(Stopped):
        bot._cn_finish_game(failed=True, exited=True)
    assert not bot._cn_state.path.exists()
    assert stats._runs_failed == 0


def test_gui_displays_maintenance_games_including_failure_not_success_only(tmp_path):
    state = CNState(tmp_path / "cn-state.json")
    for _ in range(19):
        state.finish(route_completed=True, failed=False, exited=True)
    state.finish(route_completed=False, failed=True, exited=True)
    cls = load_class("cn_gui.py", "Panel", {
        "CNState": CNState, "time": SimpleNamespace(monotonic=lambda: 10), "json": json,
    })
    panel = cls.__new__(cls)
    panel.destroyed = False
    panel.tails = []
    panel.events = SimpleNamespace(read=lambda: [])
    panel.process = None
    panel.last_summary = 0
    panel.log_dir = tmp_path
    panel.summary = Mock()
    panel.root = SimpleNamespace(after=lambda *args: None)
    panel._refresh_buttons = lambda: None
    panel._tick()
    text = panel.summary.set.call_args.args[0]
    assert "累计完成并保存轮数：19" in text
    assert "维护计数（含失败局）：20" in text
    assert "距下次20局维护：0" in text


def test_created_game_is_registered_before_corpse_recovery_can_fail(tmp_path):
    cfg = config()
    stats = stats_for(cfg)
    bot = bot_for(tmp_path / "state.json", stats, cfg, started=False)
    namespace = bot.on_create_game.__globals__
    namespace.update({
        "wait_until_visible": lambda *args: SimpleNamespace(valid=True, name="MAIN_MENU_TOP_LEFT"),
        "ScreenObjects": SimpleNamespace(MainMenu="menu"),
        "main_menu": SimpleNamespace(start_game=lambda: True),
    })
    namespace["view"].move_to_corpse = Mock(side_effect=RuntimeError("corpse recovery failed"))
    with pytest.raises(RuntimeError, match="corpse recovery failed"):
        bot.on_create_game()
    assert bot._cn_game_started


def test_attaching_to_existing_town_registers_game_before_maintenance(tmp_path):
    cfg = config()
    stats = stats_for(cfg)
    bot = bot_for(tmp_path / "state.json", stats, cfg, started=False)
    bot._town_manager = SimpleNamespace(wait_for_town_spawn=lambda: "a5_town_start",
        get_act_from_location=lambda *args: "a5_town_start")
    namespace = bot.on_start_from_town.__globals__
    namespace["Location"] = SimpleNamespace(A3_TOWN_START="a3_town_start", A5_TOWN_START="a5_town_start")
    namespace["view"].recover_cn_corpse = Mock(side_effect=RuntimeError("corpse recovery failed"))
    with pytest.raises(RuntimeError, match="corpse recovery failed"):
        bot.on_start_from_town()
    assert bot._cn_game_started
