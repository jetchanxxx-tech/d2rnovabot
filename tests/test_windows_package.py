import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / 'botty-cn' / 'src'
sys.path.insert(0, str(SRC))


def test_source_paths_keep_current_profile():
    import cn_runtime
    assert cn_runtime.application_root() == SRC.parent
    assert cn_runtime.profile_root() == SRC.parents[1] / 'profiles/local'
    assert cn_runtime.ocr_root() == SRC.parents[1] / 'runtime/ocr'
    assert cn_runtime.tesseract_executable() is None


def test_frozen_paths_never_point_at_source(monkeypatch, tmp_path):
    import cn_runtime
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'BottyCN.exe'))
    assert cn_runtime.application_root() == tmp_path
    assert cn_runtime.profile_root() == tmp_path / 'profiles/local'
    assert cn_runtime.ocr_root() == tmp_path / 'ocr'
    assert cn_runtime.tesseract_executable() == tmp_path / 'ocr/tesseract/tesseract.exe'


def test_path_expansion(monkeypatch):
    import cn_runtime
    monkeypatch.setenv('USERPROFILE', 'C:\\Users\\Example')
    assert cn_runtime.expand_path('%USERPROFILE%/Saved Games') == 'C:\\Users\\Example/Saved Games'


def test_default_launcher_does_not_start():
    from cn_launcher import parse_args
    args = parse_args([])
    assert args.start is False
    assert args.diagnose is False
    assert args.max_routes is None


def test_diagnostic_and_start_cannot_mix():
    from cn_launcher import parse_args
    with pytest.raises(SystemExit):
        parse_args(['--diagnose', '--start'])


@pytest.mark.parametrize('value', ['0', '-1'])
def test_launcher_rejects_invalid_limit(value):
    from cn_launcher import parse_args
    with pytest.raises(SystemExit):
        parse_args(['--max-routes', value])


def test_release_config_strips_personal_paths_and_hooks():
    spec = importlib.util.spec_from_file_location('release_files', SRC.parents[1] / 'packaging/windows/release_files.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text = module.portable_custom('[general]\nname=personal\nsaved_games_folder=C:\\Users\\Secret\\Saved Games\nd2r_path=D:\\blizzard\\Diablo II Resurrected\ncustom_message_hook=https://secret\ncustom_loot_message_hook=token\n[cn]\nenabled=1\n')
    assert 'Secret' not in text and 'https://secret' not in text and 'token' not in text
    assert '%USERPROFILE%' in text
    assert 'enabled = 1' in text


def test_patch_release_version_and_delivery_files_are_consistent():
    from cn_launcher import VERSION

    assert VERSION == "0.2.3-cn.20261127"
    root = SRC.parents[1]
    for relative in (
        "packaging/windows/build_release.py", "packaging/windows/build.ps1",
        "packaging/windows/BottyCN.iss", "packaging/windows/安装前须知.txt",
        "docs/安装版使用说明.md", "docs/安装版使用说明.html",
    ):
        assert VERSION in (root / relative).read_text(encoding="utf-8-sig"), relative
