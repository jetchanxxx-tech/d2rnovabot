"""Guarded CN stacking tests. GUI input is always mocked in this process."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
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
            setattr(module, name, Mock(side_effect=AssertionError("unmocked input")))

import cn_maintenance as mod
from cn_support import CNProfile

from d2rbot.inventory import Footprint
from d2rbot.sensors import GridReading


class StackRules(unittest.TestCase):
    def setUp(self):
        # Historical captures use the original right-two-column lock layout,
        # not the player's current GUI overrides. Never change the live file.
        with patch("cn_support.LockSettings.load", return_value=()):
            self.profile = CNProfile()
        self.bot = SimpleNamespace(_pickit=SimpleNamespace(profile=self.profile, equipment=Mock(pending=False)))
        self.service = mod.CNMaintenance(self.bot)
        self.service._park = Mock()

    def test_actual_post_death_full_rejuvenation_tooltip_is_classified(self):
        image = cv2.imread(str(ROOT.parent / "runtime/captures/cal-post-death-full-rejuv-tooltip-20261125.png"))
        with (patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
              patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
              patch.object(mod, "grab", return_value=image)):
            self.assertEqual(self.service._hover_item((1090, 383)), "rvl")

    def test_overlapping_inventory_title_does_not_hide_flawless_amethyst(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-stack-purple-title-overlap-20261126.png")
        )
        self.assertIsNotNone(image)
        image.setflags(write=False)
        # Raw OCR merges the white gem name with the gold inventory title.
        self.assertEqual(self.profile.native_reader.labels(image, (0, 0, 1279, 640)), [])
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
            patch.object(mod, "grab", return_value=image) as grab,
        ):
            self.assertEqual(self.service._hover_item((960, 417)), "gzv")
        self.assertEqual(grab.call_count, 2)
        for call in grab.call_args_list:
            self.assertEqual(call.kwargs, {"force_new": True})

    def test_overlapping_inventory_title_does_not_hide_flawless_diamond(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-stack-diamond-title-overlap-20261127.png")
        )
        self.assertIsNotNone(image)
        image.setflags(write=False)
        # Both the raw frame and the old native-size white retry misread this title.
        self.assertEqual(self.profile.native_reader.labels(image, (0, 0, 1279, 640)), [])
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
            patch.object(mod, "grab", return_value=image) as grab,
            patch.object(mod.mouse, "click") as click,
            patch.object(mod.keyboard, "press") as press,
        ):
            self.assertEqual(self.service._hover_item((960, 483)), "glw")
        self.assertEqual(grab.call_count, 2)
        self.assertTrue(all(call.kwargs == {"force_new": True} for call in grab.call_args_list))
        click.assert_not_called()
        press.assert_not_called()

    def test_upscaled_diamond_retry_still_requires_matching_frames(self):
        diamond = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-stack-diamond-title-overlap-20261127.png")
        )
        ruby = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        self.assertIsNotNone(diamond)
        self.assertIsNotNone(ruby)
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
            patch.object(mod, "grab", side_effect=[diamond, ruby]),
            patch.object(mod.mouse, "click") as click,
            patch.object(mod.keyboard, "press") as press,
        ):
            self.assertIsNone(self.service._hover_item((960, 483)))
        click.assert_not_called()
        press.assert_not_called()

    def test_material_hover_does_not_reuse_cached_frames(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
            patch.object(mod, "grab", return_value=image) as grab,
        ):
            self.assertEqual(self.service._hover_item((861, 383)), "glr")
        self.assertEqual(grab.call_count, 2)
        for call in grab.call_args_list:
            self.assertEqual(call.kwargs, {"force_new": True})

    def test_overlapping_tooltip_retry_still_requires_matching_frames(self):
        purple = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-stack-purple-title-overlap-20261126.png")
        )
        ruby = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
            patch.object(mod, "grab", side_effect=[purple, ruby]),
            patch.object(mod.mouse, "click") as click,
            patch.object(mod.keyboard, "press") as press,
        ):
            self.assertIsNone(self.service._hover_item((960, 417)))
            click.assert_not_called()
            press.assert_not_called()

    def test_tooltip_retry_never_admits_unknown_or_low_confidence_names(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-stack-purple-title-overlap-20261126.png")
        )
        box = [[907, 83], [1013, 83], [1013, 107], [907, 107]]
        for text, score in (("无瑕的紫宝石护身符", .99), ("无瑕的紫宝石", .89), ("复苏药水", .99)):
            with (
                self.subTest(text=text, score=score),
                patch.object(self.profile.native_reader, "engine", return_value=([(box, text, score)], None)) as engine,
                patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
                patch.object(mod.mouse, "move"), patch.object(mod, "wait"),
                patch.object(mod, "grab", return_value=image),
                patch.object(mod.mouse, "click") as click,
                patch.object(mod.keyboard, "press") as press,
            ):
                self.assertIsNone(self.service._hover_item((960, 417)))
                self.assertEqual(engine.call_count, 4)
                click.assert_not_called()
                press.assert_not_called()

    def test_full_potions_and_rune_are_all_stored_from_unlocked_inventory(self):
        cells = {(c, r) for c in range(8) for r in range(4)}
        potions = {(7, 0), (7, 1), (7, 2), (7, 3)}
        rune = (6, 3)
        occupied = potions | {rune}
        self.service._wait = Mock(return_value="frame")
        points = {self.profile.policy.point(Footprint(*cell)): "rvl" for cell in potions}
        points[self.profile.policy.point(Footprint(*rune))] = "r12"
        self.service._hover_item = Mock(side_effect=lambda point: points[point])
        self.service._transfer_stack = Mock(
            side_effect=lambda footprint, key: occupied.remove((footprint.column, footprint.row))
        )
        with patch.object(self.profile, "inventory", side_effect=lambda frame: GridReading(tuple(cells - occupied))):
            self.assertEqual(self.service.stack_items(), 5)
        expected = {(Footprint(*cell), "rvl") for cell in potions} | {(Footprint(*rune), "r12")}
        self.assertEqual({call.args for call in self.service._transfer_stack.call_args_list}, expected)
        self.assertFalse(occupied)

    def test_maintenance_stores_full_potions_before_repair_and_checkpoint(self):
        cells = tuple((c, r) for c in range(8) for r in range(4))
        reading = GridReading(tuple(cell for cell in cells if cell != (7, 0)))
        self.service.ensure_merc = Mock()
        self.service.inventory = Mock(side_effect=[(reading, 5000), (GridReading(cells), 5000)])
        self.service._open_stash = Mock()
        self.service.stack_items = Mock(return_value=1)
        self.bot._char = SimpleNamespace()
        self.bot._curr_loc = "a5_town_start"
        self.bot._cn_state = SimpleNamespace(due=True, maintained=Mock())
        act = SimpleNamespace(open_trade_and_repair_menu=Mock(return_value="repair"))
        self.bot._town_manager = SimpleNamespace(get_act_from_location=Mock(return_value="a5"), _acts={"a5": act})
        with patch.object(mod.common, "close"), patch.object(mod.vendor, "repair", return_value=True):
            self.service.run()
        self.service.stack_items.assert_called_once()
        self.bot._cn_state.maintained.assert_called_once()

    def test_maintenance_rejects_remaining_full_potions_before_repair_checkpoint(self):
        reading = GridReading(tuple((c, r) for c in range(8) for r in range(4) if (c, r) != (7, 0)))
        self.service.ensure_merc = Mock()
        self.service.inventory = Mock(return_value=(reading, 5000))
        self.service._open_stash = Mock()
        self.service.stack_items = Mock(return_value=0)
        self.bot._char = SimpleNamespace()
        self.bot._curr_loc = "a5_town_start"
        self.bot._cn_state = SimpleNamespace(due=True, maintained=Mock())
        with patch.object(mod.common, "close"), patch.object(mod.vendor, "repair") as repair:
            with self.assertRaisesRegex(RuntimeError, "inventory_after_maintenance"):
                self.service.run()
        repair.assert_not_called()
        self.bot._cn_state.maintained.assert_not_called()

    def test_has_live_stack_operation_instead_of_uncalibrated_placeholder(self):
        self.assertTrue(
            callable(getattr(self.service, "stack_items", None)),
            "material maintenance still has no live transfer operation",
        )

    def test_no_destination_slot_scanning_is_needed(self):
        self.assertFalse(hasattr(mod, "stack_slots"))
        self.assertFalse(hasattr(self.service, "_stack_target"))

    def test_transfer_requires_exact_source_empty_open_stash_and_locked_grid(self):
        before = cv2.imread(str(ROOT.parent / "runtime/captures/cal-stash-gems-20261125.png"))
        after = before.copy()
        cells = tuple((c, r) for r in range(4) for c in range(8))
        a = GridReading(tuple(cell for cell in cells if cell != (7, 3)))
        b = GridReading(cells)
        with (
            patch.object(self.profile, "inventory", side_effect=[a, b]),
            patch.object(self.profile, "visible", return_value=True),
        ):
            self.service._verify_stack_transfer(before, after, Footprint(7, 3))
        for reading, opened in ((a, True), (b, False), (GridReading(cells[:-2]), True)):
            with (
                patch.object(self.profile, "inventory", side_effect=[a, reading]),
                patch.object(self.profile, "visible", return_value=opened),
            ):
                with self.assertRaisesRegex(RuntimeError, "stack_transfer_unverified"):
                    self.service._verify_stack_transfer(before, after, Footprint(7, 3))
        after[370:390, 1112:1132] = 255
        with self.assertRaisesRegex(RuntimeError, "locked_inventory_changed"):
            self.service._verify_stack_transfer(before, after, Footprint(7, 3))

    def test_actual_ruby_transfer_frames_prove_source_clear_without_relaxed_sensor(self):
        # Removing exact source/other-cell checks or breaking the real sensor must fail.
        before = cv2.imread(
            str(ROOT.parent / "runtime/captures/standalone-ctrl-ruby-before-20261125.png")
        )
        after = cv2.imread(
            str(ROOT.parent / "runtime/captures/standalone-ctrl-ruby-after-20261125.png")
        )
        self.assertIsNotNone(before)
        self.assertIsNotNone(after)
        self.assertEqual(self.profile.inventory(before).free, 31)
        self.assertEqual(self.profile.inventory(after).free, 32)
        self.service._verify_stack_transfer(before, after, Footprint(0, 0))

    def test_actual_rune_transfer_frames_prove_source_clear_and_locked_columns_unchanged(self):
        before = cv2.imread(
            str(ROOT.parent / "runtime/captures/standalone-ctrl-rune-before-20261125.png")
        )
        after = cv2.imread(
            str(ROOT.parent / "runtime/captures/standalone-ctrl-rune-after-20261125.png")
        )
        self.assertIsNotNone(before)
        self.assertIsNotNone(after)
        self.assertEqual(self.profile.inventory(before).free, 31)
        self.assertEqual(self.profile.inventory(after).free, 32)
        self.service._verify_stack_transfer(before, after, Footprint(1, 0))

    def test_debug_pointer_overlay_is_not_treated_as_proof_of_empty_source(self):
        # The UI helper's stale pointer obscures four cells even after actual storage.
        before = cv2.imread(
            str(ROOT.parent / "runtime/captures/ctrl-ruby-retest-before-20261125.png")
        )
        after = cv2.imread(
            str(ROOT.parent / "runtime/captures/ctrl-ruby-retest-after-20261125.png")
        )
        self.assertIsNotNone(before)
        self.assertIsNotNone(after)
        self.assertNotIn((0, 0), self.profile.inventory(after).empty_cells)
        with self.assertRaisesRegex(RuntimeError, "stack_transfer_unverified"):
            self.service._verify_stack_transfer(before, after, Footprint(0, 0))

    def test_ctrl_clicks_only_source_and_always_releases_ctrl(self):
        before = cv2.imread(str(ROOT.parent / "runtime/captures/cal-stash-gems-20261125.png"))
        self.service._wait = Mock(return_value=before)
        self.service._hover_item = Mock(return_value="glr")
        self.service._verify_stack_transfer = Mock()
        for key, fail in (("glr", False), ("r12", False), ("rvl", False), ("rvl", True)):
            self.service._hover_item.return_value = key
            events = []

            def click(_events=events, _fail=fail, **kwargs):
                _events.append("click")
                self.assertEqual(kwargs, {"button": "left"})
                if _fail:
                    raise RuntimeError("click interrupted")

            with (
                patch.object(self.profile, "inventory", return_value=GridReading(())),
                patch.object(mod, "convert_screen_to_monitor", side_effect=lambda p: p),
                patch.object(mod.mouse, "move") as move,
                patch.object(mod.mouse, "click", side_effect=click),
                patch.object(
                    mod.keyboard,
                    "press",
                    side_effect=lambda k, events=events: events.append("press:" + k),
                ),
                patch.object(
                    mod.keyboard,
                    "release",
                    side_effect=lambda k, events=events: events.append("release:" + k),
                ),
                patch.object(mod, "wait"),
                patch.object(mod.cv2, "imwrite"),
            ):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "click interrupted"):
                        self.service._transfer_stack(Footprint(0, 0), key)
                else:
                    self.service._transfer_stack(Footprint(0, 0), key)
                move.assert_called_once_with(*self.profile.policy.point(Footprint(0, 0)))
                self.assertEqual(events, ["press:ctrl", "click", "release:ctrl"])

    def test_ctrl_never_pressed_for_changed_source_or_unknown_item(self):
        self.service._wait = Mock()
        self.service._hover_item = Mock(return_value="r01")
        with patch.object(mod.keyboard, "press") as press:
            with self.assertRaisesRegex(RuntimeError, "source_changed"):
                self.service._transfer_stack(Footprint(0, 0), "glr")
            with self.assertRaisesRegex(RuntimeError, "invalid_material"):
                self.service._transfer_stack(Footprint(0, 0), "unknown")
            press.assert_not_called()

    def test_real_ruby_tooltip_is_accepted_by_existing_exact_cn_reader(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"),
            patch.object(mod, "wait"),
            patch.object(mod, "grab", return_value=image),
        ):
            self.assertEqual(self.service._hover_item((861, 383)), "glr")

    def test_personal_page_tall_tooltip_title_is_not_cropped_out(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-ruby-tooltip-personal-page-20261125.png")
        )
        with (
            patch.object(mod, "convert_screen_to_monitor", side_effect=lambda point: point),
            patch.object(mod.mouse, "move"),
            patch.object(mod, "wait"),
            patch.object(mod, "grab", return_value=image),
        ):
            self.assertEqual(self.service._hover_item((861, 383)), "glr")

    def test_selected_gem_template_works_without_hover(self):
        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        rune = cv2.imread(str(ROOT.parent / "runtime/captures/cal-stash-runes-20261125.png"))
        self.assertTrue(self.profile.visible("gem_stash_selected", image))
        self.assertFalse(self.profile.visible("gem_stash_selected", rune))

    def test_upstream_a5_opens_cn_material_page_without_legacy_gold_buttons(self):
        from town import a5

        image = cv2.imread(
            str(ROOT.parent / "runtime/captures/cal-inventory-ruby-tooltip-20261125.png")
        )
        char = SimpleNamespace(_cn_profile=self.profile)
        char.select_by_template = Mock(side_effect=lambda templates, opened, **kw: opened())
        pather = SimpleNamespace(traverse_nodes=Mock(return_value=True))
        act = a5.A5(pather, char)
        with (
            patch.object(a5, "grab", return_value=image),
            patch.object(a5, "wait"),
            patch.object(a5, "is_visible", return_value=False),
        ):
            self.assertEqual(act.open_stash("town"), a5.Location.A5_STASH)
        char.select_by_template.assert_called_once()

    def test_original_a5_never_presses_repair_option_when_npc_menu_was_not_opened(self):
        from town import a5

        char = Mock()
        pather = SimpleNamespace(traverse_nodes=Mock(return_value=True))
        with (
            patch.object(a5, "open_npc_menu", return_value=False),
            patch.object(a5, "press_npc_btn") as press,
        ):
            self.assertFalse(a5.A5(pather, char).open_trade_and_repair_menu("town"))
            press.assert_not_called()

    def test_locked_footprint_is_rejected_before_any_input(self):
        transfer = getattr(self.service, "_transfer_stack", None)
        self.assertTrue(callable(transfer), "missing guarded transfer")
        with patch.object(mod.mouse, "click") as click, patch.object(mod.mouse, "move") as move:
            with self.assertRaisesRegex(RuntimeError, "locked_or_invalid"):
                transfer(Footprint(8, 0), "glr")
            click.assert_not_called()
            move.assert_not_called()


if __name__ == "__main__":
    unittest.main()
