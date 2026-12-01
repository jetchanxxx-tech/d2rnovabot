"""Exercise the real Nova loop with a virtual clock; never import/send game input."""
import ast
import configparser
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def wait(self, duration):
        self.now += duration


class NovaCadence(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.events = []
        self.keyboard = SimpleNamespace(**{
            name: Mock(side_effect=lambda key, name=name: self.events.append((name, key, self.clock.now)))
            for name in ("press", "release", "send")
        })
        self.upstream = Mock()
        base = type("NovaSorc", (), {"_nova": lambda obj, duration: self.upstream(duration)})
        tree = ast.parse((ROOT / "src/char/sorceress/cn_nova_sorc.py").read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CNNovaSorc")
        cls.body = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in ("_nova", "move")]
        namespace = {"NovaSorc": base, "time": self.clock, "keyboard": self.keyboard,
                     "wait": self.clock.wait, "Logger": SimpleNamespace(debug=Mock()),
                     "mouse": SimpleNamespace(move=Mock()),
                     "Config": lambda: SimpleNamespace(cn={"quick_cast": True}, char={"teleport":"f"})}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(ROOT), "exec"), namespace)
        self.namespace = namespace
        self.char = namespace["CNNovaSorc"]()
        self.char._skill_hotkeys = {"nova": "a"}
        self.char._cast_duration = .33
        self.char._cn_in_town = False

    def test_short_pulses_preserve_8f_press_to_press_interval(self):
        self.char._nova(3.0)
        presses = [t for kind, key, t in self.events if kind == "press"]
        releases = [t for kind, key, t in self.events if kind == "release"]
        self.assertEqual(len(presses), 9)
        self.assertEqual(len(releases), len(presses))
        for down, up in zip(presses, releases):
            self.assertAlmostEqual(up - down, .04)
        for previous, current in zip(presses, presses[1:]):
            self.assertAlmostEqual(current - previous, .33)
        self.assertAlmostEqual(self.clock.now, 3.0)
        self.keyboard.send.assert_not_called()

    def test_two_second_budget_never_sends_truncated_pulse(self):
        self.char._nova(2.0)
        self.assertEqual(self.keyboard.press.call_count, 6)
        self.assertAlmostEqual(self.clock.now, 2.0)
        self.assertLessEqual(max(t for _, _, t in self.events), 2.0)

    def test_zero_budget_does_not_press(self):
        self.char._nova(0)
        self.assertEqual(self.events, [])

    def test_failed_hold_still_releases_the_key(self):
        self.namespace["wait"] = Mock(side_effect=RuntimeError("interrupted"))
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.char._nova(2)
        self.keyboard.release.assert_called_once_with("a")

    def test_non_quick_cast_still_delegates_to_upstream(self):
        self.namespace["Config"] = lambda: SimpleNamespace(cn={"quick_cast": False})
        self.char._nova(3)
        self.upstream.assert_called_once_with(3)
        self.assertEqual(self.events, [])

    def test_teleport_uses_short_press_instead_of_instant_send(self):
        self.char.move((600,340),force_tp=True)
        self.assertEqual([(kind,key) for kind,key,_ in self.events],[("press","f"),("release","f")])
        self.assertAlmostEqual(self.events[1][2]-self.events[0][2],.04)
        self.assertAlmostEqual(self.clock.now,.37)

    def test_interrupted_teleport_releases_key(self):
        self.namespace["wait"] = Mock(side_effect=[None,RuntimeError("interrupted")])
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            self.char.move((600,340),force_tp=True)
        self.keyboard.release.assert_called_once_with("f")

    def test_local_8f_and_14_second_council_leave_kp_duration_unchanged(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read([ROOT / "config/params.ini", ROOT / "config/custom.ini"], encoding="utf-8-sig")
        self.assertEqual(config.getint("char", "casting_frames"), 8)
        self.assertEqual(config.getfloat("char", "atk_len_trav"), 14.0)
        self.assertEqual(config.getfloat("char", "atk_len_pindle"), 3.0)


if __name__ == "__main__":
    unittest.main()
