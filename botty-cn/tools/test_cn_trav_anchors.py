"""Saved legacy route anchors; Council combat geometry is in test_cn_trav."""
import unittest
import json
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


class CouncilAnchors(unittest.TestCase):
    def test_saved_council_frames_have_same_world_center_cn_anchors(self):
        cases = json.loads((ROOT.parent / "runtime/verification/023-live/trav-anchor-calibration-proof.json").read_text())
        for case in cases:
            stamp = case["image"]
            frame = cv2.imread(str(ROOT / "log/screenshots/info" / stamp), 0)[:653]
            for key, anchor in case["anchors"].items():
                center = anchor["target_center"]
                with self.subTest(frame=stamp, anchor=key):
                    best = (-1, None)
                    for path in (ROOT / "assets/templates/trav").glob(key + "__cn_*.png"):
                        pixels = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
                        crop = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
                        mask = pixels[:,:,3] if pixels.shape[2] == 4 else None
                        result = cv2.matchTemplate(frame, crop, cv2.TM_CCOEFF_NORMED, mask=mask)
                        import numpy as np
                        np.nan_to_num(result, copy=False, nan=0, posinf=0, neginf=0)
                        _, score, _, pos = cv2.minMaxLoc(result)
                        if score > best[0]:
                            best = score, (pos[0] + crop.shape[1]/2, pos[1] + crop.shape[0]/2)
                    self.assertGreaterEqual(best[0], .90)
                    self.assertLessEqual(max(abs(a-b) for a,b in zip(best[1], center)), 8)


if __name__ == "__main__":
    unittest.main()
