"""Structural regression for the live fault fixture; never imports UI modules."""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().with_name("cn_merc_death_smoke.py")


class FixtureSafety(unittest.TestCase):
    def setUp(self):
        self.tree = ast.parse(SOURCE.read_text(encoding="utf-8-sig"))
        self.calls = [n for n in ast.walk(self.tree) if isinstance(n, ast.Call)]

    def lines(self, name):
        return [n.lineno for n in self.calls if isinstance(n.func, ast.Attribute) and n.func.attr == name]

    def test_monitor_is_running_before_the_portal_approach(self):
        self.assertTrue(self.lines("start"))
        self.assertLess(min(self.lines("start")), min(self.lines("approach")))

    def test_actual_pindle_scene_is_waited_for_before_buffs(self):
        waits = [n for n in self.calls if isinstance(n.func, ast.Attribute)
                 and n.func.attr == "search_and_wait" and n.args
                 and isinstance(n.args[0], ast.List)
                 and [e.value for e in n.args[0].elts] == ["PINDLE_0", "PINDLE_1"]]
        self.assertEqual(len(waits), 1)
        self.assertLess(min(self.lines("approach")), waits[0].lineno)
        buffs = self.lines("pre_buff") or self.lines("_cast_cn")
        self.assertLess(waits[0].lineno, min(buffs))

    def test_failed_dangerous_fixture_recovers_after_stopping_monitor(self):
        handlers = [n for n in ast.walk(self.tree) if isinstance(n, ast.ExceptHandler)]
        recovery = [h for h in handlers if any(isinstance(n, ast.Call) and
                    isinstance(n.func, ast.Attribute) and n.func.attr == "go_to_hero_selection"
                    for n in ast.walk(h))]
        self.assertEqual(len(recovery), 1)
        calls = [n for n in ast.walk(recovery[0]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        stops = [n.lineno for n in calls if n.func.attr == "stop_monitor"]
        joins = [n.lineno for n in calls if n.func.attr == "join"]
        exits = [n.lineno for n in calls if n.func.attr == "go_to_hero_selection"]
        self.assertTrue(stops)
        self.assertTrue(joins)
        self.assertLess(min(stops), min(exits))
        self.assertLess(min(joins), min(exits))
        source = ast.get_source_segment(SOURCE.read_text(encoding="utf-8-sig"), recovery[0])
        self.assertIn("not stop.is_set()", source, "F12 must stop fixture inputs immediately")


class PlayerDeathFixtureSafety(unittest.TestCase):
    def setUp(self):
        path = SOURCE.with_name("cn_player_death_fixture.py")
        self.assertTrue(path.exists(), "bounded player-death fixture is missing")
        self.source = path.read_text(encoding="utf-8-sig")
        self.tree = ast.parse(self.source)
        self.calls = [n for n in ast.walk(self.tree) if isinstance(n, ast.Call)]

    def test_explicit_death_opt_in_and_pre_entry_equipment_check(self):
        self.assertIn("--allow-player-death", self.source)
        calls = lambda name: [n.lineno for n in self.calls if isinstance(n.func, ast.Attribute) and n.func.attr == name]
        self.assertLess(min(calls("recover_cn_corpse")), min(calls("approach")))
        self.assertLess(min(calls("start")), min(calls("approach")))
        self.assertNotIn("pre_buff", self.source, "fault preparation must not add thunder-storm kills")

    def test_exception_stops_monitor_before_original_recovery(self):
        handlers = [n for n in ast.walk(self.tree) if isinstance(n, ast.ExceptHandler)]
        selected = [h for h in handlers if any(isinstance(n, ast.Attribute) and n.attr == "go_to_hero_selection" for n in ast.walk(h))]
        self.assertEqual(len(selected), 1)
        text = ast.get_source_segment(self.source, selected[0])
        self.assertIn("not stop.is_set()", text)
        self.assertLess(text.index("stop_monitor"), text.index("go_to_hero_selection"))
        self.assertLess(text.index("join"), text.index("go_to_hero_selection"))

    def test_preparation_is_not_reported_as_health_protection_acceptance(self):
        self.assertIn("intentional_player_death_preparation_not_health_acceptance", self.source)
        self.assertIn("fixture_deadline", self.source)
        self.assertIn("terminal.png", self.source)


if __name__ == "__main__":
    unittest.main()
