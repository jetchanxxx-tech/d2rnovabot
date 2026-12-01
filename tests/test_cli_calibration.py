import json
import sys

import cv2
import numpy as np
import pytest

from d2rbot.calibration import add_template, seal_profile
from d2rbot.cli import main
from d2rbot.config import load_config, load_profile


def initialize(tmp_path):
    config = tmp_path / "config.local.toml"
    assert main(["--config", str(config), "init"]) == 0
    cfg = load_config(config)
    return config, cfg


def test_init_writes_safe_defaults_and_does_not_overwrite(tmp_path):
    config, cfg = initialize(tmp_path)
    assert cfg.game.mode == "online"
    assert cfg.keys.thunder_storm
    assert cfg.paths.profile.is_file()
    assert not load_profile(cfg.paths.profile).calibrated
    before = config.read_bytes()
    assert main(["--config", str(config), "init"]) == 2
    assert config.read_bytes() == before


def test_check_and_default_run_never_import_desktop_or_emit_input(tmp_path, monkeypatch, capsys):
    config, _ = initialize(tmp_path)
    monkeypatch.setitem(sys.modules, "d2rbot.windows", None)
    for args in [["check"], ["run"], ["run", "--live"]]:
        assert main(["--config", str(config), *args]) == 2
    text = capsys.readouterr().out
    assert "dry_run" in text
    assert "not marked calibrated" in text


def test_config_password_is_rejected_without_echo(tmp_path, capsys):
    config, _ = initialize(tmp_path)
    config.write_text(
        config.read_text(encoding="utf-8") + '\npassword="VERY_PRIVATE_PASSWORD"\n',
        encoding="utf-8",
    )
    assert main(["--config", str(config), "check"]) == 2
    output = capsys.readouterr()
    assert "VERY_PRIVATE_PASSWORD" not in output.out + output.err


def test_template_calibration_crops_real_input_image_and_blocks_traversal(tmp_path):
    _, cfg = initialize(tmp_path)
    rng = np.random.default_rng(42)
    image = rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8)
    screenshot = tmp_path / "screen.png"
    cv2.imwrite(str(screenshot), image)
    add_template(
        cfg.paths.profile, screenshot, "online_selected", (10, 20, 30, 40), (0, 0, 100, 100)
    )
    profile = load_profile(cfg.paths.profile)
    spec = profile.templates["online_selected"]
    assert cv2.imread(str(spec.file)).shape == (40, 30, 3)
    assert spec.roi == (0, 0, 100, 100)
    with pytest.raises(ValueError):
        add_template(cfg.paths.profile, screenshot, "../escape", (0, 0, 10, 10), (0, 0, 20, 20))
    with pytest.raises(ValueError):
        add_template(
            cfg.paths.profile, screenshot, "online_selected", (0, 0, 10, 10), (0, 0, 20, 20)
        )


def test_incomplete_profile_cannot_be_sealed(tmp_path):
    _, cfg = initialize(tmp_path)
    with pytest.raises(ValueError):
        seal_profile(cfg.paths.profile, cfg)
    assert not load_profile(cfg.paths.profile).calibrated


def test_offline_image_replay_has_no_native_adapter_and_no_password(tmp_path, monkeypatch, capsys):
    config, cfg = initialize(tmp_path)
    monkeypatch.setitem(sys.modules, "d2rbot.windows", None)
    monkeypatch.delenv("D2RBOT_GAME_PASSWORD", raising=False)
    images = tmp_path / "frames"
    images.mkdir()
    cv2.imwrite(str(images / "001.png"), np.zeros((720, 1280, 3), np.uint8))
    assert main(["--config", str(config), "replay", str(images)]) == 0
    text = capsys.readouterr().out
    assert "offline_analysis" in text
    assert '"merc_mana_supported": false' in text


def test_profile_meter_and_route_commands_validate_without_executing(tmp_path, monkeypatch):
    config, cfg = initialize(tmp_path)
    monkeypatch.setitem(sys.modules, "d2rbot.windows", None)
    assert (
        main(
            [
                "--config",
                str(config),
                "meter",
                "health",
                "--rect",
                "0,0,10,10",
                "--fill-min",
                "0,0,180",
                "--fill-max",
                "20,20,255",
                "--empty-min",
                "0,0,0",
                "--empty-max",
                "20,20,20",
            ]
        )
        == 0
    )
    assert "health" in load_profile(cfg.paths.profile).meters
    route_file = tmp_path / "route.json"
    route_file.write_text(json.dumps([{"kind": "wait", "expect": "undefined"}]))
    assert main(["--config", str(config), "route", "town_to_portal", str(route_file)]) == 2
    assert not load_profile(cfg.paths.profile).routes


def test_cli_help_forces_utf8_even_with_legacy_windows_pipe_encoding():
    import os
    import subprocess

    env = {**os.environ, "PYTHONIOENCODING": "cp936"}
    result = subprocess.run(
        [sys.executable, "-m", "d2rbot", "--help"], capture_output=True, env=env, check=False
    )
    assert result.returncode == 0
    assert "国服" in result.stdout.decode("utf-8")


def test_observation_output_reports_capacity_unknown_as_null():
    from d2rbot.cli import observation_json
    from tests.test_vision_protection import obs

    report = observation_json(obs())
    assert report["inventory_free"] is None
    assert report["belt_free"] is None


def test_meter_command_roundtrips_hsv_without_loading_native_adapter(tmp_path, monkeypatch):
    config, cfg = initialize(tmp_path)
    monkeypatch.setitem(sys.modules, "d2rbot.windows", None)
    assert (
        main(
            [
                "--config",
                str(config),
                "meter",
                "health",
                "--rect",
                "302,608,6,105",
                "--fill-min",
                "170,80,25",
                "--fill-max",
                "15,255,255",
                "--empty-min",
                "0,0,0",
                "--empty-max",
                "179,79,255",
                "--color-space",
                "hsv",
            ]
        )
        == 0
    )
    assert load_profile(cfg.paths.profile).meters["health"].color_space == "hsv"
