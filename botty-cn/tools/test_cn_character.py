import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/"src"))
import keyboard
import mouse
for module,names in ((keyboard,("send","press","release","hook","add_hotkey")),(mouse,("move","click","press","release","wheel","hook"))):
    for name in names:
        if hasattr(module,name):
            setattr(module,name,Mock(side_effect=AssertionError("unmocked input")))
from logger import Logger
Logger._current_log_file_path=str(ROOT.parent/"runtime/verification/test_cn_character.log")
from ui import character_select as mod


class FirstOnlineCharacter(unittest.TestCase):
    def setup_driver(self,online=True):
        frame=np.zeros((720,1280,3),np.uint8)
        online_match=SimpleNamespace(valid=True,name="CHARACTER_STATE_ONLINE" if online else "CHARACTER_STATE_OFFLINE")
        selected=SimpleNamespace(valid=True,region=(1033,44,205,61))
        def detect(kind,*args,**kwargs):
            return online_match if kind is mod.ScreenObjects.OnlineStatus else selected
        patches=[patch.object(mod,"grab",return_value=frame),patch.object(mod,"detect_screen_object",side_effect=detect),
                 patch.object(mod,"wait"),patch.object(mod.mouse,"move"),patch.object(mod.mouse,"wheel"),patch.object(mod.mouse,"click"),
                 patch.object(mod,"convert_screen_to_monitor",side_effect=lambda p:p),
                 patch.object(mod,"_cn_read_name",return_value="Sorc1"),patch.object(mod,"_cn_publish"),
                 patch.object(mod,"_cn_lock",Mock(locked=False))]
        for p in patches: p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(patches)])
        return selected

    def test_first_online_selects_top_then_confirms_two_frames(self):
        self.setup_driver()
        self.assertTrue(mod.ensure_cn_character())
        mod.mouse.wheel.assert_called_once()
        self.assertGreater(mod.mouse.wheel.call_args.args[0],0)
        mod.mouse.click.assert_called_once_with(button="left")
        self.assertEqual(mod._cn_read_name.call_count,2)
        mod._cn_lock.accept.assert_called_once()

    def test_offline_never_clicks_or_scrolls(self):
        self.setup_driver(False)
        with self.assertRaisesRegex(RuntimeError,"online_character_required"):
            mod.ensure_cn_character()
        mod.mouse.click.assert_not_called()
        mod.mouse.wheel.assert_not_called()

    def test_second_card_cannot_be_used_as_first(self):
        selected=self.setup_driver()
        selected.region=(1033,125,205,61)
        with self.assertRaisesRegex(RuntimeError,"first_entry"):
            mod.ensure_cn_character()
        mod._cn_lock.accept.assert_not_called()

    def test_before_create_rechecks_without_selecting_any_character(self):
        self.setup_driver()
        mod._cn_lock.locked=True
        self.assertTrue(mod.verify_cn_character())
        mod.mouse.click.assert_not_called()
        mod.mouse.wheel.assert_not_called()
        self.assertEqual(mod._cn_read_name.call_count,2)

    def test_before_create_requires_existing_lock(self):
        self.setup_driver()
        with self.assertRaisesRegex(RuntimeError,"lock_missing"):
            mod.verify_cn_character()
        mod.mouse.click.assert_not_called()

    def test_name_captures_keep_pointer_outside_character_list(self):
        self.setup_driver()
        def capture(**kwargs):
            self.assertTrue(mod.mouse.move.called, "move cursor off name before capture")
            x,y=mod.mouse.move.call_args.args
            lx,ly,lw,lh=mod.Config().ui_roi["character_select"]
            self.assertFalse(lx <= x < lx+lw and ly <= y < ly+lh)
            return np.zeros((720,1280,3),np.uint8)
        mod.grab.side_effect=capture
        self.assertTrue(mod._cn_verify_two_frames())
        self.assertEqual(mod.grab.call_count,2)



class NameTextDetection(unittest.TestCase):
    def test_name_reader_detects_text_before_recognition(self):
        # Padding in a full card-width crop degraded real menu recognition.
        engine=Mock(return_value=([[[[6,3],[70,3],[70,21],[6,21]],"SorcOne",.995]],None))
        with patch.object(mod,"_cn_name_ocr",engine):
            name=mod._cn_read_name(np.zeros((22,194,3),np.uint8))
        self.assertEqual(name,"SorcOne")
        self.assertTrue(engine.call_args.kwargs["use_det"])

    def test_name_reader_rejects_multiple_detected_lines_and_low_confidence(self):
        box=[[1,1],[40,1],[40,20],[1,20]]
        for rows in ([],[[box,"SorcOne",.97]],
                     [[box,"SorcOne",.995],[box,"Other",.999]]):
            with self.subTest(rows=rows), patch.object(mod,"_cn_name_ocr",Mock(return_value=(rows,None))):
                self.assertEqual(mod._cn_read_name(np.zeros((22,194,3),np.uint8)),"")

if __name__=="__main__":unittest.main()
