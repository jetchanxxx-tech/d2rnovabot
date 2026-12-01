"""No input hooks; these tests import only the shared CN pixel/OCR rules."""
import sys
import unittest
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cn_support import CNProfile, MercPresence, LootKind, InventoryPolicy


class SharedRules(unittest.TestCase):
    def test_string_enum_compatible_with_python310(self):
        self.assertEqual(str(LootKind.RUNE), "rune")
        self.assertEqual(LootKind.RUNE, "rune")

    def test_unknown_inventory_or_belt_is_not_capacity(self):
        p = CNProfile()
        image = np.zeros((720, 1280, 3), np.uint8)
        self.assertIsNone(p.inventory(image))
        self.assertIsNone(p.belt(image))
        self.assertFalse(p.policy.may_pick(LootKind.FULL_REJUV, belt_free=None, inventory_free=32))

    def test_only_exact_allowed_labels(self):
        p = CNProfile()
        self.assertEqual(len(p.catalog.items), 43)
        self.assertEqual({i.key for i in p.catalog.items if i.kind == LootKind.UNIQUE_EQUIPMENT}, {"7wa", "ci3"})
        for name in ("狂战斧", "权冠"):
            self.assertIsNone(p.catalog.classify(name))
            self.assertEqual(p.catalog.classify(name, quality="unique").kind, LootKind.UNIQUE_EQUIPMENT)
        self.assertEqual(p.catalog.classify("艾尔符文#01").kind, LootKind.RUNE)
        for label in ("小紫", "完美的红宝石", "超级治疗药水", "foo", "0金币"):
            self.assertIsNone(p.catalog.classify(label))

    def test_merc_requires_continuous_absence_in_active_game(self):
        m = MercPresence(grace=0.8)
        self.assertFalse(m.dead(visible=True, active=True, now=1))
        self.assertFalse(m.dead(visible=False, active=True, now=2))
        self.assertFalse(m.dead(visible=False, active=False, now=3))
        self.assertFalse(m.dead(visible=False, active=True, now=4))
        self.assertTrue(m.dead(visible=False, active=True, now=4.81))
        self.assertFalse(m.dead(visible=True, active=True, now=5))

    def test_locked_two_columns_still_rejected(self):
        from d2rbot.inventory import Footprint
        policy = InventoryPolicy()
        self.assertFalse(policy.may_transfer(Footprint(8, 0)))
        self.assertFalse(policy.may_transfer(Footprint(7, 0, 2, 1)))

if __name__ == "__main__":
    unittest.main()
