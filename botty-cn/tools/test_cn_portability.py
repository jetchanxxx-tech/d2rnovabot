"""Real cross-machine frames with production matcher; all game input guarded."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/'src'))
import keyboard, mouse
for module,names in ((keyboard,('send','press','release','hook','add_hotkey')),
                     (mouse,('move','click','press','release','hook'))):
    for name in names:
        if hasattr(module,name):
            setattr(module,name,Mock(side_effect=AssertionError('unmocked game input')))
import template_finder as finder
import screen
from pather import Pather
from town.town_manager import TOWN_MARKERS
screen.monitor_roi={'left':0,'top':0,'width':1280,'height':720}
screen.monitor_x_range=(0,1279)
screen.monitor_y_range=(0,719)

def capture(name):
    image=cv2.imread(str(ROOT.parent/'runtime/captures'/name))
    if image is None:raise AssertionError('missing fixture: '+name)
    return image

class Portability(unittest.TestCase):
    def test_actual_other_machine_town_works_at_unchanged_threshold(self):
        for slug in ('overlay','clear'):
            with self.subTest(slug=slug):
                image=capture('cal-remote-town-'+slug+'-20261126.png')
                match=finder.search(TOWN_MARKERS,image,best_match=True)
                self.assertTrue(match.valid)
                self.assertIn(match.name,('A5_TOWN_0','A5_TOWN_1'))
                self.assertGreaterEqual(match.score,.90)
                expected=(563,117) if match.name=='A5_TOWN_0' else (682,503)
                self.assertLess(abs(match.center[0]-expected[0]),6)
                self.assertLess(abs(match.center[1]-expected[1]),6)

    def test_same_anchor_reuses_the_real_navigation_offset(self):
        pather=Pather()
        point=pather.find_abs_node_pos(0,capture('cal-remote-town-clear-20261126.png'))
        self.assertIsNotNone(point)
        self.assertLess(abs(point[0]+50),6)
        self.assertLess(abs(point[1]-6),6)

    def test_both_variant_anchors_agree_on_the_navigation_waypoint(self):
        image=capture('cal-remote-town-clear-20261126.png')
        a=finder.search('A5_TOWN_0',image)
        b=finder.search('A5_TOWN_1',image)
        self.assertTrue(a.valid and b.valid)
        target_a=(a.center[0]+27,a.center[1]+249)
        target_b=(b.center[0]-92,b.center[1]-137)
        self.assertLessEqual(abs(target_a[0]-target_b[0]),1)
        self.assertLessEqual(abs(target_a[1]-target_b[1]),1)

    def test_translated_frame_does_not_use_a_fixed_screen_click(self):
        image=capture('cal-remote-town-clear-20261126.png')
        shifted=cv2.warpAffine(image,np.float32([[1,0,20],[0,1,10]]),(1280,720))
        a=finder.search('A5_TOWN_0',image)
        b=finder.search('A5_TOWN_0',shifted)
        self.assertTrue(a.valid and b.valid)
        self.assertEqual((b.center[0]-a.center[0],b.center[1]-a.center[1]),(20,10))

    def test_variant_cannot_use_the_lower_original_template_threshold(self):
        image=np.zeros((720,1280,3),np.uint8)
        template=finder.Template(name='ANCHOR',min_score=.90)
        with (patch.object(finder,'stored_templates',return_value={'ANCHOR':template}),
              patch.object(finder,'_single_template_match',return_value=finder.TemplateMatch(name='ANCHOR',score=.89,valid=True))):
            self.assertFalse(finder.search('ANCHOR',image,threshold=.68).valid)

    def test_non_town_frames_never_become_a5_from_variants(self):
        for name in ('cal-kp-loot.png','cal-online-lobby.png'):
            with self.subTest(name=name):
                image=capture(name)
                self.assertFalse(finder.search(['A5_TOWN_0','A5_TOWN_1'],image).valid)
        self.assertFalse(finder.search(TOWN_MARKERS,np.zeros((720,1280,3),np.uint8)).valid)

    def test_original_references_and_red_portal_still_work(self):
        image=capture('cal-town-red-portal.png')
        self.assertTrue(finder.search('A5_RED_PORTAL',image).valid)
        bank=finder.stored_templates()
        for key in ('A5_TOWN_0','A5_TOWN_1','A5_RED_PORTAL'):
            self.assertEqual(bank[key].name,key)

    def test_readonly_diagnostic_contains_geometry_and_actual_variant_scores(self):
        from cn_vision_diagnostics import save_scene_diagnostic
        with tempfile.TemporaryDirectory() as directory:
            result=save_scene_diagnostic('test-town',image=capture('cal-remote-town-clear-20261126.png'),
                references=['A5_TOWN_0'],output_dir=Path(directory),context={'location':None})
            self.assertIsNotNone(result)
            import json
            report=json.loads(result.read_text(encoding='utf-8'))
            self.assertEqual(report['client_shape'],[720,1280,3])
            self.assertFalse(report['input_sent'])
            self.assertTrue(Path(report['screenshot']).is_file())
            self.assertTrue(any(row['asset'].startswith('A5_TOWN_0__CN_') and row['accepted']
                                and row['threshold']>=.90 for row in report['scores']))

    def test_diagnostic_write_error_never_changes_recovery_control_flow(self):
        from cn_vision_diagnostics import save_scene_diagnostic
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'file';target.write_text('not a directory')
            self.assertIsNone(save_scene_diagnostic('test-town',image=capture('cal-remote-town-clear-20261126.png'),
                references=['A5_TOWN_0'],output_dir=target))

if __name__=='__main__':unittest.main()
