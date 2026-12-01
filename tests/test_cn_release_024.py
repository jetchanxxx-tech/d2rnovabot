"""Release metadata and portable defaults; no game input."""
import ast
import configparser
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.2.4-cn.20261202.1'


def test_installer_and_launcher_have_the_same_release_version():
    for relative in (
        'botty-cn/src/cn_launcher.py', 'packaging/windows/build_release.py',
        'packaging/windows/build.ps1', 'packaging/windows/BottyCN.iss',
        'packaging/windows/安装前须知.txt', 'docs/安装版使用说明.md',
        'docs/安装版使用说明.html',
    ):
        assert VERSION in (ROOT / relative).read_text('utf-8-sig'), relative
    tree = ast.parse((ROOT / 'botty-cn/src/version.py').read_text('utf-8'))
    assert ast.literal_eval(tree.body[0].value) == '0.2.4'


def test_portable_config_uses_generic_paths_and_current_combat_defaults():
    path = ROOT / 'packaging/windows/release_files.py'
    spec = importlib.util.spec_from_file_location('release_024', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    config_path = ROOT / 'botty-cn/config/custom.ini'
    if not config_path.is_file():
        config_path = config_path.with_name('custom.example.ini')
    result = mod.portable_custom(config_path.read_text('utf-8-sig'))
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(result)
    assert 'C:\\Users\\' not in result and 'D:\\blizzard' not in result
    assert config['general']['d2r_path'] == r'C:\Program Files (x86)\Diablo II Resurrected'
    assert config.getfloat('cn', 'council_first_cast_s') == 5
    assert config.getfloat('cn', 'council_second_cast_max_s') == 5
    assert config.getint('general', 'max_consecutive_fails') == 3
