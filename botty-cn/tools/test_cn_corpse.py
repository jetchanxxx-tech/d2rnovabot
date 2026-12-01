"""Persistent CN death recovery tests. All input is mocked before UI imports."""
import ast
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
from cn_support import CNProfile


class CorpseStateTests(unittest.TestCase):
    def state_class(self):
        self.assertIsNotNone(importlib.util.find_spec("cn_corpse"), "durable corpse recovery marker is missing")
        from cn_corpse import CNCorpseState
        return CNCorpseState

    def test_known_death_survives_process_restart_until_recovery(self):
        cls = self.state_class()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpse.json"
            state = cls(path)
            self.assertFalse(state.pending)
            state.mark_death()
            self.assertTrue(cls(path).pending)
            state.recovered()
            self.assertFalse(cls(path).pending)

    def test_bad_marker_is_not_silently_ignored(self):
        cls = self.state_class()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpse.json"
            path.write_text('{"pending":"false"}')
            with self.assertRaises(ValueError):
                cls(path)


class EquipmentEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = CNProfile()

    def read(self, name):
        image = cv2.imread(str(ROOT.parent / "runtime/captures" / name))
        self.assertIsNotNone(image, name)
        return image

    def equipped(self, frame):
        method = getattr(self.profile, "equipment_restored", None)
        self.assertTrue(callable(method), "recovery requires actual equipped-slot evidence")
        return method(frame)

    def test_two_real_equipped_inventory_frames_are_supported(self):
        for name in ("cal-recovery-inventory-20261125.png", "cal-recovery-inventory-1421-20261125.png"):
            with self.subTest(name=name):
                self.assertTrue(self.equipped(self.read(name)))

    def test_changed_armor_and_boots_are_equipped_without_recalibration(self):
        for name in ("cal-equipment-inventory-20261126.png",
                     "cal-equipment-equipped-20261126.png",
                     "cal-equipment-restored-20261126.png"):
            with self.subTest(name=name):
                self.assertTrue(self.equipped(self.read(name)))

    def test_occupancy_does_not_depend_on_original_equipment_art(self):
        frame = self.read("cal-equipment-inventory-20261126.png")
        with patch.dict(self.profile.templates):
            for slot in ("helm", "armor", "gloves", "boots"):
                self.profile.templates.pop("recovery_" + slot)
            self.assertTrue(self.equipped(frame))

    def test_item_colour_changes_do_not_require_new_templates(self):
        frame = self.read("cal-equipment-inventory-20261126.png")
        for slot in ("helm", "armor", "gloves", "boots"):
            x, y, w, h = self.profile.data["templates"]["recovery_" + slot]["roi"]
            hsv = cv2.cvtColor(frame[y:y+h, x:x+w], cv2.COLOR_BGR2HSV)
            hsv[:, :, 0] = (hsv[:, :, 0].astype(np.uint16) + 65) % 180
            frame[y:y+h, x:x+w] = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        self.assertTrue(self.equipped(frame))

    def test_real_empty_equipment_slots_do_not_prove_recovery(self):
        for name in ("cal-equipment-empty-all-20261126.png",
                     "cal-equipment-empty-armor-20261126.png"):
            with self.subTest(name=name):
                self.assertFalse(self.equipped(self.read(name)))

    def test_each_real_empty_slot_blocks_even_with_other_items_equipped(self):
        source = self.read("cal-equipment-inventory-20261126.png")
        empty = self.read("cal-equipment-empty-all-20261126.png")
        for slot in ("helm", "armor", "gloves", "boots"):
            frame = source.copy()
            x, y, w, h = self.profile.data["templates"]["recovery_" + slot]["roi"]
            frame[y:y+h, x:x+w] = empty[y:y+h, x:x+w]
            self.assertFalse(self.equipped(frame), slot)

    def test_flat_or_dark_slot_images_do_not_prove_equipment(self):
        source = self.read("cal-equipment-inventory-20261126.png")
        for value in (0, 16, 128, 255):
            for slot in ("helm", "armor", "gloves", "boots"):
                frame = source.copy()
                x, y, w, h = self.profile.data["templates"]["recovery_" + slot]["roi"]
                frame[y:y+h, x:x+w] = value
                self.assertFalse(self.equipped(frame), (value, slot))

    def test_neutral_screen_does_not_prove_equipment(self):
        self.assertFalse(self.equipped(self.read("cal-recovery-neutral-20261125.png")))

    def test_one_missing_required_piece_does_not_prove_recovery(self):
        source = self.read("cal-recovery-inventory-20261125.png")
        for name in ("recovery_helm", "recovery_armor", "recovery_gloves", "recovery_boots"):
            self.assertIn(name, self.profile.data["templates"], "missing actual equipment template")
            frame = source.copy()
            x, y, w, h = self.profile.data["templates"][name]["roi"]
            frame[y:y+h, x:x+w] = 0
            self.assertFalse(self.equipped(frame), name)


class DeathRecordingTests(unittest.TestCase):
    def test_death_is_durable_before_callback_even_if_chicken_already_exited(self):
        source = ROOT / "src/death_manager.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DeathManager")
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "handle_death_screen")
        events = []
        marker = Mock()
        marker.mark_death.side_effect = lambda: events.append("persist_death")
        manager = SimpleNamespace(_died=False, _callback=lambda: events.append("stop_worker"))
        cfg = SimpleNamespace(cn={"enabled": True}, general={"info_screenshots": False}, char={"stand_still":"shift", "show_items":"alt"})
        ns = {"grab": Mock(), "is_visible": lambda obj, *args: True,
              "ScreenObjects": SimpleNamespace(YouHaveDied="dead", MainMenu="menu"),
              "Config": lambda: cfg, "Logger": Mock(), "CNCorpseState": lambda: marker,
              "keyboard": Mock(), "mouse": Mock(), "wait": Mock(), "time": Mock()}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(source), "exec"), ns)
        self.assertTrue(ns[fn.name](manager))
        self.assertEqual(events, ["persist_death", "stop_worker"])
        self.assertTrue(manager._died, "menu shortcut must not lose the known death flag")


class RecoveryFlowTests(unittest.TestCase):
    def run_flow(self, *, pending, equipment):
        source = ROOT / "src/ui/view.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "recover_cn_corpse"), None)
        self.assertIsNotNone(fn, "CN recovery flow has not been connected")
        state = SimpleNamespace(pending=pending)
        state.mark_death = Mock(side_effect=lambda: setattr(state, "pending", True))
        state.recovered = Mock(side_effect=lambda: setattr(state, "pending", False))
        profile = Mock()
        frames = iter(equipment)
        profile.equipment_restored.side_effect = lambda frame: next(frames, False)
        inputs = Mock()
        ns = {"CNCorpseState": lambda: state, "CNProfile": lambda: profile,
              "personal": SimpleNamespace(open=Mock(return_value=object())),
              "common": SimpleNamespace(close=Mock()), "grab": Mock(return_value=object()),
              "mouse": Mock(), "convert_screen_to_monitor": lambda point: point,
              "is_visible": Mock(return_value=False), "ScreenObjects": SimpleNamespace(Corpse="corpse"),
              "return_to_play": Mock(return_value=True), "pickup_corpse": inputs,
              "wait": Mock(), "Logger": Mock(), "cv2": Mock(), "time": Mock()}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(source), "exec"), ns)
        return ns[fn.name], state, inputs, ns

    def test_pending_death_triggers_original_click_even_when_old_corpse_template_misses(self):
        fn, state, inputs, ns = self.run_flow(pending=True, equipment=[False, False, True, True])
        self.assertTrue(fn())
        inputs.assert_called_once()
        state.recovered.assert_called_once()
        self.assertFalse(state.pending)

    def test_unchanged_missing_corpse_template_is_not_pickup_success(self):
        fn, state, inputs, ns = self.run_flow(pending=True, equipment=[])
        with self.assertRaisesRegex(RuntimeError, "cn_corpse_recovery_unverified"):
            fn()
        self.assertEqual(inputs.call_count, 3)
        state.recovered.assert_not_called()
        self.assertTrue(state.pending)

    def test_one_equipped_frame_is_not_enough(self):
        fn, state, inputs, ns = self.run_flow(pending=True, equipment=[True, False])
        with self.assertRaisesRegex(RuntimeError, "cn_corpse_recovery_unverified"):
            fn()
        state.recovered.assert_not_called()
        self.assertTrue(state.pending)

    def test_already_recovered_equipment_resolves_pending_without_blind_click(self):
        fn, state, inputs, ns = self.run_flow(pending=True, equipment=[True, True])
        self.assertTrue(fn())
        inputs.assert_not_called()
        state.recovered.assert_called_once()

    def test_normal_equipped_spawn_never_clicks_corpse(self):
        fn, state, inputs, ns = self.run_flow(pending=False, equipment=[True, True])
        self.assertFalse(fn())
        inputs.assert_not_called()
        state.recovered.assert_not_called()

    def test_unexplained_missing_equipment_does_not_start_bare_combat(self):
        fn, state, inputs, ns = self.run_flow(pending=False, equipment=[])
        with self.assertRaisesRegex(RuntimeError, "cn_equipment_unverified_without_death"):
            fn()
        inputs.assert_not_called()


class ProductionTownIntegrationTests(unittest.TestCase):
    def invoke(self, recover):
        source = ROOT / "src/bot.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Bot")
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "on_start_from_town")
        manager = SimpleNamespace(wait_for_town_spawn=Mock(return_value="a5_town_start"),
                                  get_act_from_location=lambda loc:"a5_town_start")
        char = SimpleNamespace(discover_capabilities=Mock())
        game = SimpleNamespace(log_exp=Mock())
        bot = SimpleNamespace(_town_manager=manager, _char=char, _game_stats=game,
                              trigger_or_stop=Mock(), _previous_run_failed=False)
        cfg = SimpleNamespace(cn={"enabled": True}, char={"enable_no_pickup":False, "num_loot_columns":8})
        ns = {"Config":lambda:cfg, "view":SimpleNamespace(recover_cn_corpse=recover),
              "belt":SimpleNamespace(fill_up_belt_from_inventory=Mock()),
              "Location":SimpleNamespace(A5_TOWN_START="a5_town_start")}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(source), "exec"), ns)
        return ns[fn.name], bot, ns

    def test_missing_equipment_blocks_capabilities_and_maintenance(self):
        recover = Mock(side_effect=RuntimeError("cn_corpse_recovery_unverified"))
        fn, bot, ns = self.invoke(recover)
        with self.assertRaisesRegex(RuntimeError, "cn_corpse_recovery_unverified"):
            fn(bot)
        bot._char.discover_capabilities.assert_not_called()
        bot.trigger_or_stop.assert_not_called()

    def test_verified_normal_equipment_reaches_normal_maintenance(self):
        recover = Mock(return_value=False)
        fn, bot, ns = self.invoke(recover)
        fn(bot)
        recover.assert_called_once()
        bot._char.discover_capabilities.assert_called_once()
        bot.trigger_or_stop.assert_called_once_with("maintenance")
        ns["belt"].fill_up_belt_from_inventory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
