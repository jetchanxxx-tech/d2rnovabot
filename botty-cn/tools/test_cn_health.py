import os,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT/"src"))
import keyboard,mouse
for m,names in ((keyboard,("send","press","release","hook","add_hotkey")),(mouse,("move","click","press","release","hook"))):
    for n in names:
        if hasattr(m,n):setattr(m,n,Mock(side_effect=AssertionError("unmocked input")))
import health_manager as mod

class MissingMerc(unittest.TestCase):
    def test_missing_portrait_in_combat_uses_grace_then_signals_exit(self):
        h=mod.HealthManager()
        cfg=SimpleNamespace(cn={"enabled":True},char={"use_merc":True})
        with patch.object(mod,"Config",return_value=cfg),patch.object(mod,"get_pause_state",return_value=False), \
             patch.object(mod,"is_visible",side_effect=lambda obj,img: obj==mod.ScreenObjects.InGame), \
             patch.object(mod.time,"monotonic",side_effect=[0,0.9]):
            self.assertFalse(h._cn_merc_missing("frame"))
            self.assertTrue(h._cn_merc_missing("frame"))

    def test_loading_screen_is_not_merc_death(self):
        h=mod.HealthManager()
        cfg=SimpleNamespace(cn={"enabled":True},char={"use_merc":True})
        with patch.object(mod,"Config",return_value=cfg),patch.object(mod,"get_pause_state",return_value=False), \
             patch.object(mod,"is_visible",return_value=False),patch.object(mod.time,"monotonic",side_effect=[0,9]):
            self.assertFalse(h._cn_merc_missing("frame"))
            self.assertFalse(h._cn_merc_missing("frame"))

if __name__=="__main__": unittest.main()
