"""Additional-lock integration tests; all game input is mocked."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT/'src'))
import keyboard, mouse
for m,names in ((keyboard,('send','press','release','hook','add_hotkey')),(mouse,('move','click','press','release','hook'))):
    for n in names:
        if hasattr(m,n):setattr(m,n,Mock(side_effect=AssertionError('unmocked input')))
import cn_maintenance as mod
from inventory import belt
from d2rbot.inventory import InventoryPolicy,Footprint,LootKind
from d2rbot.sensors import GridReading

class AdditionalLocks(unittest.TestCase):
    def setUp(self):
        self.policy=InventoryPolicy(extra_locked_cells=((0,0),))
        self.empty=tuple((c,r) for r in range(4) for c in range(8) if (c,r)!=(0,0))
        self.profile=NS(policy=self.policy)
        self.bot=Mock();self.bot._curr_loc="a5_town_start";self.bot._pickit.profile=self.profile;self.bot._pickit.equipment=Mock(pending=False)
        self.t=mod.CNMaintenance(self.bot)
    def test_stack_skips_locked_cell(self):
        self.profile.inventory=Mock(side_effect=[GridReading(tuple(c for c in self.empty if c!=(1,0))),GridReading(self.empty)])
        self.profile.catalog=NS(items=[NS(key='r01',kind=LootKind.RUNE)])
        self.t._park=Mock();self.t._wait=Mock(return_value='frame');self.t._hover_item=Mock(return_value='r01');self.t._transfer_stack=Mock()
        self.assertEqual(self.t.stack_items(),1)
        self.t._hover_item.assert_called_once_with(self.policy.point(Footprint(1,0)))
        self.t._transfer_stack.assert_called_once_with(Footprint(1,0),'r01')
    def test_maintenance_uses_reduced_capacity(self):
        self.t.ensure_merc=Mock();self.t.inventory=Mock(return_value=(GridReading(self.empty),0));self.t.stack_items=Mock()
        self.bot._cn_state.due=True
        self.bot._town_manager.get_act_from_location.return_value="a5"
        self.bot._town_manager._acts={"a5":Mock()}
        with patch.object(mod.common,'close'),patch.object(mod.vendor,'repair',return_value=True):self.t.run()
        self.t.stack_items.assert_not_called();self.bot._cn_state.maintained.assert_called_once()
    def test_corpse_belt_refill_skips_locked_cell(self):
        slot=Mock(return_value=((0,0),'tile'))
        with patch.object(belt,'Config',return_value=NS(cn={'enabled':True})),patch.object(belt.personal,'open',return_value='image'),patch.object(belt.common,'get_slot_pos_and_img',slot),patch.object(belt.common,'close'),patch.object(belt.template_finder,'search',return_value=NS(valid=False)),patch('cn_gui_model.LockSettings.load',return_value=((0,0),)),patch.object(belt.keyboard,'press'),patch.object(belt.keyboard,'release'):
            belt.fill_up_belt_from_inventory(8)
        cells=[tuple(call.args[1:]) for call in slot.call_args_list]
        self.assertEqual(len(cells),31);self.assertNotIn((0,0),cells);self.assertNotIn((8,0),cells)
if __name__=='__main__':unittest.main()
