"""Real CN loot regression with bundled, offline OCR models; no UI input."""

import os, sys, unittest
from pathlib import Path
import cv2

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
from cn_support import CNProfile
from cn_loot_ocr import CNLabelReader


class NativeLootOCR(unittest.TestCase):
    def setUp(self):
        self.catalog = CNProfile().catalog

    def gold_labels(self, text, *, threshold=5000, score=0.99):
        import numpy as np
        box = [[10, 10], [150, 10], [150, 30], [10, 30]]
        reader = CNLabelReader(self.catalog, engine=lambda image: ([(box, text, score)], None), min_gold=threshold)
        return reader.labels(np.zeros((720, 1280, 3), np.uint8), (180, 75, 920, 475))

    def test_gold_threshold_boundary_is_inclusive(self):
        self.assertEqual(self.gold_labels("4999金币"), [])
        self.assertEqual([row[0].key for row in self.gold_labels("5000 金币")], ["gold"])
        self.assertEqual([row[0].key for row in self.gold_labels("12345金币")], ["gold"])

    def test_gold_threshold_is_configurable(self):
        self.assertEqual(self.gold_labels("6000金币", threshold=7000), [])
        self.assertEqual([row[0].key for row in self.gold_labels("6000金币", threshold=0)], ["gold"])

    def test_uncertain_gold_amount_never_picks(self):
        for text, score in (("金币", .99), ("5O00金币", .99), ("5000金币", .97)):
            self.assertEqual(self.gold_labels(text, score=score), [], (text, score))

    def test_gold_filter_does_not_filter_materials_or_rejuv(self):
        for text, key in (("索尔符文", "r12"), ("大紫", "rvl"), ("无瑕的紫宝石", "gzv")):
            self.assertEqual([row[0].key for row in self.gold_labels(text)], [key])

    def test_invalid_gold_threshold_is_rejected(self):
        for value in (-1, True, "5000", 1.5):
            with self.assertRaises(ValueError):
                CNLabelReader(self.catalog, engine=lambda image: (None, None), min_gold=value)

    def test_upscaled_labels_report_original_roi_coordinates(self):
        import numpy as np
        box = [[20, 20], [180, 20], [180, 60], [20, 60]]
        reader = CNLabelReader(self.catalog, engine=lambda image: ([(box, "无瑕的钻石", .99)], None))
        rows = reader.labels(np.zeros((720, 1280, 3), np.uint8), (180, 75, 200, 80), upscale=True)
        self.assertEqual([(item.key, point, score) for item, point, score in rows], [("glw", (230, 95), 99)])

    def test_upscaled_labels_keep_strict_names_confidence_and_bounds(self):
        import numpy as np
        valid = [[20, 20], [180, 20], [180, 60], [20, 60]]
        outside = [[20, 20], [420, 20], [420, 60], [20, 60]]
        for text, score, box in (
            ("无瑕的钻右", .99, valid),
            ("无瑕的钻石护身符", .99, valid),
            ("完美的钻石", .99, valid),
            ("无瑕的钻石", .89, valid),
            ("无瑕的钻石", .99, outside),
        ):
            with self.subTest(text=text, score=score, box=box):
                reader = CNLabelReader(self.catalog, engine=lambda image: ([(box, text, score)], None))
                self.assertEqual(reader.labels(
                    np.zeros((720, 1280, 3), np.uint8), (180, 75, 200, 80), upscale=True
                ), [])

    def test_actual_native_sol_rune_only(self):
        image = cv2.imread(str(ROOT.parent / "runtime/captures/cal-kp-loot.png"))
        rows = CNLabelReader(self.catalog).labels(image, (180, 75, 920, 475))
        self.assertEqual([r[0].key for r in rows], ["r12"])
        self.assertGreater(rows[0][2], 99)
        self.assertTrue(540 < rows[0][1][0] < 620)
        self.assertTrue(325 < rows[0][1][1] < 360)

    def test_native_runes_are_exact_not_fuzzy(self):
        reader = CNLabelReader(self.catalog, engine=lambda image: (None, None))
        for item in self.catalog.items:
            if item.key.startswith("r") and item.key != "rvl":
                self.assertEqual(reader.classify(item.name.split("#")[0]).key, item.key)
        for bad in ("索尔符", "索尔符文铠甲", "复苏药水", "黄宝石", "完美的黄宝石"):
            self.assertIsNone(reader.classify(bad))

    def test_native_full_rejuvenation_does_not_admit_small_potion(self):
        reader = CNLabelReader(self.catalog, engine=lambda image: (None, None))
        self.assertEqual(reader.classify("全面复苏药水").key, "rvl")
        self.assertIsNone(reader.classify("复苏药水"))
        self.assertIsNone(reader.classify("超级治疗药水"))

    def test_low_confidence_and_out_of_region_never_pick(self):
        import numpy as np

        rows = [
            ([[0, 0], [80, 0], [80, 20], [0, 20]], "索尔符文", 0.89),
            ([[-5, 0], [80, 0], [80, 20], [-5, 20]], "索尔符文", 0.99),
        ]
        reader = CNLabelReader(self.catalog, engine=lambda image: (rows, None))
        self.assertEqual(reader.labels(np.zeros((720, 1280, 3), np.uint8), (180, 75, 920, 475)), [])


if __name__ == "__main__":
    unittest.main()
