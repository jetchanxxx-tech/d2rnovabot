"""CN neutral-screen recovery regression using actual frames; never sends UI input."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard
import mouse
for module, names in ((keyboard, ("send", "press", "release", "hook", "add_hotkey")),
                      (mouse, ("move", "click", "press", "release", "hook"))):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError("no UI input in replay")))
from logger import Logger
Logger._current_log_file_path = str(ROOT.parent / "runtime/verification/20261125-cn-tests/test_cn_view.log")
import screen
screen.monitor_roi = {"left": 0, "top": 0, "width": 1280, "height": 720}
screen.monitor_x_range = (0, 1279)
screen.monitor_y_range = (0, 719)
from ui import view
from ui_manager import ScreenObjects, detect_screen_object


class NeutralRecovery(unittest.TestCase):
    def frame(self, path):
        image = cv2.imread(str(ROOT / path))
        self.assertIsNotNone(image, path)
        return image

    def run_recovery(self, images):
        clock = [0.0]
        frames = iter(images)
        last = [None]
        def grab():
            last[0] = next(frames, last[0])
            return last[0]
        def wait(seconds, *args):
            clock[0] += max(seconds, 1.0)
        with (patch.object(view, "grab", side_effect=grab),
              patch.object(view.time, "time", side_effect=lambda: clock[0]),
              patch.object(view.time, "monotonic", side_effect=lambda: clock[0]),
              patch.object(view, "wait", side_effect=wait),
              patch.object(view.keyboard, "send") as send):
            result = view.return_to_play()
        return result, send, clock[0]

    def test_actual_neutral_cn_frame_is_not_treated_as_perpetually_dark(self):
        image = self.frame("../runtime/captures/cal-recovery-neutral-20261125.png")
        result, send, _ = self.run_recovery([image])
        self.assertTrue(result)
        send.assert_not_called()

    def test_actual_native_npc_menu_is_detected(self):
        for path in ("../runtime/captures/cal-recovery-qual-menu-20261125.png",
                     "../runtime/captures/cal-qual-native-menu-open-20261125.png"):
            with self.subTest(path=path):
                self.assertTrue(detect_screen_object(ScreenObjects.NPCMenu, self.frame(path)).valid)

    def test_native_cancel_does_not_match_neutral_inventory_or_combat(self):
        for path in ("../runtime/captures/cal-recovery-neutral-20261125.png",
                     "../runtime/captures/cal-kp-loot.png",
                     "../runtime/captures/cal-inventory-zero-gold.png",
                     "../runtime/captures/cal-save-exit.png"):
            with self.subTest(path=path):
                self.assertFalse(detect_screen_object(ScreenObjects.NPCMenu, self.frame(path)).valid)

    def test_actual_npc_menu_requires_one_escape_then_verifies_neutral(self):
        menu = self.frame("../runtime/captures/cal-recovery-qual-menu-20261125.png")
        neutral = self.frame("../runtime/captures/cal-recovery-neutral-20261125.png")
        result, send, _ = self.run_recovery([menu, neutral])
        self.assertTrue(result)
        send.assert_called_once_with("esc")

    def test_unknown_black_frame_is_not_accepted_as_neutral(self):
        result, send, elapsed = self.run_recovery([np.zeros((720, 1280, 3), np.uint8)])
        self.assertFalse(result)
        send.assert_not_called()
        self.assertGreaterEqual(elapsed, 5)

    def test_stuck_native_menu_times_out(self):
        result, _, elapsed = self.run_recovery([
            self.frame("../runtime/captures/cal-recovery-qual-menu-20261125.png")])
        self.assertFalse(result)
        self.assertGreaterEqual(elapsed, 5)

    def test_non_cn_dark_anchor_still_requires_escape(self):
        clock = [0.0]
        cfg = SimpleNamespace(cn={"enabled": False})
        with (patch.object(view, "Config", return_value=cfg),
              patch.object(view, "grab"),
              patch.object(view.time, "time", side_effect=lambda: clock[0]),
              patch.object(view.time, "monotonic", side_effect=lambda: clock[0]),
              patch.object(view, "wait", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)),
              patch.object(view, "list_visible_objects", return_value=[]),
              patch.object(view, "detect_screen_object", side_effect=[
                  SimpleNamespace(valid=True, name="GAMEBAR_ANCHOR_DARK"),
                  SimpleNamespace(valid=True, name="GAMEBAR_ANCHOR")]),
              patch.object(view.keyboard, "send") as send):
            self.assertTrue(view.return_to_play())
            send.assert_called_once_with("esc")


if __name__ == "__main__":
    unittest.main()
