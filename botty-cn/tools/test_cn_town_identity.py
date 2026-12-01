"""Actual A3 false-positive frames must not authorize A5 town actions."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

import cv2

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'src'))
import keyboard, mouse
for module, names in ((keyboard, ('send','press','release','hook','add_hotkey')),
                      (mouse, ('move','click','press','release','hook'))):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError('unmocked input')))

import template_finder as finder
import town.town_manager as town
import run.trav as trav


class TownIdentity(unittest.TestCase):
    def setUp(self):
        p = patch.object(finder, 'convert_screen_to_monitor', side_effect=lambda p: p)
        p.start()
        self.addCleanup(p.stop)

    def test_actual_a3_false_positive_cannot_start_a5_maintenance(self):
        image = cv2.imread(str(ROOT / 'log/screenshots/info/info_town_spawn_unrecognized_20261127_230103.png'))
        # Neither an A3 spawn nor the erroneous walk's end may authorize A5.
        manager = town.TownManager(*[Mock() for _ in range(5)])
        image2 = cv2.imread(str(ROOT / 'log/screenshots/info/info_failed_game_20261127_234506.png'))
        for current in (image, image2):
            with patch.object(finder, 'grab', return_value=current), patch.object(town, 'save_scene_diagnostic'):
                self.assertNotEqual(manager.wait_for_town_spawn(timeout=.01), town.Location.A5_TOWN_START)

    def test_current_a3_spawn_is_identified_as_a3_not_unknown(self):
        current = cv2.imread(str(ROOT.parent / 'runtime/verification/023-live/a3-spawn-20261128-01.png'))
        self.assertIsNotNone(current)
        manager = town.TownManager(*[Mock() for _ in range(5)])
        with patch.object(finder, 'grab', return_value=current), patch.object(town, 'save_scene_diagnostic'):
            self.assertEqual(manager.wait_for_town_spawn(timeout=.01), town.Location.A3_TOWN_START)

    def test_low_confidence_a5_named_match_is_not_authority_for_town(self):
        manager = town.TownManager(*[Mock() for _ in range(5)])
        match = finder.TemplateMatch(name='A5_TOWN_1', score=.713, valid=True)
        def detect(*args, threshold=.68, **kw):
            return match if match.score >= threshold else finder.TemplateMatch()
        with patch.object(finder,'search_and_wait',side_effect=detect), patch.object(town,'save_scene_diagnostic'):
            self.assertIsNone(manager.wait_for_town_spawn(timeout=.01))

    def test_known_a5_high_confidence_variants_remain_accepted(self):
        manager = town.TownManager(*[Mock() for _ in range(5)])
        for name in ('cal-remote-town-overlay-20261126.png', 'cal-remote-town-clear-20261126.png'):
            current = cv2.imread(str(ROOT.parent / 'runtime/captures' / name))
            with patch.object(finder,'grab',return_value=current):
                self.assertEqual(manager.wait_for_town_spawn(timeout=.01), town.Location.A5_TOWN_START)

    def test_real_a5_waypoint_arrivals_authorize_return_but_a3_does_not(self):
        runner = trav.Trav(Mock(), Mock(), Mock(), Mock(), ['run_trav'])
        fixtures = [('wp-menu-closed.png', True), ('a5-wp-negative.png', True),
                    ('a3-spawn-20261128-01.png', False)]
        for name, expected in fixtures:
            with self.subTest(frame=name):
                current = cv2.imread(str(ROOT.parent / 'runtime/verification/023-live' / name))
                self.assertIsNotNone(current)
                def first(refs, **kw):
                    return finder.search(refs, current, threshold=kw['threshold'], best_match=True)
                with patch.object(finder, 'search_and_wait', side_effect=first), \
                     patch.object(trav, 'grab', return_value=current), patch.object(trav, 'wait'), \
                     patch.object(trav.view, 'return_to_play', return_value=True):
                    self.assertEqual(runner.verify_a5(), expected)

    def test_weak_a5_match_cannot_authorize_normal_exit(self):
        runner = trav.Trav(Mock(),Mock(),Mock(),Mock(),['run_trav'])
        def detect(*args, threshold=.68, **kw):
            return finder.TemplateMatch(name='A5_TOWN_1', score=.713, valid=.713 >= threshold)
        with patch.object(finder,'search_and_wait',side_effect=detect), \
             patch.object(finder,'search',side_effect=detect), patch.object(trav,'grab'), \
             patch.object(trav,'wait'), patch.object(trav.view,'return_to_play',return_value=True):
            self.assertFalse(runner.verify_a5())

    def test_a5_exit_rejects_weak_confirmation_after_strong_first_frame(self):
        runner = trav.Trav(Mock(), Mock(), Mock(), Mock(), ['run_trav'])
        strong = finder.TemplateMatch(name='A5_TOWN_0', score=.98, valid=True)
        def weak(*args, threshold=.68, **kw):
            return finder.TemplateMatch(name='A5_TOWN_1', score=.713, valid=.713 >= threshold)
        with patch.object(finder, 'search_and_wait', return_value=strong), \
             patch.object(finder, 'search', side_effect=weak), patch.object(trav, 'grab'), \
             patch.object(trav, 'wait'), patch.object(trav.view, 'return_to_play', return_value=True):
            self.assertFalse(runner.verify_a5())

    def test_original_client_keeps_existing_town_threshold(self):
        manager = town.TownManager(*[Mock() for _ in range(5)])
        match = finder.TemplateMatch(name='A5_TOWN_1', score=.713, valid=True)
        def detect(*args, threshold=.68, **kw):
            return match if match.score >= threshold else finder.TemplateMatch()
        cfg = SimpleNamespace(cn={'enabled': False})
        with patch.object(town, 'Config', return_value=cfg), \
             patch.object(finder, 'search_and_wait', side_effect=detect):
            self.assertEqual(manager.wait_for_town_spawn(timeout=.01), town.Location.A5_TOWN_START)


if __name__ == '__main__':
    unittest.main()
