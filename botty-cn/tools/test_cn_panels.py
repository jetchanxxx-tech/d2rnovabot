"""Replay the real CN inventory through upstream panel detection; no input."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import cv2
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/'src'))
import keyboard
for name in ('send','press','release','hook','add_hotkey'):
    setattr(keyboard,name,Mock(side_effect=AssertionError('no input in replay')))
from ui_manager import ScreenObjects, detect_screen_object
from inventory import common
from cn_support import CNProfile
import screen
screen.monitor_roi={'left':0,'top':0,'width':1280,'height':720}
screen.monitor_x_range=(0,1279)
screen.monitor_y_range=(0,719)

class CNPanels(unittest.TestCase):
    def test_actual_1877_gold_not_rejected_by_tesseract(self):
        profile=CNProfile()
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-inventory-1877-gold.png"))
        self.assertEqual(profile.gold(image),1877)

    def test_actual_single_digit_seven_gold_is_readable(self):
        profile=CNProfile()
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-inventory-7-gold-20261127.png"))
        self.assertIsNotNone(image)
        self.assertTrue(profile.visible("inventory_open",image))
        self.assertEqual(profile.gold(image),7)

    def test_blank_gold_field_is_unknown_not_zero(self):
        profile=CNProfile()
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-inventory-7-gold-20261127.png"))
        x,y,w,h=profile.data["sensors"]["gold"]["on_hand"]
        image[y:y+h,x:x+w]=0
        self.assertIsNone(profile.gold(image))

    def test_tight_gold_retry_requires_both_readers_to_agree(self):
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-inventory-7-gold-20261127.png"))
        for tess,native,expected in ((7,7,7),(7,1,None),(7,None,None),(None,7,None)):
            with self.subTest(tess=tess,native=native):
                profile=CNProfile()
                with (patch.object(profile.ocr,"number",side_effect=[None,tess]),
                      patch.object(profile.native_reader,"number",side_effect=[None,native])):
                    self.assertEqual(profile.gold(image),expected)

    def test_tight_gold_retry_does_not_lower_native_confidence(self):
        profile=CNProfile()
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-inventory-7-gold-20261127.png"))
        with (patch.object(profile.ocr,"number",side_effect=[None,7]),
              patch.object(profile.native_reader,"engine",return_value=([["7",.97]],None))):
            self.assertIsNone(profile.gold(image))

    def test_actual_zero_gold_is_not_an_ocr_failure(self):
        profile=CNProfile()
        image=cv2.imdecode(np.fromfile(ROOT.parent/"runtime/captures/cal-inventory-zero-gold.png",np.uint8),cv2.IMREAD_COLOR)
        self.assertEqual(profile.gold(image),0)

    def test_actual_recovery_inventory_zero_gold_is_readable(self):
        # This historical fixture predates the live GUI lock overrides.
        with patch("cn_support.LockSettings.load",return_value=()):
            profile=CNProfile()
        image=cv2.imread(str(ROOT.parent/"runtime/captures/cal-recovery-inventory-20261125.png"))
        self.assertEqual(profile.inventory(image).free,32)
        self.assertEqual(profile.gold(image),0)

    def test_nonzero_gold_is_never_zero(self):
        profile=CNProfile()
        image=cv2.imdecode(np.fromfile(ROOT.parent/"runtime/captures/cal-larzuk-vendor.png",np.uint8),cv2.IMREAD_COLOR)
        self.assertEqual(profile.gold(image),661)

    def test_actual_equipment_banks_are_mutually_exclusive(self):
        profile=CNProfile()
        for n in (1,2):
            image=cv2.imdecode(np.fromfile(ROOT.parent/f"runtime/captures/cal-weapon-set-{n}.png",np.uint8),cv2.IMREAD_COLOR)
            self.assertTrue(profile.visible(f"weapon_set_{n}",image))
            self.assertFalse(profile.visible(f"weapon_set_{3-n}",image))

    def test_actual_portal_es_orb_without_accepting_unbuffed_inventory(self):
        profile=CNProfile()
        positive=cv2.imread(str(ROOT.parent/"runtime/captures/cal-es-portal-false-negative-20261125.png"))
        negative=cv2.imread(str(ROOT.parent/"runtime/captures/cal-stash-shared-stable.png"))
        self.assertTrue(profile.visible("energy_shield_portal",positive))
        self.assertFalse(profile.visible("energy_shield_portal",negative))

    def test_actual_inventory_title(self):
        image=cv2.imdecode(np.fromfile(ROOT.parent/'runtime/captures/cal-stash-shared-stable.png',np.uint8),cv2.IMREAD_COLOR)
        self.assertTrue(detect_screen_object(ScreenObjects.RightPanel,image).valid)
        self.assertTrue(common.inventory_is_open(image))

if __name__=='__main__':
    unittest.main()
