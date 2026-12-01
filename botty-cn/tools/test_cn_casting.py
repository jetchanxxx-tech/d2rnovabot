"""Test the actual CN subclass with all input mocked before import."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard
import mouse
for module, names in ((keyboard, ("send", "press", "release", "add_hotkey", "hook")),
                      (mouse, ("move", "click", "press", "release", "hook"))):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError("unmocked input")))
import char.sorceress.cn_nova_sorc as mod


class QuickCast(unittest.TestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(cn={"quick_cast": True}, char={"teleport": "f", "weapon_switch": "x",
            "battle_command": "1", "battle_orders": "2", "cta_available": True})
        self.kb = Mock()
        self.mouse = Mock()
        self.patches = [patch.object(mod, "Config", return_value=self.cfg), patch.object(mod, "set_panel_check_paused"), patch.object(mod.personal, "open"), patch.object(mod.common, "close"),
                        patch.object(mod, "keyboard", self.kb), patch.object(mod, "mouse", self.mouse),
                        patch.object(mod, "wait"), patch.object(mod.cv2, "imwrite"), patch.object(mod, "grab", return_value="frame")]
        for p in self.patches: p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patches)])
        self.char = mod.CNNovaSorc.__new__(mod.CNNovaSorc)
        self.char._cn_in_town = False
        self.char._cast_duration = 0.1
        self.char._skill_hotkeys = {"nova": "a", "energy_shield": "3", "thunder_storm": "4", "static_field": ""}
        self.char._cn_profile = Mock()
        self.char._cn_profile.visible.return_value = True

    def test_buff_key_is_held_for_game_frame_and_released(self):
        self.char._cast_cn("2")
        self.kb.press.assert_called_once_with("2")
        self.kb.release.assert_called_once_with("2")

    def test_pre_move_never_fires_quick_teleport_at_old_cursor(self):
        self.char.pre_move()
        self.kb.send.assert_not_called()
        self.mouse.click.assert_not_called()

    def test_teleport_moves_cursor_then_hotkey_without_right_click(self):
        self.char._cn_in_town = False
        events = []
        self.mouse.move.side_effect = lambda *a, **k: events.append("move")
        self.kb.send.side_effect = lambda k: events.append(k)
        self.char.move((12, 24))
        self.assertEqual(events, ["move", "f"])
        self.mouse.click.assert_not_called()

    def test_town_walk_does_not_attempt_teleport(self):
        self.char._cn_in_town = True
        self.char.walk = Mock()
        self.char.move((12, 24), force_move=True)
        self.char.walk.assert_called_once()
        self.kb.send.assert_not_called()

    def test_nova_uses_hotkey_not_selected_skill_right_click(self):
        with patch.object(mod.time, "monotonic", side_effect=[0, 0.05, 0.3]):
            self.char._nova(0.2)
        self.kb.send.assert_called_once_with("a")
        self.mouse.press.assert_not_called()
        self.mouse.click.assert_not_called()

    def test_stale_target_lock_flags_never_suppress_quickcast_or_trigger_sampling(self):
        self.char._cn_pindle_right_held = True
        self.char._cn_pindle_stamp = "legacy"
        self.char._record_pindle_frame = Mock()
        with patch.object(mod.time, "monotonic", side_effect=[0, 0.05, 0.3, 0.4, 0.5, 0.6]):
            self.char._nova(0.2)
        self.kb.send.assert_called_once_with("a")
        self.char._record_pindle_frame.assert_not_called()
        mod.grab.assert_not_called()
        self.mouse.press.assert_not_called()
        self.mouse.release.assert_not_called()

    def test_nova_sends_first_cast_before_waiting(self):
        events = []
        self.kb.send.side_effect = lambda key: events.append(("cast", key))
        mod.wait.side_effect = lambda delay: events.append(("wait", delay))
        with patch.object(mod.time, "monotonic", side_effect=[0, 0.05, 0.1, 0.25]):
            self.char._nova(0.2)
        self.assertEqual(events, [("cast", "a"), ("wait", 0.12),
                                  ("cast", "a"), ("wait", 0.12)])
        self.mouse.move.assert_not_called()
        mod.grab.assert_not_called()

    def test_missing_nova_hotkey_fails_before_any_combat_input(self):
        self.char._skill_hotkeys["nova"] = ""
        with self.assertRaisesRegex(ValueError, "nova hotkey"):
            self.char._nova(0.2)
        self.kb.send.assert_not_called()

    def test_prebuff_preserves_cta_bc_bo_main_es_storm_order(self):
        self.char._hand = Mock()
        self.char.pre_buff()
        self.assertEqual([c.args[0] for c in self.char._hand.call_args_list], ["cta_hand", "main_hand"])
        self.assertEqual([c.args[0] for c in self.kb.press.call_args_list], ["1", "2", "3", "4"])
        self.mouse.click.assert_not_called()

    def test_shared_es_icon_is_not_proof_of_main_hand_with_cta_visible(self):
        switched = []
        self.kb.press.side_effect = lambda key: switched.append(key)
        self.char._cn_profile.visible.side_effect = lambda name, image: name == "weapon_set_1" or not switched
        self.char._hand("main_hand")
        self.kb.press.assert_called_once_with("x")
        self.kb.release.assert_called_once_with("x")

    def test_energy_shield_animation_is_polled_and_requires_two_confirmed_frames(self):
        method = getattr(self.char, "_wait_energy_shield", None)
        self.assertTrue(callable(method), "one-frame ES animation check remains")
        mod.grab.side_effect = ["off", "off", "on", "on"]
        self.char._cn_profile.visible.side_effect = lambda name, image: image == "on"
        method()
        self.assertEqual(mod.grab.call_count, 4)

    def test_missing_energy_shield_still_exits_with_finite_timeout(self):
        method = getattr(self.char, "_wait_energy_shield", None)
        self.assertTrue(callable(method), "missing bounded ES verification")
        self.char._cn_profile.visible.return_value = False
        with patch.object(mod.time, "monotonic", side_effect=[0, 0.1, 3.0]):
            with self.assertRaisesRegex(RuntimeError, "energy_shield_unverified"):
                method()

    def test_unknown_weapon_hand_does_not_toggle_blindly(self):
        self.char._cn_profile.visible.return_value = False
        with self.assertRaisesRegex(RuntimeError, "weapon_hand_unproven"):
            self.char._hand("cta_hand")
        self.kb.send.assert_not_called()

if __name__ == "__main__": unittest.main()
