"""Real-image replay for Chinese NPC assets; input is forbidden."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard

for name in ("send", "press", "release", "hook", "add_hotkey"):
    setattr(keyboard, name, Mock(side_effect=AssertionError("no input in replay")))
import template_finder
from config import Config
from utils.misc import color_filter
import screen

screen.monitor_roi = {"left": 0, "top": 0, "width": 1280, "height": 720}
screen.monitor_x_range = (0, 1279)
screen.monitor_y_range = (0, 719)


def load(name):
    return cv2.imdecode(
        np.fromfile(ROOT.parent / "runtime/captures" / name, np.uint8), cv2.IMREAD_COLOR
    )


class ChineseNpcAssets(unittest.TestCase):
    def match(self, name, capture, color):
        needle = color_filter(template_finder.get_template(name), Config().colors[color])[1]
        frame = color_filter(load(capture), Config().colors[color])[1]
        result = template_finder.search(needle, frame, 0.9, roi=Config().ui_roi["cut_skill_bar"])
        self.assertTrue(result.valid, f"{name} score={result.score}")

    def test_native_qual_white_hover_uses_real_matcher(self):
        import npc_manager

        needle = npc_manager.npcs[npc_manager.Npc.QUAL_KEHK]["name_tag_white"]
        _, frame = color_filter(
            load("cal-qual-native-hover-20261125.png"), Config().colors["white"]
        )
        match = template_finder.search(needle, frame, 0.9)
        self.assertTrue(match.valid, f"native Qual white hover: {match.score}")
        self.assertLess(abs(match.center[0] - 754), 15)
        self.assertLess(abs(match.center[1] - 157), 15)
        _, plain = color_filter(load("cal-merc-approach-2.png"), Config().colors["white"])
        self.assertFalse(template_finder.search(needle, plain, 0.9).valid)

    def test_native_qual_revive_menu_title_and_action_use_real_matcher(self):
        import npc_manager

        frame = load("cal-merc-revive-menu.png")
        npc = npc_manager.npcs[npc_manager.Npc.QUAL_KEHK]
        for needle, color in (
            (npc["name_tag_gold"], "gold"),
            (npc["action_btns"]["resurrect"]["white"], "white"),
        ):
            with self.subTest(color=color):
                _, filtered = color_filter(frame, Config().colors[color])
                match = template_finder.search(needle, filtered, 0.9)
                self.assertTrue(match.valid, f"native Qual menu {color}: {match.score}")
                self.assertTrue(570 < match.center[0] < 680)
                self.assertTrue(175 < match.center[1] < 255)

    def test_native_qual_title_and_revive_action_do_not_match_plain_town(self):
        import npc_manager

        frame = load("cal-merc-approach-2.png")
        npc = npc_manager.npcs[npc_manager.Npc.QUAL_KEHK]
        for needle, color in (
            (npc["name_tag_gold"], "gold"),
            (npc["action_btns"]["resurrect"]["white"], "white"),
        ):
            _, filtered = color_filter(frame, Config().colors[color])
            self.assertFalse(template_finder.search(needle, filtered, 0.9).valid, color)

    def test_cn_larzuk_body_from_stash_is_in_actual_npc_search_group(self):
        import npc_manager

        name = "LARZUK_CN_FROM_STASH"
        self.assertIn(name, npc_manager.npcs[npc_manager.Npc.LARZUK]["template_group"])
        needle = template_finder.get_template(name)
        self.assertIsNotNone(needle)
        match = template_finder.search(needle, load("cal-larzuk-from-stash-20261125.png"), 0.85)
        self.assertTrue(match.valid)
        self.assertLess(abs(match.center[0] - 695), 20)
        self.assertLess(abs(match.center[1] - 199), 20)

    def test_current_native_white_hover_uses_actual_npc_name_matcher(self):
        import npc_manager

        _, frame = color_filter(
            load("cal-larzuk-white-high-20261125.png"), Config().colors["white"]
        )
        match = template_finder.search(
            npc_manager.npcs[npc_manager.Npc.LARZUK]["name_tag_white"], frame, 0.9
        )
        self.assertTrue(match.valid, f"current name tag score={match.score}")
        self.assertLess(abs(match.center[0] - 924), 15)

    def test_current_native_menu_name_and_trade_option(self):
        import npc_manager

        frame = load("cal-larzuk-menu-native-20261125.png")
        npc = npc_manager.npcs[npc_manager.Npc.LARZUK]
        for needle, color in (
            (npc["name_tag_gold"], "gold"),
            (npc["action_btns"]["trade_repair"]["white"], "white"),
        ):
            _, filtered = color_filter(frame, Config().colors[color])
            self.assertTrue(template_finder.search(needle, filtered, 0.9).valid, color)

    def test_npc_filtered_name_templates_have_actual_text(self):
        import npc_manager

        npc = npc_manager.npcs[npc_manager.Npc.LARZUK]
        for field in ("name_tag_white", "name_tag_gold"):
            refs = npc[field] if isinstance(npc[field], list) else [npc[field]]
            for ref in refs:
                self.assertGreater(np.count_nonzero(ref), 25, field)

    def test_gold_name_cannot_match_town_without_npc_menu(self):
        import npc_manager

        frame = color_filter(
            load("cal-larzuk-no-menu-native-20261125.png"), Config().colors["gold"]
        )[1]
        self.assertFalse(
            template_finder.search(
                npc_manager.npcs[npc_manager.Npc.LARZUK]["name_tag_gold"], frame, 0.9
            ).valid
        )

    def test_blank_filtered_template_never_matches(self):
        frame = load("cal-larzuk-menu-native-20261125.png")
        self.assertFalse(template_finder.search(np.zeros((20, 46, 3), np.uint8), frame, 0.9).valid)

    def test_repair_button_in_real_vendor(self):
        from ui_manager import ScreenObjects, detect_screen_object

        self.assertTrue(
            detect_screen_object(ScreenObjects.RepairBtn, load("cal-larzuk-vendor.png")).valid
        )

    def test_larzuk_white_hover(self):
        self.match("LARZUK_NAME_TAG_WHITE", "cal-larzuk-hover.png", "white")

    def test_larzuk_gold_menu(self):
        self.match("LARZUK_NAME_TAG_GOLD", "cal-larzuk-menu.png", "gold")

    def test_repair_white(self):
        self.match("TRADE_REPAIR", "cal-larzuk-menu.png", "white")

    def test_repair_blue(self):
        self.match("TRADE_REPAIR_BLUE", "cal-larzuk-menu-blue.png", "blue")


if __name__ == "__main__":
    unittest.main()
