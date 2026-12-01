"""Resource locations for the existing source runner and per-user frozen install."""
import os
import sys
from pathlib import Path


def application_root():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def profile_root():
    root = application_root() if getattr(sys, 'frozen', False) else application_root().parent
    return root / 'profiles/local'


def ocr_root():
    if getattr(sys, 'frozen', False):
        return application_root() / 'ocr'
    return application_root().parent / 'runtime/ocr'


def tesseract_executable():
    if getattr(sys, 'frozen', False):
        return ocr_root() / 'tesseract/tesseract.exe'
    return None


def expand_path(value):
    return os.path.expandvars(os.path.expanduser(value))
