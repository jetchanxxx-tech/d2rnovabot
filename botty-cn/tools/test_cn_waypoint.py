"""Real CN waypoint screenshots; every external input is intercepted."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'src'))
import keyboard, mouse
for module, names in ((keyboard, ('send', 'press', 'release', 'hook', 'add_hotkey')),
                      (mouse, ('move', 'click', 'press', 'release', 'hook'))):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError('unmocked input')))

import template_finder as finder
import ui_manager as ui
from ui import waypoint

LIVE = ROOT.parent / 'runtime/verification/023-live'


def frame(act):
    suffix = '-clean' if act == 1 else ''
    image = cv2.imread(str(LIVE / f'wp-menu-a{act}{suffix}.png'))
    if image is None:
        raise AssertionError('missing live screenshot')
    return image


class WaypointMenu(unittest.TestCase):
    def setUp(self):
        p = patch.object(finder, 'convert_screen_to_monitor', side_effect=lambda p: p)
        p.start()
        self.addCleanup(p.stop)

    def test_real_cn_menu_identifies_each_active_act(self):
        for act in range(1, 6):
            with self.subTest(act=act):
                match = ui.detect_screen_object(ui.ScreenObjects.WaypointTabs, frame(act))
                self.assertTrue(match.valid)
                self.assertEqual(waypoint.get_active_act_from_match(match), act)

    def test_original_failure_screenshots_prove_menu_is_open(self):
        for stamp in ('214704', '214752'):
            image = cv2.imread(str(ROOT / f'log/screenshots/info/info_failed_game_20261127_{stamp}.png'))
            self.assertTrue(ui.is_visible(ui.ScreenObjects.WaypointLabel, image))
            match = ui.detect_screen_object(ui.ScreenObjects.WaypointTabs, image)
            self.assertTrue(match.valid)
            self.assertEqual(waypoint.get_active_act_from_match(match), 5)

    def test_closed_menu_or_blank_frame_is_not_a_waypoint(self):
        closed = cv2.imread(str(LIVE / 'wp-menu-closed.png'))
        for image in (closed, np.zeros((720, 1280, 3), np.uint8)):
            self.assertFalse(ui.is_visible(ui.ScreenObjects.WaypointLabel, image))
            self.assertFalse(ui.is_visible(ui.ScreenObjects.WaypointTabs, image))

    def use(self, label, images):
        positions = []
        patches = [patch.object(ui, 'grab', side_effect=images),
                   patch.object(waypoint, 'convert_screen_to_monitor', side_effect=lambda p: p),
                   patch.object(waypoint.mouse, 'move', side_effect=lambda x, y, **kw: positions.append((x,y))),
                   patch.object(waypoint.mouse, 'click'), patch.object(waypoint, 'wait'),
                   patch.object(waypoint.loading, 'wait_for_loading_screen', side_effect=[True, False])]
        for p in patches:
            p.start()
        try:
            result = waypoint.use_wp(label)
            clicks = waypoint.mouse.click.call_count
        finally:
            for p in reversed(patches):
                p.stop()
        return result, positions, clicks

    def test_a5_to_trav_uses_cn_geometry_and_verifies_act_before_row(self):
        result, positions, clicks = self.use('Travincal', [frame(5), frame(3)])
        self.assertTrue(result)
        self.assertEqual(positions[0], (273, 146))
        self.assertEqual(positions[-1], (273, 466))
        self.assertEqual(clicks, 2)

    def test_return_to_harrogath_uses_cn_first_row(self):
        result, positions, clicks = self.use('Harrogath', [frame(3), frame(5)])
        self.assertTrue(result)
        self.assertEqual(positions[0], (389, 146))
        self.assertEqual(positions[-1], (273, 179))
        self.assertEqual(clicks, 2)

    def test_failed_act_switch_never_clicks_a_destination(self):
        result, positions, clicks = self.use('Travincal', [frame(5)] * 15)
        self.assertFalse(result)
        self.assertEqual(clicks, 1)

    def test_unknown_menu_sends_no_input(self):
        result, positions, clicks = self.use('Travincal', [np.zeros((720,1280,3), np.uint8)])
        self.assertFalse(result)
        self.assertEqual((positions, clicks), ([], 0))


if __name__ == '__main__':
    unittest.main()
