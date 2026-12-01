"""Reproducible CN release staging. Run with botty-cn's Python 3.10.

No removal, no game input, and no writes to production config/log/profile.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from importlib import metadata
from pathlib import Path

from release_files import portable_custom, write_default_run_settings

ROOT = Path(__file__).resolve().parents[2]
CN = ROOT / 'botty-cn'
VERSION = '0.2.4-cn.20261202.1'


def copy_tree(source, target):
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store', '*.bak'))


def copy_licenses(target):
    output = target / 'licenses'
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
        name = dist.metadata['Name']
        rows.append({'name': name, 'version': dist.version,
                     'license': dist.metadata.get('License-Expression') or dist.metadata.get('License', ''),
                     'home_page': dist.metadata.get('Home-page', ''),
                     'project_urls': dist.metadata.get_all('Project-URL') or []})
        for file in dist.files or []:
            if any(word in str(file).lower() for word in ('license', 'copying', 'notice')):
                path = Path(dist.locate_file(file))
                if path.is_file():
                    relative = Path(str(file))
                    # Never let metadata paths escape the license destination.
                    safe = Path(*[part for part in relative.parts if part not in ('..', '.', '/')])
                    dest = output / name / safe
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
    (output / 'python-packages.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    base_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if base_license.is_file():
        shutil.copy2(base_license, output / 'Python-LICENSE.txt')
    shutil.copy2(CN / 'LICENSE.txt', output / 'Botty-LICENSE.txt')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--skip-freeze', action='store_true')
    parser.add_argument('--tesseract-dir', type=Path, default=Path(r'C:\Program Files\Tesseract-OCR'))
    args = parser.parse_args()
    release = args.release_dir.resolve()
    release.mkdir(parents=True, exist_ok=True)
    if not args.skip_freeze:
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm',
                        '--distpath', str(release / 'app'),
                        '--workpath', str(release / 'pyinstaller-work'),
                        str(ROOT / 'packaging/windows/BottyCN.spec')], cwd=CN, check=True)
    app = release / 'app/BottyCN'
    if not (app / 'BottyCN.exe').is_file():
        raise RuntimeError('frozen executable missing')
    copy_tree(CN / 'assets', app / 'assets')
    copy_tree(CN / 'config', app / 'config')
    (app / 'config/custom.ini').write_text(portable_custom((CN / 'config/custom.ini').read_text(encoding='utf-8-sig')), encoding='utf-8')
    copy_tree(ROOT / 'profiles/local', app / 'profiles/local')
    write_default_run_settings(app / 'profiles/local')
    (app / 'profiles/local/inventory-lock.json').write_text(json.dumps({'version': 1, 'extra_locked_cells': []}), encoding='utf-8')
    # Never ship the user's previous GUI setting backup.
    backup = app / 'profiles/local/inventory-lock.json.bak'
    if backup.is_file():
        backup.unlink()
    copy_tree(ROOT / 'runtime/ocr/tessdata', app / 'ocr/tessdata')
    engine = app / 'ocr/tesseract'
    engine.mkdir(parents=True, exist_ok=True)
    for path in [args.tesseract_dir / 'tesseract.exe', *args.tesseract_dir.glob('*.dll')]:
        if not path.is_file():
            raise RuntimeError('Tesseract CLI not found: ' + str(path))
        shutil.copy2(path, engine / path.name)
    if (args.tesseract_dir / 'doc').is_dir():
        copy_tree(args.tesseract_dir / 'doc', app / 'licenses/tesseract-distribution')
    # No personal log/state/corpse/equipment journal or captures are released.
    shutil.copy2(ROOT / 'docs/安装版使用说明.md', app / '使用说明.md')
    shutil.copy2(ROOT / 'docs/安装版使用说明.html', app / '使用说明.html')
    shutil.copy2(CN / 'LICENSE.txt', app / 'LICENSE.txt')
    copy_licenses(app)
    (app / '离线自检.cmd').write_text('@echo off\nchcp 65001 >nul\ncd /d "%~dp0"\nBottyCN-Console.exe --diagnose --report log\\installation-check.json\nset RESULT=%ERRORLEVEL%\necho Diagnostic exit code: %RESULT%\npause\nexit /b %RESULT%\n', encoding='utf-8')
    # Retain editable project sources without virtualenvs, secrets or runtime history.
    with zipfile.ZipFile(app / '源码与构建脚本.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for base in (CN / 'src', ROOT / 'src/d2rbot', ROOT / 'packaging/windows'):
            for path in base.rglob('*'):
                if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                    archive.write(path, path.relative_to(ROOT))
        for path in (CN / 'requirements-cn.lock.txt', CN / 'LICENSE.txt', CN / 'start-gui.ps1', ROOT / 'docs/安装版使用说明.md'):
            archive.write(path, path.relative_to(ROOT))
    files = {str(p.relative_to(app)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(app.rglob('*')) if p.is_file() and p.name != 'release-manifest.json'}
    manifest = {'version': VERSION, 'created': datetime.now().astimezone().isoformat(),
                'python': sys.version, 'scope': 'experimental CN Nova KP/K3C; 5s first landing and <=5s adaptive second landing with local hover perception; existing two-point loot and A5 return; local perception can miss hidden targets; no latest live-game/long-run/cross-machine acceptance',
                'personal_state_included': False, 'sha256': files}
    (app / 'release-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print('STAGED=' + str(app))


if __name__ == '__main__':
    main()
