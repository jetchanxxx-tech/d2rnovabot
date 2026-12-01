"""Pure target HUD replay: real boss/minion frames plus explicitly synthetic HP variants."""
import os
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
from cn_support import CNProfile
from cn_combat import PindleEvidence

class PindleTargetHUD(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = CNProfile()
        cls.boss = cv2.imread(str(ROOT.parent / "runtime/captures/cal-pindle-boss-full-20261125.png"))
        cls.minion = cv2.imread(str(ROOT.parent / "runtime/captures/cal-pindle-minion-low-20261125.png"))
        cls.none = cv2.imread(str(ROOT.parent / "runtime/captures/cal-pindle-no-title-20261125.png"))

    def test_actual_named_boss_is_full_health_not_generic_minion(self):
        result = self.profile.pindle_target(self.boss)
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "暴躁外皮")
        self.assertGreaterEqual(result["name_score"], .99)
        self.assertEqual(result["health"], 1.0)

    def test_actual_minion_and_absent_title_are_not_boss_health_or_death(self):
        self.assertIsNone(self.profile.pindle_target(self.minion))
        self.assertIsNone(self.profile.pindle_target(self.none))

    def test_synthetic_half_and_zero_bar_require_the_same_boss_name(self):
        gray = cv2.cvtColor(self.boss, cv2.COLOR_BGR2GRAY)
        for fraction in (0, .5):
            frame = self.boss.copy()
            left = 594 + int(92 * fraction)
            changed = frame[20:43, left:686]
            glyphs = gray[20:43, left:686] > 140
            changed[~glyphs] = (0, 0, 0)
            result = self.profile.pindle_target(frame)
            self.assertIsNotNone(result)
            self.assertAlmostEqual(result["health"], fraction, delta=.02)
        self.assertIsNone(self.profile.pindle_target(self.none))

    def test_right_mouse_attack_requires_actual_selected_nova_icon(self):
        self.assertTrue(self.profile.visible("nova_selected", self.boss))
        changed = self.boss.copy()
        changed[673:714, 664:705] = 0
        self.assertFalse(self.profile.visible("nova_selected", changed))

    def test_missing_corrupted_or_wrong_size_image_is_unknown_not_zero(self):
        for image in (None, np.zeros((20, 20, 3), np.uint8), self.boss.astype(float)):
            self.assertIsNone(self.profile.pindle_target(image))

class LockedTargetEvidence(unittest.TestCase):
    """Synthetic transition contracts, not evidence of an actual kill."""
    def sequence(self, *, low=.1, armed=True, valid=True):
        evidence = PindleEvidence()
        if armed:
            evidence.arm(1.0)
        evidence.observe({"health": .7 if low < .7 else 1.0}, holding=True, skill_selected=valid, now=0)
        evidence.observe({"health": low}, holding=True, skill_selected=valid, now=.2)
        for index in range(8):
            evidence.observe(None, holding=True, skill_selected=valid, now=1 + index * .1)
        return evidence

    def test_exact_lock_low_health_and_stable_removal_are_all_required(self):
        self.assertTrue(self.sequence().confirmed(now=2))
        self.assertFalse(self.sequence(armed=False).confirmed(now=2))
        self.assertFalse(self.sequence(low=1).confirmed(now=2))
        self.assertFalse(self.sequence(valid=False).confirmed(now=2))

    def test_damage_trajectory_does_not_require_sampling_the_last_damage_frame(self):
        self.assertTrue(self.sequence(low=29/92).confirmed(now=2))
        self.assertFalse(self.sequence(low=.6).confirmed(now=2))

    def test_temporary_missing_hud_is_not_kill(self):
        evidence = self.sequence()
        evidence.observe({"health": .1}, holding=True, skill_selected=True, now=1.8)
        self.assertFalse(evidence.confirmed(now=2))

    def test_released_input_or_invalid_hud_invalidates_lock_evidence(self):
        evidence = self.sequence()
        evidence.observe(None, holding=False, skill_selected=True, now=1.8)
        self.assertFalse(evidence.confirmed(now=2))

    def test_few_missing_frames_or_short_interval_cannot_confirm(self):
        evidence = PindleEvidence()
        evidence.arm(1.0)
        evidence.observe({"health": .1}, holding=True, skill_selected=True, now=0)
        evidence.observe(None, holding=True, skill_selected=True, now=1)
        self.assertFalse(evidence.confirmed(now=2))
        for _ in range(10):
            evidence.observe(None, holding=True, skill_selected=True, now=1.1)
        self.assertFalse(evidence.confirmed(now=1.2))

if __name__ == "__main__":
    unittest.main()
