"""Pindle success/failure contract; no game input in this process."""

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

for module, names in (
    (keyboard, ("send", "press", "release", "hook", "add_hotkey")),
    (mouse, ("move", "click", "press", "release", "hook")),
):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError("unmocked input")))
from logger import Logger

Logger._current_log_file_path = str(ROOT.parent / "runtime/verification/test_cn_pindle.log")
import run.pindle as mod
from char.sorceress.nova_sorc import NovaSorc
import char.sorceress.cn_nova_sorc as cn_mod


class PindleResultContract(unittest.TestCase):
    def setUp(self):
        self.char = SimpleNamespace(
            capabilities=SimpleNamespace(can_teleport_natively=True),
            pre_buff=Mock(),
            kill_pindle=Mock(return_value=True),
        )
        self.pather = SimpleNamespace(
            traverse_nodes_fixed=Mock(return_value=True),
            traverse_nodes=Mock(return_value=True),
        )
        self.pickit = SimpleNamespace(pick_up_items=Mock(return_value=False))
        self.run = mod.Pindle(self.pather, Mock(), self.char, self.pickit, ["run_pindle"])
        self.patchers = [
            patch.object(
                mod.template_finder, "search_and_wait", return_value=SimpleNamespace(valid=True)
            ),
            patch.object(mod, "wait"),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patchers)])

    def test_failed_combat_never_reports_completed_route_or_loots(self):
        self.char.kill_pindle.return_value = False
        self.assertIs(self.run.battle(False), False)
        self.pickit.pick_up_items.assert_not_called()

    def test_missing_combat_result_is_not_success(self):
        self.char.kill_pindle.return_value = None
        self.assertIs(self.run.battle(False), False)
        self.pickit.pick_up_items.assert_not_called()

    def test_failed_teleport_to_safe_distance_never_starts_combat(self):
        self.pather.traverse_nodes_fixed.return_value = False
        self.assertIs(self.run.battle(False), False)
        self.char.kill_pindle.assert_not_called()
        self.pickit.pick_up_items.assert_not_called()

    def test_failed_walk_to_safe_distance_never_starts_combat(self):
        self.char.capabilities.can_teleport_natively = False
        self.pather.traverse_nodes.return_value = False
        self.assertIs(self.run.battle(False), False)
        self.char.kill_pindle.assert_not_called()

    def test_no_loot_is_still_a_completed_combat_route_when_combat_succeeds(self):
        self.assertEqual(self.run.battle(False), (mod.Location.A5_PINDLE_END, False))
        self.pickit.pick_up_items.assert_called_once_with(self.char)

    def test_nova_failed_final_approach_never_attacks_or_returns_success(self):
        sorc = SimpleNamespace(
            _pather=SimpleNamespace(traverse_nodes_fixed=Mock(return_value=False)),
            _cast_static=Mock(),
            _nova=Mock(),
        )
        with patch(
            "char.sorceress.nova_sorc.Config",
            return_value=SimpleNamespace(char={"atk_len_pindle": 3}),
        ):
            self.assertIs(NovaSorc.kill_pindle(sorc), False)
        sorc._cast_static.assert_not_called()
        sorc._nova.assert_not_called()


class PindleFixedPositionCombat(unittest.TestCase):
    def setUp(self):
        self.char = cn_mod.CNNovaSorc.__new__(cn_mod.CNNovaSorc)
        self.char._pather = SimpleNamespace(traverse_nodes_fixed=Mock(return_value=True))
        self.char._cast_static = Mock()
        self.char._nova = Mock()
        # Traps also catch accidental reintroduction of the old targeting path.
        self.char._scan_pindle_targets = Mock()
        self.char._pindle_target_lock = Mock(side_effect=AssertionError("target locking blocks casting"))
        self.char._record_pindle_frame = Mock()
        self.char._cn_profile = Mock()
        self.char._cn_profile.pindle_target.return_value = None
        self.cfg = SimpleNamespace(char={"atk_len_pindle": 3}, cn={"quick_cast": True})
        self.patchers = [
            patch.object(cn_mod, "Config", return_value=self.cfg),
            patch("char.sorceress.nova_sorc.Config", return_value=self.cfg),
            patch.object(cn_mod, "grab", return_value="frame"),
            patch.object(cn_mod.cv2, "imwrite"),
            patch.object(cn_mod, "wait"),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patchers)])

    def test_landing_immediately_starts_upstream_static_nova_sequence(self):
        events = []
        self.char._pather.traverse_nodes_fixed.side_effect = lambda *a: events.append("landing") or True
        self.char._cast_static.side_effect = lambda *a: events.append("static")
        self.char._nova.side_effect = lambda *a: events.append("nova")
        self.assertIs(self.char.kill_pindle(), True)
        self.assertEqual(events, ["landing", "static", "nova"])
        self.char._pather.traverse_nodes_fixed.assert_called_once_with("pindle_end", self.char)
        self.char._cast_static.assert_called_once_with(0.6)
        self.char._nova.assert_called_once_with(3)

    def test_combat_never_scans_hovers_locks_or_polls_boss_hud(self):
        self.char.kill_pindle()
        self.char._scan_pindle_targets.assert_not_called()
        self.char._pindle_target_lock.assert_not_called()
        self.char._record_pindle_frame.assert_not_called()
        self.char._cn_profile.pindle_target.assert_not_called()
        cn_mod.wait.assert_not_called()

    def test_combat_does_not_capture_or_encode_diagnostic_frames(self):
        self.char.kill_pindle()
        cn_mod.grab.assert_not_called()
        cn_mod.cv2.imwrite.assert_not_called()

    def test_failed_landing_never_attacks_or_enters_targeting_path(self):
        self.char._pather.traverse_nodes_fixed.return_value = False
        self.assertIs(self.char.kill_pindle(), False)
        self.char._cast_static.assert_not_called()
        self.char._nova.assert_not_called()
        self.char._scan_pindle_targets.assert_not_called()
        cn_mod.grab.assert_not_called()

    def test_missing_boss_label_does_not_delay_or_cancel_attack(self):
        self.assertIs(self.char.kill_pindle(), True)
        self.char._nova.assert_called_once()
        self.char._cn_profile.pindle_target.assert_not_called()

    def test_attack_exception_propagates_without_scan_or_retry(self):
        self.char._nova.side_effect = RuntimeError("combat interrupted")
        with self.assertRaisesRegex(RuntimeError, "combat interrupted"):
            self.char.kill_pindle()
        self.char._nova.assert_called_once()
        self.char._scan_pindle_targets.assert_not_called()

    def test_configured_attack_duration_is_not_replaced_by_scan_budget(self):
        self.cfg.char["atk_len_pindle"] = 7.5
        self.char.kill_pindle()
        self.char._nova.assert_called_once_with(7.5)


if __name__ == "__main__":
    unittest.main()
