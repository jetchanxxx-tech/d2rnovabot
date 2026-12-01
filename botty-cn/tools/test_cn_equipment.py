"""Equipment extension regressions. All captures and keyboard/mouse input are mocked."""
import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/"src"))
import keyboard, mouse
for module,names in ((keyboard,("send","press","release","hook","add_hotkey")),
                     (mouse,("move","click","press","release","hook"))):
    for name in names:
        if hasattr(module,name):
            setattr(module,name,Mock(side_effect=AssertionError("unmocked input")))
from cn_support import CNProfile
from cn_loot_ocr import CNLabelReader
from d2rbot.inventory import Footprint, InventoryPolicy
from d2rbot.sensors import GridReading
import cn_pickit as pickit
import cn_maintenance as maintenance

ALL={(c,r) for c in range(8) for r in range(4)}
POLICY=InventoryPolicy()

class QualityRules(unittest.TestCase):
    def setUp(self):
        self.catalog=CNProfile().catalog

    def labels(self,name,hsv,score=.99):
        image=np.zeros((720,1280,3),np.uint8)
        colour=cv2.cvtColor(np.array([[hsv]],np.uint8),cv2.COLOR_HSV2BGR)[0,0]
        image[102:118,102:188:3]=colour
        box=[[10,10],[100,10],[100,30],[10,30]]
        reader=CNLabelReader(self.catalog,engine=lambda image: ([(box,name,score)],None))
        return reader.labels(image,(90,90,200,80))

    def test_both_exact_unique_names_are_accepted(self):
        for name,key in (("狂战斧","7wa"),("权冠","ci3")):
            self.assertEqual([r[0].key for r in self.labels(name,(23,85,200))],[key])

    def test_antialiased_gold_chinese_labels_with_real_offline_ocr(self):
        from PIL import Image, ImageDraw, ImageFont
        font_path=Path(r"C:\Windows\Fonts\msyh.ttc")
        if not font_path.exists():
            self.skipTest("Windows CN font is not installed")
        frame=Image.new("RGB",(1280,720),(0,0,0))
        draw=ImageDraw.Draw(frame)
        font=ImageFont.truetype(str(font_path),22)
        bgr=cv2.cvtColor(np.array([[[23,85,200]]],np.uint8),cv2.COLOR_HSV2BGR)[0,0]
        for name,y in (("狂战斧",270),("权冠",330)):
            draw.text((550,y),name,font=font,fill=tuple(map(int,bgr[::-1])))
        image=cv2.cvtColor(np.array(frame),cv2.COLOR_RGB2BGR)
        rows=CNLabelReader(self.catalog).labels(image,(180,75,920,475))
        self.assertEqual({row[0].key for row in rows},{"7wa","ci3"})

    def test_white_gray_blue_rare_set_and_orange_names_are_not_unique(self):
        for name in ("狂战斧","权冠"):
            for hsv in ((0,0,255),(0,0,110),(120,120,220),(30,125,240),(60,220,240),(22,220,240)):
                self.assertEqual(self.labels(name,hsv),[],(name,hsv))

    def test_name_alone_and_black_or_low_confidence_cannot_approve_equipment(self):
        reader=CNLabelReader(self.catalog,engine=lambda image:(None,None))
        self.assertIsNone(reader.classify("权冠"))
        self.assertEqual(self.labels("权冠",(0,0,0)),[])
        self.assertEqual(self.labels("权冠",(23,85,200),.89),[])
        self.assertEqual(self.labels("权冠铠甲",(23,85,200)),[])

    def test_small_gold_decoration_does_not_turn_rare_text_into_unique(self):
        image=np.zeros((720,1280,3),np.uint8)
        image[101:119,101:189]=(122,220,240)
        image[101:103,101:105]=(130,165,200)
        box=[[10,10],[100,10],[100,30],[10,30]]
        reader=CNLabelReader(self.catalog,engine=lambda image: ([(box,"权冠",.99)],None))
        self.assertEqual(reader.labels(image,(90,90,200,80)),[])


class JournalRules(unittest.TestCase):
    def setUp(self):
        module=importlib.import_module("cn_equipment")
        self.Journal=module.EquipmentJournal
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"equipment.json"
        self.journal=self.Journal(self.path)
        self.item=CNProfile().catalog.classify("狂战斧",quality="unique")
        self.cells=POLICY.cells(Footprint(0,0,2,3))

    def test_intent_is_saved_before_click_and_validated_after_restart(self):
        self.journal.prepare(self.item,ALL)
        recovered=self.Journal(self.path)
        self.assertTrue(recovered.pending)
        recovered.recover(GridReading(tuple(ALL-self.cells)))
        self.assertEqual(recovered.items,[{"key":"7wa","column":0,"row":0}])
        self.assertIsNone(recovered.intent)
        self.assertTrue(self.Journal(self.path).pending)

    def test_no_pickup_after_interruption_clears_only_unexecuted_intent(self):
        self.journal.prepare(self.item,ALL)
        self.Journal(self.path).recover(GridReading(tuple(ALL)))
        self.assertFalse(self.Journal(self.path).pending)

    def test_confirmed_rectangle_is_not_recorded_from_count_alone(self):
        self.journal.prepare(self.item,ALL)
        with self.assertRaisesRegex(RuntimeError,"equipment_pickup_unverified"):
            self.journal.confirm(GridReading(tuple(ALL-{(c,0) for c in range(6)})))
        self.assertTrue(self.Journal(self.path).pending)
        self.assertEqual(self.Journal(self.path).items,[])

    def test_incomplete_sensor_never_discards_intent(self):
        self.journal.prepare(self.item,ALL)
        with self.assertRaisesRegex(RuntimeError,"equipment_inventory_unreadable"):
            self.journal.recover(None)
        self.assertTrue(self.Journal(self.path).pending)

    def test_corrupt_or_locked_receipts_are_never_silently_reset(self):
        for raw in ("garbage",json.dumps({"version":1,"items":[{"key":"ci3","column":8,"row":0}],"intent":None})):
            self.path.write_text(raw,encoding="utf-8")
            with self.assertRaises((ValueError,RuntimeError)):
                self.Journal(self.path)

    def test_only_two_equipment_keys_can_be_journalled(self):
        rune=CNProfile().catalog.classify("索尔符文#12")
        with self.assertRaisesRegex(RuntimeError,"equipment_invalid_item"):
            self.journal.prepare(rune,ALL)
        self.assertFalse(self.path.exists())

    def test_successful_storage_is_the_only_way_to_remove_a_receipt(self):
        self.journal.prepare(self.item,ALL)
        self.journal.confirm(GridReading(tuple(ALL-self.cells)))
        entry=self.journal.items[0]
        self.journal.stored(entry)
        self.assertFalse(self.Journal(self.path).pending)


class PickupRules(unittest.TestCase):
    def setUp(self):
        module=importlib.import_module("cn_equipment")
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p=pickit.CNPickIt.__new__(pickit.CNPickIt)
        # Synthetic pickup fixtures assume the original right-two-column locks.
        # Keep the live player's GUI overrides out of these historical fixtures.
        with patch("cn_support.LockSettings.load", return_value=()):
            self.p.profile=CNProfile()
        self.p.equipment=module.EquipmentJournal(Path(self.temp.name)/"equipment.json")
        self.item=self.p.profile.catalog.classify("权冠",quality="unique")
        self.cells=POLICY.cells(Footprint(0,0,2,2))
        self.p._capacity=Mock(side_effect=[(GridReading(tuple(ALL)),None,None,None),
            (GridReading(tuple(ALL-self.cells)),None,None,None)])
        self.p._labels=Mock(return_value=[(self.item,(600,300),99)])
        self.p._log=Mock()
        self.char=Mock()
        self.patchers=[patch.object(pickit,"keyboard",Mock()),patch.object(pickit,"wait"),
                       patch.object(pickit,"convert_screen_to_monitor",side_effect=lambda p:p)]
        for p in self.patchers: p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(self.patchers)])

    def test_valid_multi_cell_pickup_is_recorded_for_next_town(self):
        self.assertTrue(self.p._pickup(self.item,self.char))
        self.char.pick_up_item.assert_called_once_with((600,300),"ci3")
        self.assertEqual(self.p.equipment.items,[{"key":"ci3","column":0,"row":0}])
        self.p._log.assert_called_with(self.item,"verified")

    def test_berserker_axe_requires_and_records_all_six_cells(self):
        item=self.p.profile.catalog.classify("狂战斧",quality="unique")
        cells=POLICY.cells(Footprint(1,0,2,3))
        self.p._capacity.side_effect=[(GridReading(tuple(ALL)),None,None,None),
            (GridReading(tuple(ALL-cells)),None,None,None)]
        self.p._labels.return_value=[(item,(600,300),99)]
        self.assertTrue(self.p._pickup(item,self.char))
        self.assertEqual(self.p.equipment.items,[{"key":"7wa","column":1,"row":0}])

    def test_fragmented_free_cells_do_not_cause_a_click(self):
        scattered=tuple((c,r) for c in (0,2,4,6) for r in range(4))
        self.p._capacity.side_effect=None
        self.p._capacity.return_value=(GridReading(scattered),None,None,None)
        self.assertFalse(self.p._pickup(self.item,self.char))
        self.char.pick_up_item.assert_not_called()
        self.assertFalse(self.p.equipment.pending)

    def test_click_failure_preserves_durable_intent(self):
        self.char.pick_up_item.side_effect=RuntimeError("input interrupted")
        with self.assertRaisesRegex(RuntimeError,"input interrupted"):
            self.p._pickup(self.item,self.char)
        self.assertTrue(self.p.equipment.pending)

    def test_unknown_after_capacity_does_not_claim_pickup(self):
        self.p._capacity.side_effect=[(GridReading(tuple(ALL)),None,None,None),(None,None,None,None)]
        with self.assertRaisesRegex(RuntimeError,"cn_pickup_unverified"):
            self.p._pickup(self.item,self.char)
        self.assertTrue(self.p.equipment.pending)
        self.assertEqual(self.p.equipment.items,[])

    def test_changed_label_quality_after_opening_inventory_cancels_click(self):
        self.p._labels.return_value=[]
        self.assertFalse(self.p._pickup(self.item,self.char))
        self.char.pick_up_item.assert_not_called()
        self.assertFalse(self.p.equipment.pending)


class StorageRules(unittest.TestCase):
    def setUp(self):
        module=importlib.import_module("cn_equipment")
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal=module.EquipmentJournal(Path(self.temp.name)/"equipment.json")
        self.profile=CNProfile()
        self.item=self.profile.catalog.classify("权冠",quality="unique")
        self.cells=POLICY.cells(Footprint(0,0,2,2))
        self.old=GridReading(tuple(ALL-self.cells))
        self.new=GridReading(tuple(ALL))
        self.journal.prepare(self.item,ALL)
        self.journal.confirm(self.old)
        self.bot=SimpleNamespace(_pickit=SimpleNamespace(profile=self.profile,equipment=self.journal),
            _char=SimpleNamespace(),_curr_loc="a5_town_start",_cn_state=SimpleNamespace(due=False))
        self.service=maintenance.CNMaintenance(self.bot)
        self.service._park=Mock()
        self.service._select_stash=Mock()
        self.service._hover_equipment=Mock(return_value="ci3")
        self.service._log_equipment=Mock()
        self.before=np.zeros((720,1280,3),np.uint8)
        self.after=self.before.copy()
        self.service._wait=Mock(side_effect=[self.before,self.after])
        self.patchers=[patch.object(maintenance,"keyboard",Mock()),patch.object(maintenance,"mouse",Mock()),
            patch.object(maintenance,"wait"),patch.object(maintenance,"convert_screen_to_monitor",side_effect=lambda p:p),
            patch.object(maintenance,"grab",return_value=self.after),
            patch.object(self.profile,"visible",return_value=True),
            patch.object(self.profile,"inventory",side_effect=[self.old,self.new,self.new])]
        for p in self.patchers: p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(self.patchers)])

    def test_normal_shared_storage_uses_ctrl_click_and_two_rectangle_proofs(self):
        self.assertEqual(self.service.store_equipment(),1)
        self.service._select_stash.assert_called_once_with("shared_stash_selected")
        maintenance.keyboard.press.assert_called_once_with("ctrl")
        maintenance.keyboard.release.assert_called_once_with("ctrl")
        maintenance.mouse.click.assert_called_once_with(button="left")
        self.assertEqual(self.profile.inventory.call_count,3)
        self.assertFalse(self.journal.pending)
        self.service._log_equipment.assert_called_once()

    def test_wrong_tooltip_never_clicks_or_discards_receipt(self):
        self.service._hover_equipment.return_value=None
        with self.assertRaisesRegex(RuntimeError,"equipment_source_unverified"):
            self.service.store_equipment()
        maintenance.mouse.click.assert_not_called()
        self.assertTrue(self.journal.pending)

    def test_full_stash_no_source_change_stops_and_preserves_item(self):
        self.profile.inventory.side_effect=[self.old,self.old]
        with self.assertRaisesRegex(RuntimeError,"equipment_transfer_unverified"):
            self.service.store_equipment()
        self.assertTrue(self.journal.pending)
        maintenance.mouse.click.assert_called_once()

    def test_clearing_other_inventory_cell_or_only_part_of_equipment_is_not_success(self):
        self.profile.inventory.side_effect=[self.old,GridReading(tuple((ALL-self.cells)|{(0,0)}))]
        with self.assertRaisesRegex(RuntimeError,"equipment_transfer_unverified"):
            self.service.store_equipment()
        self.assertTrue(self.journal.pending)

    def test_second_frame_must_also_prove_the_whole_source_rectangle_cleared(self):
        self.profile.inventory.side_effect=[self.old,self.new,self.old]
        with self.assertRaisesRegex(RuntimeError,"equipment_transfer_unverified"):
            self.service.store_equipment()
        self.assertTrue(self.journal.pending)
        maintenance.grab.assert_called_once_with(force_new=True)

    def test_locked_inventory_changes_stop_even_when_source_rectangle_clears(self):
        self.after[372:392,1113:1133]=255
        with self.assertRaisesRegex(RuntimeError,"locked_inventory_changed"):
            self.service.store_equipment()
        self.assertTrue(self.journal.pending)

    def test_shared_tab_must_still_be_selected_after_transfer(self):
        self.profile.visible.side_effect=lambda name,image: name!="shared_stash_selected" or image is self.before
        with self.assertRaisesRegex(RuntimeError,"equipment_shared_unverified"):
            self.service.store_equipment()
        self.assertTrue(self.journal.pending)

    def test_ctrl_is_released_on_click_failure(self):
        maintenance.mouse.click.side_effect=RuntimeError("click failed")
        with self.assertRaisesRegex(RuntimeError,"click failed"):
            self.service.store_equipment()
        maintenance.keyboard.release.assert_called_once_with("ctrl")
        self.assertTrue(self.journal.pending)

    def test_pending_equipment_is_stored_next_town_even_when_twenty_route_maintenance_not_due(self):
        self.service.ensure_merc=Mock()
        self.service.inventory=Mock(side_effect=[(self.old,0),(self.new,0)])
        self.service._open_stash=Mock()
        self.service.store_equipment=Mock(return_value=1)
        self.service.stack_items=Mock()
        with patch.object(maintenance.common,"close"):
            self.service.run()
        self.service._open_stash.assert_called_once()
        self.service.store_equipment.assert_called_once()
        self.service.stack_items.assert_not_called()

    def test_two_matching_unique_tooltip_frames_approve_only_the_recorded_type(self):
        del self.service._hover_equipment
        reader=Mock()
        reader.labels.return_value=[(self.item,(100,100),99)]
        self.profile._native_reader=reader
        self.assertEqual(self.service._hover_equipment((860,383)),"ci3")
        self.assertEqual(reader.labels.call_count,2)
        self.assertTrue(all(c.kwargs == {"force_new":True} for c in maintenance.grab.call_args_list))

    def test_tooltip_requires_two_matching_unique_frames(self):
        del self.service._hover_equipment
        reader=Mock()
        reader.labels.side_effect=[[(self.item,(100,100),99)],[]]
        self.profile._native_reader=reader
        self.assertIsNone(self.service._hover_equipment((860,383)))
        self.assertEqual(reader.labels.call_count,2)


if __name__=="__main__": unittest.main()
