"""Exercise the real CN pickup routine with mocked captures/input."""
import os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT); sys.path.insert(0,str(ROOT/"src"))
import keyboard, mouse
for m,names in ((keyboard,("send","press","release","hook","add_hotkey")),(mouse,("move","click","press","release","hook"))):
    for n in names:
        if hasattr(m,n): setattr(m,n,Mock(side_effect=AssertionError("unmocked input")))
import cn_pickit as mod
from cn_support import CNProfile, LootKind

class ExactPickup(unittest.TestCase):
    def setUp(self):
        self.p=mod.CNPickIt.__new__(mod.CNPickIt)
        self.p.profile=CNProfile()
        self.p._capacity=Mock()
        self.p._labels=Mock()
        self.p._log=Mock()
        self.char=Mock()
        self.input_patch=patch.object(mod,"keyboard",Mock())
        self.input_patch.start(); self.addCleanup(self.input_patch.stop)
        self.patch=patch.object(mod,"wait")
        self.patch.start(); self.addCleanup(self.patch.stop)

    def test_live_labels_use_native_reader_not_fullscreen_tesseract(self):
        import numpy as np
        image=np.zeros((720,1280,3),np.uint8)
        self.p.label_reader=Mock()
        self.p.label_reader.labels.return_value=[]
        with patch.object(mod,"grab",return_value=image), patch.object(mod.cv2,"imwrite"):
            mod.CNPickIt._labels(self.p)
        self.p.label_reader.labels.assert_called_once_with(image,(180,75,920,475))

    def test_hold_labels_and_release_even_when_ocr_fails(self):
        self.p.timeout = 30
        self.p._labels.side_effect = RuntimeError("probe OCR failure")
        with patch.object(mod, "keyboard") as kb, patch.object(mod, "Config", return_value=SimpleNamespace(char={"show_items":"alt"})):
            with self.assertRaisesRegex(RuntimeError, "probe OCR failure"):
                self.p.pick_up_items(self.char)
            kb.press.assert_not_called()
            kb.release.assert_called_once_with("alt")

    def test_event_logger_matches_original_logger_signature(self):
        import tempfile
        item=self.p.profile.catalog.classify("大紫")
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.jsonl"
            with patch.object(mod,"Path",return_value=path), patch.object(mod.Logger,"info",autospec=True) as log:
                mod.CNPickIt._log(self.p,item,"verified")
                log.assert_called_once()
            self.assertIn('"key": "rvl"',path.read_text(encoding="utf-8"))

    def test_belt_full_never_clicks_rejuv(self):
        item=self.p.profile.catalog.classify("大紫")
        self.p._capacity.return_value=(None,0,None,None)
        self.assertFalse(self.p._pickup(item,self.char))
        self.char.pick_up_item.assert_not_called()

    def test_rejuv_full_and_unknown_have_different_event_reasons(self):
        item = self.p.profile.catalog.classify("大紫")
        for free, reason in ((0, "skipped_belt_full"), (None, "skipped_belt_unreadable")):
            self.p._log.reset_mock()
            self.p._capacity.return_value = (None, free, None, None)
            self.assertFalse(self.p._pickup(item, self.char))
            self.p._log.assert_called_once_with(item, reason)
        self.char.pick_up_item.assert_not_called()

    def test_production_reader_receives_configured_gold_threshold(self):
        profile = Mock()
        with patch.object(mod, "CNProfile", return_value=profile), patch.object(mod, "Config", return_value=SimpleNamespace(cn={"min_gold_pickup": 7000})), patch("cn_equipment.EquipmentJournal"):
            picker = mod.CNPickIt()
        self.assertEqual(picker.label_reader.min_gold, 7000)

    def test_unknown_inventory_never_clicks_rune(self):
        item=self.p.profile.catalog.classify("艾尔符文#01")
        self.p._capacity.return_value=(None,None,None,None)
        self.assertFalse(self.p._pickup(item,self.char))
        self.char.pick_up_item.assert_not_called()

    def test_popup_is_followed_by_fresh_label_localization(self):
        item=self.p.profile.catalog.classify("艾尔符文#01")
        before=SimpleNamespace(free=12); after=SimpleNamespace(free=11)
        self.p.profile.policy=Mock()
        self.p.profile.policy.may_pick.return_value=True
        self.p._capacity.side_effect=[(before,None,None,"before"),(after,None,None,"after")]
        self.p._labels.return_value=[(item,(600,300),97)]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            self.assertTrue(self.p._pickup(item,self.char))
        self.char.move.assert_called_once_with((600,300),force_tp=True)
        self.char.pick_up_item.assert_called_once_with((600,300),item.key)
        self.p.profile.policy.verify_locked.assert_called_once_with("before","after")

    def test_disappearance_alone_does_not_prove_collection(self):
        item=self.p.profile.catalog.classify("大紫")
        self.p._capacity.return_value=(None,2,None,None)
        self.p._labels.return_value=[(item,(600,300),97)]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            with self.assertRaisesRegex(RuntimeError,"pickup_unverified"):
                self.p._pickup(item,self.char)

    def test_far_stair_gem_is_approached_and_relocated_before_pickup(self):
        item=self.p.profile.catalog.classify("无瑕的绿宝石")
        self.assertIsNotNone(item)
        before=SimpleNamespace(free=17); after=SimpleNamespace(free=16)
        self.p.profile.policy=Mock()
        self.p.profile.policy.may_pick.return_value=True
        self.p._capacity.side_effect=[(before,None,None,None),(after,None,None,None)]
        # Live k3c17: lower stairs, roughly (246,484), beyond item_dist=267.
        self.p._labels.side_effect=[[(item,(246,484),99)],[(item,(608,318),99)]]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            self.assertTrue(self.p._pickup(item,self.char))
        self.char.move.assert_called_once_with((246,484),force_tp=True)
        self.char.pick_up_item.assert_called_once_with((608,318),item.key)
        self.assertEqual(self.p._labels.call_count,2)

    def test_unreachable_loot_has_bounded_approach_and_never_uses_stale_click(self):
        item=self.p.profile.catalog.classify("无瑕的绿宝石")
        self.p.profile.policy=Mock()
        self.p.profile.policy.may_pick.return_value=True
        self.p._capacity.return_value=(SimpleNamespace(free=17),None,None,None)
        self.p._labels.return_value=[(item,(246,484),99)]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            self.assertFalse(self.p._pickup(item,self.char))
        self.assertEqual(self.char.move.call_count,2)
        self.char.pick_up_item.assert_not_called()
        self.assertEqual(self.p._capacity.call_count,1)
        self.p._log.assert_called_once_with(item,"skipped_out_of_reach")

    def test_gold_within_upstream_radius_but_across_wall_is_approached(self):
        item=self.p.profile.catalog.classify("11477金币")
        self.assertIsNotNone(item)
        inventory=SimpleNamespace(free=17)
        self.p.profile.policy=Mock()
        self.p.profile.policy.may_pick.return_value=True
        self.p._capacity.side_effect=[(inventory,None,201469,None),
                                     (inventory,None,212946,None)]
        # Live k3c18: ~241px, inside upstream267 but on lower side of wall.
        self.p._labels.side_effect=[[(item,(447,505),99)],[(item,(622,323),99)]]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            self.assertTrue(self.p._pickup(item,self.char))
        self.char.move.assert_called_once_with((447,505),force_tp=True)
        self.char.pick_up_item.assert_called_once_with((622,323),item.key)

    def test_label_vanishing_after_approach_is_not_claimed_as_pickup(self):
        item=self.p.profile.catalog.classify("无瑕的绿宝石")
        self.p.profile.policy=Mock()
        self.p.profile.policy.may_pick.return_value=True
        self.p._capacity.return_value=(SimpleNamespace(free=17),None,None,None)
        self.p._labels.side_effect=[[(item,(246,484),99)],[]]
        with patch.object(mod,"convert_screen_to_monitor",lambda p:p):
            self.assertFalse(self.p._pickup(item,self.char))
        self.char.pick_up_item.assert_not_called()
        self.p._log.assert_called_once_with(item,"skipped_label_after_approach")

    def test_stale_label_not_clicked_after_popup(self):
        item=self.p.profile.catalog.classify("大紫")
        self.p._capacity.return_value=(None,2,None,None)
        self.p._labels.return_value=[]
        self.assertFalse(self.p._pickup(item,self.char))
        self.char.pick_up_item.assert_not_called()

if __name__=="__main__": unittest.main()
