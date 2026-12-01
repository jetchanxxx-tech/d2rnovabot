"""Bounded standalone runs must stop only after a verified save/exit boundary."""
import ast
import sys
import tempfile
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import Mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cn_state import CNState
from cn_runs import RunCycle

class Stopped(Exception):
    pass

class BoundedRuns(unittest.TestCase):
    def setup_flow(self, directory, *, exit_ok=True, menu_ok=True, limit=1, route_ok=True):
        source = ROOT / "src/bot.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Bot")
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "on_end_game")
        account = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_cn_finish_game")
        state = CNState(Path(directory) / "state.json")
        bot = SimpleNamespace(_cn_state=state, _cn_route_complete=route_ok,
                              _game_stats=SimpleNamespace(log_end_game=Mock(), get_consecutive_runs_failed=lambda: 0),
                              _cn_game_started=True, _cn_game_accounted=False,
                              _do_runs_reset={}, trigger_or_stop=Mock())
        bot._cn_cycle = RunCycle(["run_pindle"])
        bot._cn_cycle.record("run_pindle", route_ok)
        cfg = SimpleNamespace(cn={"enabled":True, "stop_at_route":limit},
                              general={"info_screenshots":False, "max_runtime_before_break_m":0, "break_length_m":0, "randomize_runs":False, "max_consecutive_fails":3})
        stop = Mock(side_effect=Stopped())
        ns = {"Config":lambda:cfg, "RunCycle":RunCycle, "set_pause_state":Mock(),
              "view":SimpleNamespace(save_and_exit=Mock(return_value=exit_ok)),
              "wait_until_visible":Mock(return_value=SimpleNamespace(valid=menu_ok)),
              "ScreenObjects":SimpleNamespace(MainMenu="menu"), "Logger":Mock(),
              "safe_exit":stop, "copy":lambda value:value.copy()}
        exec(compile(ast.Module(body=[account, fn], type_ignores=[]), str(source), "exec"), ns)
        bot._cn_finish_game = MethodType(ns[account.name], bot)
        return ns[fn.name], bot, stop

    def test_target_route_stops_before_creating_another_game(self):
        with tempfile.TemporaryDirectory() as directory:
            fn, bot, stop = self.setup_flow(directory)
            with self.assertRaises(Stopped):
                fn(bot)
            self.assertEqual(bot._cn_state.completed_routes, 1)
            stop.assert_called_once_with(0)
            bot.trigger_or_stop.assert_not_called()

    def test_unverified_save_exit_never_becomes_successful_bounded_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            fn, bot, stop = self.setup_flow(directory, exit_ok=False)
            with self.assertRaisesRegex(RuntimeError, "cn_save_exit_unverified"):
                fn(bot)
            self.assertEqual(bot._cn_state.completed_routes, 0)
            stop.assert_not_called()

    def test_unverified_character_selection_never_becomes_successful_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            fn, bot, stop = self.setup_flow(directory, menu_ok=False)
            with self.assertRaisesRegex(RuntimeError, "cn_bounded_stop_menu_unverified"):
                fn(bot)
            stop.assert_not_called()

    def test_failed_route_does_not_satisfy_route_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            fn, bot, stop = self.setup_flow(directory, route_ok=False)
            fn(bot, failed=True)
            self.assertEqual(bot._cn_state.completed_routes, 0)
            stop.assert_not_called()
            bot.trigger_or_stop.assert_called_once_with("init")

if __name__ == "__main__":
    unittest.main()
