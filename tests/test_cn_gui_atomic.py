"""Real filesystem regression checks; no game input or GUI is started."""
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "botty-cn/src"))

from cn_gui_model import atomic_json


@pytest.mark.skipif(os.name != "nt", reason="Windows denies replacing an open reader")
def test_atomic_json_waits_for_transient_gui_reader(tmp_path):
    path = tmp_path / "status.json"
    atomic_json(path, {"state": "starting"})
    reader = path.open("rb")
    release = threading.Timer(0.06, reader.close)
    release.start()
    try:
        atomic_json(path, {"state": "running"})
    finally:
        release.join()
        reader.close()
    assert json.loads(path.read_text()) == {"state": "running"}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows open-reader sharing violation")
def test_atomic_json_persistent_lock_fails_closed_and_cleans_temp(tmp_path):
    path = tmp_path / "status.json"
    atomic_json(path, {"state": "starting"})
    started = time.monotonic()
    with path.open("rb"):
        with pytest.raises(PermissionError):
            atomic_json(path, {"state": "running"})
    assert time.monotonic() - started < 3
    assert json.loads(path.read_text()) == {"state": "starting"}
    assert not list(tmp_path.glob("*.tmp"))


def test_atomic_json_serialization_error_preserves_previous_value(tmp_path):
    path = tmp_path / "status.json"
    atomic_json(path, {"state": "starting"})
    with pytest.raises(TypeError):
        atomic_json(path, {"not_serializable": object()})
    assert json.loads(path.read_text()) == {"state": "starting"}
    assert not list(tmp_path.glob("*.tmp"))


def test_atomic_json_writers_do_not_share_temporary_files(tmp_path):
    path = tmp_path / "status.json"
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda number: atomic_json(path, {"value": number}), range(16)))
    assert json.loads(path.read_text())["value"] in range(16)
    assert not list(tmp_path.glob("*.tmp"))
