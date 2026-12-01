"""Current CN death-overlay replay. No UI input or window detection."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import cv2

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard
import mouse

for module, names in (
    (keyboard, ("send", "press", "release", "hook", "add_hotkey")),
    (mouse, ("move", "click", "press", "release", "hook")),
):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError("no UI input in replay")))
from logger import Logger

Logger._current_log_file_path = str(ROOT.parent / "runtime/verification/test_cn_death.log")
import screen

screen.monitor_roi = {"left": 0, "top": 0, "width": 1280, "height": 720}
screen.monitor_x_range = (0, 1279)
screen.monitor_y_range = (0, 719)
from ui_manager import ScreenObjects, detect_screen_object


class DeathOverlay(unittest.TestCase):
    def frame(self, name):
        image = cv2.imread(str(ROOT.parent / "runtime/captures" / name))
        self.assertIsNotNone(image, name)
        return image

    def test_current_real_death_overlay_is_detected_by_production_screen_object(self):
        self.assertTrue(
            detect_screen_object(
                ScreenObjects.YouHaveDied, self.frame("cal-death-live-20261125.png")
            ).valid
        )

    def test_current_dark_interior_death_overlay_is_detected(self):
        match = detect_screen_object(ScreenObjects.YouHaveDied, self.frame("cal-death-dark-interior-20261125.png"))
        self.assertTrue(match.valid, f"production death detector missed dark background: {match.score}")

    def test_actual_different_dark_background_does_not_break_death_detection(self):
        self.assertTrue(detect_screen_object(ScreenObjects.YouHaveDied, self.frame("cal-death-dark-moving-20261125.png")).valid)

    def test_screen_object_forwards_declared_color_filter_to_matcher(self):
        with patch("ui_manager.template_finder.search") as search:
            detect_screen_object(ScreenObjects.YouHaveDied, self.frame("cal-death-dark-moving-20261125.png"))
        self.assertIs(search.call_args.kwargs.get("color_match"), ScreenObjects.YouHaveDied.color_match)

    def test_previous_real_death_overlay_remains_supported(self):
        self.assertTrue(
            detect_screen_object(
                ScreenObjects.YouHaveDied, self.frame("cal-character-dead.png")
            ).valid
        )

    def test_living_town_and_combat_do_not_match_death_overlay(self):
        for name in (
            "cal-merc-revived.png",
            "cal-kp-loot.png",
            "cal-qual-native-menu-open-20261125.png",
        ):
            with self.subTest(name=name):
                self.assertFalse(
                    detect_screen_object(ScreenObjects.YouHaveDied, self.frame(name)).valid
                )


if __name__ == "__main__":
    unittest.main()
