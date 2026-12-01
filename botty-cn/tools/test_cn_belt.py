"""Real full-rejuvenation belt regression; no hooks, capture or game input."""
import os,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import cv2
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT); sys.path.insert(0,str(ROOT/'src'))
from cn_support import CNProfile,LootKind

def frame(name):
    image=cv2.imdecode(np.fromfile(ROOT.parent/'runtime/captures'/name,np.uint8),cv2.IMREAD_COLOR)
    assert image is not None,name
    return image

class BeltCapacity(unittest.TestCase):
    def setUp(self):
        self.profile=CNProfile()
        self.image=frame('cal-belt-four-empty-left-20261127.png')

    def test_real_failed_capture_has_four_free_slots_not_unknown(self):
        self.assertFalse(self.profile.visible('belt_expanded',self.image), 'fixture must reproduce the old narrow-header false negative')
        reading=self.profile.belt(self.image)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.empty_cells,tuple((0,r) for r in range(4)))

    def test_original_expanded_belt_still_has_four_free_slots(self):
        self.assertEqual(self.profile.belt(frame('cal-belt-expanded.png')).free,4)

    def test_filling_all_empty_interiors_means_full_not_unknown(self):
        image=self.image.copy(); x,y,w,h=self.profile.sensors['belt'].spec.grid
        for row in range(4):
            top=y+row*h//4+3; bottom=y+(row+1)*h//4-3
            image[top:bottom,x+4:x+36]=image[top:bottom,x+45:x+77]
        reading=self.profile.belt(image)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.free,0)

    def test_upper_frame_missing_is_not_an_expanded_belt(self):
        image=frame('cal-belt-expanded.png')
        image[597:604,724:886]=0
        # The old 7px title still matches; a full-frame check must reject.
        self.assertTrue(self.profile.visible('belt_expanded',image))
        self.assertIsNone(self.profile.belt(image))

    def test_near_constant_or_wrong_size_image_is_unknown(self):
        for image in (None,np.zeros((720,1280,3),np.uint8),self.image[:700]):
            self.assertIsNone(self.profile.belt(image))

    def test_brightness_correlated_but_wrong_border_is_unknown(self):
        image=cv2.add(self.image,np.full_like(self.image,40))
        self.assertIsNone(self.profile.belt(image))

    def test_all_other_existing_scenes_are_not_expanded_belts(self):
        count=0
        for path in (ROOT.parent/'runtime/captures').glob('*.png'):
            if path.name in ('cal-belt-expanded.png','cal-belt-four-empty-left-20261127.png'):continue
            image=cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_COLOR)
            if image is not None and image.shape==(720,1280,3):
                self.assertIsNone(self.profile.belt(image),path.name); count+=1
        self.assertGreater(count,50)

    def test_capacity_replays_real_frame_and_forces_two_new_captures(self):
        import keyboard,mouse
        with patch.multiple(keyboard,send=Mock(side_effect=AssertionError('input')),press=Mock(side_effect=AssertionError('input')),release=Mock(side_effect=AssertionError('input'))):
            import cn_pickit as mod
            picker=mod.CNPickIt.__new__(mod.CNPickIt); picker.profile=self.profile
            with (patch.object(mod.belt,'open',return_value=self.image),patch.object(mod.belt,'close'),
                  patch.object(mod.common,'close'),patch.object(mod,'set_panel_check_paused'),
                  patch.object(mod,'grab',return_value=self.image) as grab,patch.object(mod.cv2,'imwrite')):
                self.assertEqual(picker._capacity(LootKind.FULL_REJUV),(None,4,None,None))
                self.assertEqual(grab.call_args_list,[unittest.mock.call(force_new=True),unittest.mock.call(force_new=True)])

    def test_real_capacity_path_can_confirm_one_rejuvenation_pickup(self):
        import cn_pickit as mod
        after=self.image.copy()
        # Fill only the interior of the empty bottom-left cell, preserving rails.
        after[680:712,728:760]=after[680:712,769:801]
        self.assertEqual(self.profile.belt(after).free,3)
        picker=mod.CNPickIt.__new__(mod.CNPickIt); picker.profile=self.profile
        item=self.profile.catalog.classify("大紫")
        picker._labels=Mock(return_value=[(item,(600,300),99)])
        picker._log=Mock(); char=Mock()
        with (patch.object(mod.belt,'open',return_value=self.image),patch.object(mod.belt,'close'),
              patch.object(mod.common,'close'),patch.object(mod,'set_panel_check_paused'),
              patch.object(mod,'grab',side_effect=[self.image,self.image,after,after]),
              patch.object(mod,'convert_screen_to_monitor',lambda p:p),patch.object(mod,'wait')):
            self.assertTrue(picker._pickup(item,char))
        char.pick_up_item.assert_called_once_with((600,300),item.key)
        picker._log.assert_called_once_with(item,'verified')

if __name__=='__main__':unittest.main()
