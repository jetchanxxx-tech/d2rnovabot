"""Run actual town/startup methods without game hooks, screenshots or input."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1] / "src"


def load_method(relative_path, class_name, method_name, namespace):
    source = ROOT / relative_path
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == method_name)
    method.decorator_list = []
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
    return namespace[method_name]


class TownSpawnRules(unittest.TestCase):
    def startup(self, location, *, cn_enabled=True, capture_error=None, save_result=True, act="a5_town_start"):
        self.bot = MagicMock()
        self.bot._town_manager.wait_for_town_spawn.return_value = location
        self.bot._town_manager.get_act_from_location.return_value = act
        config = SimpleNamespace(cn={"enabled": cn_enabled}, char={"enable_no_pickup": False})
        self.ns = {name: MagicMock() for name in (
            "view", "belt", "is_visible", "ScreenObjects", "wait_until_hidden",
            "Logger", "cv2", "grab", "time", "os", "safe_exit", "CNCorpseState",
        )}
        self.ns["time"].strftime.return_value = "20261126_160000"
        self.ns["cv2"].imwrite.return_value = save_result
        self.ns["grab"].side_effect = capture_error
        self.ns["view"].recover_cn_corpse.return_value = False
        self.ns["is_visible"].return_value = False
        self.ns["CNCorpseState"].return_value.pending = False
        self.ns["Location"] = SimpleNamespace(A5_TOWN_START="a5_town_start", A5_WP="a5_wp")
        self.ns["Config"] = lambda: config
        fn = load_method("bot.py", "Bot", "on_start_from_town", self.ns)
        fn(self.bot)

    def assert_no_game_actions(self):
        self.ns["view"].recover_cn_corpse.assert_not_called()
        self.ns["view"].pickup_corpse.assert_not_called()
        self.ns["view"].enable_no_pickup.assert_not_called()
        self.ns["belt"].fill_up_belt_from_inventory.assert_not_called()
        self.bot._char.discover_capabilities.assert_not_called()
        self.bot._game_stats.log_exp.assert_not_called()
        self.bot.trigger_or_stop.assert_not_called()
        self.bot.stop.assert_called_once_with()

    def test_missing_town_stops_before_corpse_skills_or_maintenance(self):
        self.startup(None)
        self.assert_no_game_actions()
        self.ns["Logger"].error.assert_called()
        self.ns["grab"].assert_called_once_with(force_new=True)
        path = self.ns["cv2"].imwrite.call_args.args[0]
        self.assertIn("town_spawn_unrecognized", path)
        self.assertTrue(path.endswith(".png"))

    def test_false_town_stops_instead_of_entering_maintenance(self):
        self.startup(False)
        self.assert_no_game_actions()

    def test_missing_town_stops_upstream_mode_too(self):
        self.startup(None, cn_enabled=False)
        self.assert_no_game_actions()

    def test_capture_failure_cannot_resume_unknown_town(self):
        self.startup(None, capture_error=RuntimeError("capture failed"))
        self.assert_no_game_actions()
        self.ns["Logger"].warning.assert_called()

    def test_write_failure_cannot_resume_unknown_town(self):
        self.startup(None, save_result=False)
        self.assert_no_game_actions()
        self.ns["Logger"].warning.assert_called()

    def test_confirmed_town_keeps_existing_startup(self):
        self.startup("a5_town_start")
        self.bot.stop.assert_not_called()
        self.bot._char.discover_capabilities.assert_called_once()
        self.bot._game_stats.log_exp.assert_called_once()
        self.bot.trigger_or_stop.assert_called_once_with("maintenance")
        self.ns["cv2"].imwrite.assert_not_called()

    def test_non_a5_start_stops_without_any_town_navigation(self):
        self.startup("a3_town_start", act="a3_town_start")
        self.ns["safe_exit"].assert_called_once_with(1)
        self.bot._town_manager.go_to_act.assert_not_called()
        self.bot._trav.verify_a5.assert_not_called()
        self.ns["view"].recover_cn_corpse.assert_not_called()
        self.bot._char.discover_capabilities.assert_not_called()
        self.bot.trigger_or_stop.assert_not_called()


class LocationRules(unittest.TestCase):
    def setUp(self):
        self.location = type("Location", (), {f"A{i}_TOWN_START": f"a{i}_town_start" for i in range(1, 6)})
        self.resolve = load_method("town/town_manager.py", "TownManager", "get_act_from_location", {"Location": self.location})

    def test_missing_and_invalid_locations_return_none(self):
        for location in (None, False, 123, "", "unknown"):
            with self.subTest(location=location):
                self.assertIsNone(self.resolve(location))

    def test_recognized_markers_and_npc_locations_keep_mapping(self):
        for act in range(1, 6):
            for location in (f"A{act}_TOWN_0", f"a{act}_town_start", f"a{act}_npc"):
                with self.subTest(location=location):
                    self.assertEqual(self.resolve(location), f"a{act}_town_start")

    def test_unknown_location_never_attempts_resurrection_input(self):
        manager = MagicMock()
        fn = load_method("town/town_manager.py", "TownManager", "resurrect", {
            "Location": self.location,
            "TownManager": SimpleNamespace(get_act_from_location=self.resolve),
        })
        self.assertFalse(fn(manager, None))
        manager._acts.__getitem__.assert_not_called()


if __name__ == "__main__":
    unittest.main()
