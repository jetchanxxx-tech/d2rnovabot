import json
from pathlib import Path

import numpy as np
import pytest

from d2rbot.ocr import ItemCatalog, OfflineOCR, parse_tsv

BASE = Path(__file__).resolve().parents[1]


def test_local_mod_catalog_is_exact_and_recipe_lines_are_not_loot():
    catalog = ItemCatalog.load(BASE / "tests/fixtures/calibration/item-catalog.json")
    assert len(catalog.items) == 41
    assert catalog.classify("大紫").key == "rvl"
    assert catalog.classify("无瑕的紫宝石").kind == "flawless_gem"
    assert catalog.classify("佐德符文 #33").key == "r33"
    for text in [
        "小紫",
        "完美的紫宝石",
        "[x2+无瑕的红宝石]",
        "假冒佐德符文#33",
        "无瑕的红宝石配方",
    ]:
        assert catalog.classify(text) is None
    assert catalog.classify("800 金币").kind == "gold"
    assert catalog.classify("0 金币") is None


def test_tsv_groups_only_same_line_and_rejects_low_confidence():
    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv += "5\t1\t1\t1\t1\t1\t10\t20\t20\t12\t96.5\t佐德\n"
    tsv += "5\t1\t1\t1\t1\t2\t31\t20\t40\t12\t92\t符文#33\n"
    tsv += "5\t1\t1\t1\t2\t1\t10\t40\t20\t12\t50\t大紫\n"
    lines = parse_tsv(tsv, min_confidence=90)
    assert len(lines) == 1
    assert lines[0].text == "佐德符文#33"
    assert lines[0].point == (40, 26)


def test_digit_sensor_rejects_disagreement_or_non_digits(monkeypatch):
    import numpy as np

    engine = OfflineOCR()
    im = np.zeros((30, 100, 3), np.uint8)
    replies = iter(["800001", "800007"])
    monkeypatch.setattr(engine, "_text", lambda *a, **k: next(replies))
    assert engine.number(im) is None
    replies = iter(["800001", "800001"])
    assert engine.number(im) == 800001
    replies = iter(["800O01", "800001"])
    assert engine.number(im) is None


def test_ocr_does_not_depend_on_global_tessdata_config_files(tmp_path, monkeypatch):
    import subprocess

    import numpy as np

    exe = tmp_path / "tesseract.exe"
    exe.touch()
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"header\n", b"")

    monkeypatch.setattr(subprocess, "run", run)
    OfflineOCR(executable=exe, tessdata=tmp_path)._run(np.zeros((30, 60, 3), np.uint8))
    assert "tessedit_create_tsv=1" in calls[0]


CATALOG_PATH = BASE / "tests/fixtures/calibration/item-catalog.json"


def label_tsv(text="大紫", *, confidence="96", left=402, top=406, width=20, height=12):
    return (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        f"5\t1\t1\t1\t1\t1\t{left}\t{top}\t{width}\t{height}\t{confidence}\t{text}\n"
    )


def test_catalog_covers_all_33_runes_seven_flawless_including_skull_and_only_rvl():
    catalog = ItemCatalog.load(CATALOG_PATH)
    assert {i.key for i in catalog.items if i.kind == "rune"} == {f"r{n:02d}" for n in range(1, 34)}
    assert {i.key for i in catalog.items if i.kind == "flawless_gem"} == {
        "gzv",
        "gly",
        "glb",
        "glg",
        "glr",
        "glw",
        "skl",
    }
    assert catalog.classify("无瑕疵的头骨宝石").key == "skl"
    for item in catalog.items:
        assert catalog.classify(item.name) == item


@pytest.mark.parametrize("confidence", ["nan", "NaN", "inf", "-inf", "101", "-1", "", "unknown"])
def test_tsv_rejects_unknown_nonfinite_or_out_of_range_confidence(confidence):
    assert parse_tsv(label_tsv(confidence=confidence)) == []


@pytest.mark.parametrize("threshold", [0, 80, 101, float("nan"), float("inf"), True])
def test_label_threshold_cannot_disable_high_confidence_guard(monkeypatch, threshold):
    engine = OfflineOCR()
    monkeypatch.setattr(engine, "_run", lambda *a, **k: label_tsv(confidence="85"))
    assert (
        engine.labels(
            np.zeros((720, 1280, 3), np.uint8),
            (500, 300, 200, 180),
            ItemCatalog.load(CATALOG_PATH),
            min_confidence=threshold,
        )
        == []
    )


@pytest.mark.parametrize(
    "roi",
    [
        None,
        (-1, 0, 10, 10),
        (0, 0, 0, 20),
        (1200, 0, 200, 20),
        (0, 700, 20, 40),
        (True, 0, 10, 10),
        (0, 0, 10.5, 20),
    ],
)
def test_label_roi_is_validated_before_ocr(monkeypatch, roi):
    engine = OfflineOCR()
    calls = []
    monkeypatch.setattr(engine, "_run", lambda *a, **k: calls.append(True) or label_tsv())
    assert (
        engine.labels(np.zeros((720, 1280, 3), np.uint8), roi, ItemCatalog.load(CATALOG_PATH)) == []
    )
    assert not calls


@pytest.mark.parametrize(
    "geometry",
    [dict(left=-1), dict(top=-1), dict(width=0), dict(height=-1), dict(left=0, width=900)],
)
def test_labels_reject_boxes_not_fully_inside_original_roi(monkeypatch, geometry):
    engine = OfflineOCR()
    monkeypatch.setattr(engine, "_run", lambda *a, **k: label_tsv(**geometry))
    assert (
        engine.labels(
            np.zeros((720, 1280, 3), np.uint8), (500, 300, 200, 180), ItemCatalog.load(CATALOG_PATH)
        )
        == []
    )


@pytest.mark.parametrize(
    "entry",
    [
        {"key": "rvs", "name": "小紫", "kind": "full_rejuvenation"},
        {"key": "rvl", "name": "小紫", "kind": "full_rejuvenation"},
        {"key": "gzv", "name": "完美的紫宝石", "kind": "flawless_gem"},
        {"key": "r33", "name": "佐德符文#33", "kind": "full_rejuvenation"},
        {"key": "r33", "name": "佐德符文#32", "kind": "rune"},
        {"key": "r33", "name": "佐德符文#33配方", "kind": "rune"},
    ],
)
def test_catalog_cannot_redefine_allowlist_via_names_keys_or_kinds(tmp_path, entry):
    path = tmp_path / "catalog.json"
    path.write_text(
        json.dumps({"version": 1, "locale": "zhCN-Will", "items": [entry]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="catalog"):
        ItemCatalog.load(path)


@pytest.mark.parametrize(
    "raw",
    [
        [],
        None,
        {"version": True, "locale": "zhCN-Will", "items": []},
        {"version": 1, "locale": "unknown", "items": []},
    ],
)
def test_invalid_catalog_schema_fails_closed(tmp_path, raw):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="catalog"):
        ItemCatalog.load(path)


def test_extra_tsv_columns_cannot_hide_recipe_suffix(monkeypatch):
    engine = OfflineOCR()
    monkeypatch.setattr(engine, "_run", lambda *a, **k: label_tsv("大紫\t配方"))
    assert (
        engine.labels(
            np.zeros((720, 1280, 3), np.uint8), (500, 300, 200, 180), ItemCatalog.load(CATALOG_PATH)
        )
        == []
    )


def test_unknown_word_confidence_cannot_hide_behind_a_known_word():
    tsv = label_tsv("佐德", confidence="96")
    tsv += "5\t1\t1\t1\t1\t2\t430\t406\t40\t12\tnan\t符文#33\n"
    assert parse_tsv(tsv) == []


@pytest.mark.parametrize("text", [None, 33, "大\n紫", "佐德符文#33\x00"])
def test_nonstring_or_multiline_label_is_not_an_exact_catalog_match(text):
    assert ItemCatalog.load(CATALOG_PATH).classify(text) is None


def test_optional_label_boxes_are_in_client_coordinates_without_breaking_triples(monkeypatch):
    engine = OfflineOCR()
    monkeypatch.setattr(engine, "_run", lambda *a, **k: label_tsv())
    image = np.zeros((720, 1280, 3), np.uint8)
    catalog = ItemCatalog.load(CATALOG_PATH)
    simple = engine.labels(image, (500, 300, 200, 180), catalog)
    boxed = engine.labels(image, (500, 300, 200, 180), catalog, include_boxes=True)
    assert len(simple) == len(boxed) == 1
    assert boxed[0][:3] == simple[0]
    assert boxed[0][3] == (597, 398, 6, 4)


def test_duplicate_tsv_header_cannot_replace_forbidden_text():
    header, row = label_tsv("小紫").splitlines()
    assert parse_tsv(header + "\ttext\n" + row + "\t大紫\n") == []


@pytest.mark.parametrize("line_id", ["", "unknown", "-1", "0"])
def test_tsv_requires_known_positive_line_identity(line_id):
    header, row = label_tsv().splitlines()
    fields = row.split("\t")
    fields[4] = line_id
    assert parse_tsv(header + "\n" + "\t".join(fields) + "\n") == []
