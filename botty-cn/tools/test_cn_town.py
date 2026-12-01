import os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard, mouse

for m, names in (
    (keyboard, ("send", "press", "release", "hook", "add_hotkey")),
    (mouse, ("move", "click", "press", "release", "hook")),
):
    for n in names:
        if hasattr(m, n):
            setattr(m, n, Mock(side_effect=AssertionError("unmocked input")))
import cn_maintenance as mod
from cn_support import CNProfile


class TownRules(unittest.TestCase):
    def setUp(self):
        self.bot = Mock()
        self.bot._curr_loc = "a5_town_start"
        self.bot._pickit.profile = CNProfile()
        self.bot._pickit.equipment = Mock(pending=False)
        self.t = mod.CNMaintenance(self.bot)
        self.t._wait = Mock(return_value="frame")
        self.t._click = Mock()

    def test_living_merc_does_not_open_resurrection_menu(self):
        cfg = SimpleNamespace(char={"use_merc": True})
        with (
            patch.object(mod, "Config", return_value=cfg),
            patch.object(mod, "is_visible", return_value=True),
        ):
            self.t.ensure_merc()
        self.bot._town_manager.resurrect.assert_not_called()

    def test_failed_resurrection_location_is_not_accepted_as_success(self):
        cfg = SimpleNamespace(char={"use_merc": True})
        self.bot._town_manager.resurrect.return_value = False
        with (
            patch.object(mod, "Config", return_value=cfg),
            patch.object(mod, "is_visible", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "merc_revive_failed"):
                self.t.ensure_merc()

    def test_single_flickering_merc_portrait_does_not_prove_resurrection(self):
        cfg = SimpleNamespace(char={"use_merc": True})
        self.bot._town_manager.resurrect.return_value = "a5_qual_kehk"
        with (
            patch.object(mod, "Config", return_value=cfg),
            patch.object(mod, "is_visible", side_effect=[False, True, False]),
            patch.object(mod.time, "monotonic", side_effect=[0, 0.1, 5]),
            patch.object(mod.common, "close"),
            patch.object(mod, "wait"),
        ):
            with self.assertRaisesRegex(RuntimeError, "merc_revive_unverified"):
                self.t.ensure_merc()

    def test_two_returned_portrait_frames_complete_resurrection_at_new_location(self):
        cfg = SimpleNamespace(char={"use_merc": True})
        self.bot._curr_loc = "a5_town_start"
        self.bot._town_manager.resurrect.return_value = "a5_qual_kehk"
        with (
            patch.object(mod, "Config", return_value=cfg),
            patch.object(mod, "is_visible", side_effect=[False, True, True]),
            patch.object(mod.common, "close"),
            patch.object(mod, "wait"),
            patch.object(mod, "grab"),
            patch.object(mod.cv2, "imwrite"),
        ):
            self.t.ensure_merc()
        self.assertEqual(self.bot._curr_loc, "a5_qual_kehk")
        self.bot._town_manager.resurrect.assert_called_once_with("a5_town_start")

    def test_shared_deposit_confirms_default_without_editing_or_reading_amount(self):
        with (
            patch.object(self.t, "_select_stash") as select,
            patch.object(self.t.profile.ocr, "number", side_effect=AssertionError("amount OCR")),
            patch.object(mod, "keyboard") as kb,
        ):
            self.assertIs(self.t.deposit_shared(), True)
            select.assert_called_once_with("shared_stash_selected")
            kb.write.assert_not_called()
            kb.send.assert_not_called()
        self.assertEqual(
            [c.args[0] for c in self.t._click.call_args_list],
            ["gold_deposit_button", "gold_deposit_confirm"],
        )
        self.t._wait.assert_any_call("gold_deposit_dialog", present=False)

    def test_unverified_shared_page_never_opens_deposit_dialog(self):
        with patch.object(self.t, "_select_stash", side_effect=mod.Unsafe("cn_ui_unproven:shared_stash_selected")):
            with self.assertRaisesRegex(RuntimeError, "shared_stash_selected"):
                self.t.deposit_shared()
        self.t._click.assert_not_called()

    def test_missing_dialog_never_blindly_confirms(self):
        self.t._wait.side_effect = mod.Unsafe("cn_ui_unproven:gold_deposit_dialog")
        with patch.object(self.t, "_select_stash"):
            with self.assertRaisesRegex(RuntimeError, "gold_deposit_dialog"):
                self.t.deposit_shared()
        self.assertNotIn("gold_deposit_confirm", [c.args[0] for c in self.t._click.call_args_list])

    def test_unclassified_stack_never_falls_back_to_original_stash(self):
        self.bot._cn_state.due = True
        self.t.inventory = Mock(return_value=(SimpleNamespace(free=31), 0))
        self.t.ensure_merc = Mock()
        self.t._open_stash = Mock()
        self.t.stack_items = Mock(side_effect=mod.Unsafe("cn_stack_unclassified_inventory"))
        with patch.object(mod.common, "close"):
            with self.assertRaisesRegex(RuntimeError, "stack_unclassified_inventory"):
                self.t.run()
        self.bot._town_manager.stash.assert_not_called()
        self.bot._cn_state.maintained.assert_not_called()

    def test_due_maintenance_transfers_then_repairs_before_recording_success(self):
        self.bot._cn_state.due = True
        self.bot._curr_loc = "a5_town_start"
        self.bot._town_manager.get_act_from_location.return_value = 5
        act = Mock()
        act.open_trade_and_repair_menu.return_value = "repair"
        self.bot._town_manager._acts = {5: act}
        self.t.inventory = Mock(
            side_effect=[(SimpleNamespace(free=self.t.profile.policy.capacity-1), 0), (SimpleNamespace(free=self.t.profile.policy.capacity), 0)]
        )
        self.t.ensure_merc = Mock()
        self.t._open_stash = Mock()
        self.t.stack_items = Mock(return_value=1)
        with (
            patch.object(mod.common, "close"),
            patch.object(mod.vendor, "repair", return_value=True),
        ):
            self.t.run()
        self.t.stack_items.assert_called_once()
        self.bot._cn_state.maintained.assert_called_once()
        self.bot._town_manager.stash.assert_not_called()

    def test_repair_failure_does_not_advance_material_maintenance_checkpoint(self):
        self.bot._cn_state.due = True
        self.bot._curr_loc = "a5_town_start"
        self.bot._town_manager.get_act_from_location.return_value = 5
        self.bot._town_manager._acts = {5: Mock()}
        self.t.inventory = Mock(return_value=(SimpleNamespace(free=self.t.profile.policy.capacity), 0))
        self.t.ensure_merc = Mock()
        with (
            patch.object(mod.common, "close"),
            patch.object(mod.vendor, "repair", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "cn_repair_unverified"):
                self.t.run()
        self.bot._cn_state.maintained.assert_not_called()


class A5WaypointRules(unittest.TestCase):
    def test_chinese_waypoint_menu_tabs_prove_open_when_label_is_not_detected(self):
        from town.a5 import A5
        pather=Mock()
        pather.traverse_nodes.return_value=True
        char=Mock()
        def select(_template, success_func, **kwargs):
            return bool(success_func())
        char.select_by_template.side_effect=select
        act=A5(pather,char)
        with patch('town.a5.is_visible', side_effect=lambda obj, *args: obj is mod.ScreenObjects.WaypointTabs):
            self.assertTrue(act.open_wp('a5_town_start'))
        self.assertEqual(str(pather.traverse_nodes.call_args.args[0][0]), 'a5_town_start')
        self.assertEqual(str(pather.traverse_nodes.call_args.args[0][1]), 'a5_wp')


if __name__ == "__main__":
    unittest.main()
