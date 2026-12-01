"""The CN equipment extension must not make text-only/legacy pickup unsafe."""
from pathlib import Path
import pytest
from d2rbot.ocr import ItemCatalog
from d2rbot.inventory import Footprint, InventoryPolicy

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize("name,key,size", [("狂战斧", "7wa", (2,3)), ("权冠", "ci3", (2,2))])
def test_equipment_catalog_requires_explicit_unique_quality(name,key,size):
    catalog=ItemCatalog.load(ROOT/"profiles/local/item-catalog.json")
    assert catalog.classify(name) is None
    for quality in ("normal","magic","rare","set",None):
        assert catalog.classify(name,quality=quality) is None
    item=catalog.classify(name,quality="unique")
    assert item is not None
    assert item.key == key and item.kind == "unique_equipment"
    assert (item.width,item.height) == size


def test_original_materials_are_unchanged():
    catalog=ItemCatalog.load(ROOT/"profiles/local/item-catalog.json")
    assert len([i for i in catalog.items if i.kind == "rune"]) == 33
    assert len([i for i in catalog.items if i.kind == "flawless_gem"]) == 7
    assert catalog.classify("大紫").key == "rvl"
    assert catalog.classify("500金币").key == "gold"
    assert catalog.classify("权冠铠甲",quality="unique") is None


def test_size_aware_space_is_contiguous_and_cannot_use_locked_columns():
    policy=InventoryPolicy()
    scattered={(0,0),(2,0),(4,0),(6,0),(0,2),(2,2)}
    assert policy.find_space(scattered,2,3) is None
    assert policy.find_space({(c,r) for c in (7,8) for r in range(3)},2,3) is None
    cells={(c,r) for c in (6,7) for r in range(3)}
    assert policy.find_space(cells,2,3) == Footprint(6,0,2,3)


@pytest.mark.parametrize("width,height", [(0,2),(2,0),(True,2),(2,True),(3,5)])
def test_invalid_equipment_dimensions_have_no_space(width,height):
    assert InventoryPolicy().find_space({(c,r) for c in range(10) for r in range(4)},width,height) is None


def test_rectangle_proof_rejects_changed_count_with_wrong_shape_or_other_item_moved():
    policy=InventoryPolicy()
    before={(c,r) for c in range(8) for r in range(4)}
    occupied={(c,r) for c in (1,2) for r in range(3)}
    assert policy.acquired_footprint(before,before-occupied,2,3) == Footprint(1,0,2,3)
    assert policy.acquired_footprint(before,before-{(c,0) for c in range(6)},2,3) is None
    assert policy.acquired_footprint(before-{(7,3)},before-occupied,2,3) is None
    assert policy.acquired_footprint(before,before,2,3) is None
