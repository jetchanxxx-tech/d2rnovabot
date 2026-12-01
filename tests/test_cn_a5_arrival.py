"""Replay the reported A5 failure images, never capture/control the game."""
import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import cv2

ROOT = Path(__file__).resolve().parents[1]
CN = ROOT / "botty-cn"
sys.path.insert(0, str(CN / "src"))
SCENES = CN / "log/screenshots/info"
POSITIVE_NAMES = (
    "cn-vision-town-transfer-a5-arrival-20261129-033150-033813.png",
    "cn-vision-town-transfer-a5-arrival-20261129-051901-157047.png",
    "cn-vision-town-transfer-a5-arrival-20261129-052833-238085.png",
    "cn-vision-trav-return-fallback-a5-unproven-20261129-052835-157732.png",
)


@unittest.skipUnless(all((SCENES / name).is_file() for name in POSITIVE_NAMES),
                     "requires the local reported failure evidence")
class A5ArrivalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_cwd = Path.cwd()
        os.chdir(CN)
        import template_finder
        cls.finder = template_finder
        cls.convert = template_finder.convert_screen_to_monitor
        template_finder.convert_screen_to_monitor = lambda point: point

    @classmethod
    def tearDownClass(cls):
        cls.finder.convert_screen_to_monitor = cls.convert
        os.chdir(cls.old_cwd)

    def verify(self, frames):
        tree = ast.parse((CN / "src/town/town_manager.py").read_text(encoding="utf-8"))
        manager = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                       and node.name == "TownManager")
        method = next(node for node in manager.body if isinstance(node, ast.FunctionDef)
                      and node.name == "verify_a5")
        elapsed = [0.0]

        def clock():
            elapsed[0] += 3.0
            return elapsed[0]

        images = iter(frames)
        last = frames[-1]
        grab = Mock(side_effect=lambda **kwargs: next(images, last))
        finish = Mock(return_value=True)
        diagnostic = Mock()
        namespace = {
            "Config": lambda: SimpleNamespace(cn={"enabled": True}),
            "CN_TOWN_MIN_SCORE": .90,
            "time": SimpleNamespace(monotonic=clock),
            "grab": grab,
            "template_finder": self.finder,
            "view": SimpleNamespace(return_to_play=finish),
            "wait": lambda seconds: None,
            "save_scene_diagnostic": diagnostic,
            "Logger": Mock(),
        }
        exec(compile(ast.Module(body=[method], type_ignores=[]), "town_manager.py", "exec"), namespace)
        result = namespace["verify_a5"](SimpleNamespace())
        return result, grab.call_count, finish, diagnostic

    def test_reported_a5_views_are_accepted_with_two_new_frames(self):
        for first, second in zip(POSITIVE_NAMES, POSITIVE_NAMES[1:]):
            with self.subTest(first=first):
                frames = [cv2.imread(str(SCENES / name)) for name in (first, second)]
                result, captures, finish, diagnostic = self.verify(frames)
                self.assertTrue(result, first)
                self.assertEqual(captures, 2)
                finish.assert_called_once()
                diagnostic.assert_not_called()

    def test_a3_and_trav_are_not_accepted_as_a5(self):
        negatives = [CN / "assets/cn_a3/portal-arrival.png",
                     SCENES / "cn-council-landing-1.png"]
        for path in negatives:
            with self.subTest(path=path.name):
                result, _, finish, diagnostic = self.verify([cv2.imread(str(path))])
                self.assertFalse(result)
                finish.assert_not_called()
                diagnostic.assert_called_once()

    def test_one_positive_frame_cannot_authorize_a5_arrival(self):
        positive = cv2.imread(str(SCENES / POSITIVE_NAMES[-1]))
        negative = cv2.imread(str(CN / "assets/cn_a3/portal-arrival.png"))
        result, _, finish, _ = self.verify([positive, negative])
        self.assertFalse(result)
        finish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
