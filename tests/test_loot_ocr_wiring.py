"""Offline OCR opt-in must survive profile parsing and reach the actual Runner."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from d2rbot.config import Config, Profile
from d2rbot.runner import Runner
from d2rbot.state import StateStore
from tests.test_config_state import config_data

CATALOG = Path(__file__).parent / "fixtures/calibration/item-catalog.json"


def raw_profile():
    return {
        "version": 1,
        "calibrated": False,
        "templates": {},
        "meters": {},
        "routes": {},
        "loot_ocr": {
            "catalog": "items.json",
            "roi": [20, 100, 1080, 450],
            "tessdata": "ocr/tessdata",
        },
    }


def assets(base):
    (base / "items.json").write_bytes(CATALOG.read_bytes())
    models = base / "ocr/tessdata"
    models.mkdir(parents=True)
    for lang in ("chi_sim", "eng"):
        (models / (lang + ".traineddata")).write_bytes(b"test fixture only")


def enabled_config(base):
    raw = config_data()
    raw["loot"]["enabled"] = True
    return Config.from_dict(raw, base)


def test_ocr_profile_resolves_only_profile_relative_local_assets(tmp_path):
    p = Profile.from_dict(raw_profile(), tmp_path)
    assert p.loot_ocr.catalog == tmp_path / "items.json"
    assert p.loot_ocr.tessdata == tmp_path / "ocr/tessdata"
    assert p.loot_ocr.roi == (20, 100, 1080, 450)


@pytest.mark.parametrize(
    "key,value",
    [
        ("catalog", "../escape.json"),
        ("catalog", "C:/outside/items.json"),
        ("tessdata", "../outside"),
        ("tessdata", ""),
        ("roi", [0, 0, 1281, 200]),
        ("roi", [0, 0, 100, 720]),
        ("unexpected", True),
    ],
)
def test_ocr_profile_rejects_escape_hud_and_unknown_fields(tmp_path, key, value):
    raw = raw_profile()
    raw["loot_ocr"][key] = value
    with pytest.raises(ValueError):
        Profile.from_dict(raw, tmp_path)


def test_ocr_enabled_preflight_does_not_require_template_whitelist(tmp_path):
    assets(tmp_path)
    p = Profile.from_dict(raw_profile(), tmp_path)
    issues = p.live_issues(enabled_config(tmp_path))
    assert not any("whitelist templates" in s or "kind metadata" in s for s in issues)
    assert "missing OCR loot gold sensor: on_hand" in issues
    assert any("inventory/belt sensor" in s for s in issues)


def test_ocr_preflight_requires_a_valid_exact_catalog_and_both_language_models(tmp_path):
    assets(tmp_path)
    p = Profile.from_dict(raw_profile(), tmp_path)
    cfg = enabled_config(tmp_path)
    (tmp_path / "items.json").write_text(json.dumps({"version": 999}), encoding="utf-8")
    (tmp_path / "ocr/tessdata/chi_sim.traineddata").unlink()
    issues = p.live_issues(cfg)
    assert "invalid or missing OCR loot catalog" in issues
    assert "missing OCR language model: chi_sim" in issues
    assert "missing OCR language model: eng" not in issues


def test_legacy_profile_keeps_template_preflight(tmp_path):
    raw = raw_profile()
    del raw["loot_ocr"]
    p = Profile.from_dict(raw, tmp_path)
    assert p.loot_ocr is None
    assert "loot enabled without whitelist templates" in p.live_issues(enabled_config(tmp_path))


def test_runner_injects_profile_ocr_into_loot_controller(tmp_path, monkeypatch):
    import d2rbot.loot as loot_module

    assets(tmp_path)
    p = Profile.from_dict(raw_profile(), tmp_path)
    cfg = enabled_config(tmp_path)
    ctl = SimpleNamespace(profile=p, cfg=cfg, event_sink=None)
    calls = []

    class Pickup:
        def __init__(self, control, **kwargs):
            assert control is ctl
            calls.append(kwargs)

        def run(self):
            return 7

    monkeypatch.setattr(loot_module, "LootController", Pickup)
    result = Runner(ctl, StateStore(tmp_path / "state.json"))._loot()
    assert result == 7
    assert calls[0]["catalog"] == tmp_path / "items.json"
    assert calls[0]["loot_roi"] == p.loot_ocr.roi
    assert calls[0]["ocr"].tessdata == tmp_path / "ocr/tessdata"


def test_runner_disabled_loot_does_not_instantiate_or_read_ocr(tmp_path, monkeypatch):
    import d2rbot.loot as loot_module

    cfg = Config.from_dict(config_data(), tmp_path)
    p = Profile.from_dict(raw_profile(), tmp_path)
    ctl = SimpleNamespace(profile=p, cfg=cfg, event_sink=None)

    def forbidden(*a, **k):
        pytest.fail("disabled OCR must not be constructed")

    monkeypatch.setattr(loot_module, "LootController", forbidden)
    assert Runner(ctl, StateStore(tmp_path / "state.json"))._loot() == 0
