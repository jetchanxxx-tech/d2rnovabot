# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

ROOT = Path(SPECPATH).parents[1]
CN = ROOT / 'botty-cn'
datas, binaries, hiddenimports = [], [], ['win32timezone', 'main']
for package in ('rapidocr_onnxruntime', 'tesserocr'):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
binaries += collect_dynamic_libs('onnxruntime')
hiddenimports += ['onnxruntime.capi.onnxruntime_pybind11_state', 'onnxruntime.capi._pybind_state']
# The tesserocr wheel uses delvewheel's sibling DLL directory.
libs = Path(sys.prefix) / 'Lib/site-packages/tesserocr.libs'
binaries += [(str(p), 'tesserocr.libs') for p in libs.glob('*.dll')]
a = Analysis(
    [str(CN / 'src/cn_launcher.py')],
    pathex=[str(CN / 'src'), str(ROOT / 'src')],
    binaries=binaries, datas=datas, hiddenimports=hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['pytest', 'matplotlib', 'IPython', 'notebook', 'onnxruntime.quantization', 'onnxruntime.transformers', 'onnxruntime.tools'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='BottyCN',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, contents_directory='_internal')
console_exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='BottyCN-Console',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=True, contents_directory='_internal')
coll = COLLECT(exe, console_exe, a.binaries, a.datas, strip=False, upx=False, name='BottyCN')
