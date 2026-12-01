import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "botty-cn/src"))


@pytest.fixture
def panel(monkeypatch, tmp_path):
    import tkinter as tk
    import cn_gui
    from cn_gui_model import LockSettings
    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(cn_gui, "LockSettings", lambda: LockSettings(tmp_path / "profiles/locks.json"))
    monkeypatch.setattr(cn_gui.subprocess, "Popen", Mock(side_effect=AssertionError("live worker forbidden")))
    root = tk.Tk()
    root.withdraw()
    p = cn_gui.Panel(root)
    yield p
    if not p.destroyed:
        root.destroy()


def test_default_and_three_combinations(panel):
    assert panel.selected_routes() == ("run_pindle",)
    panel.route_vars["run_trav"].set(True)
    assert panel.selected_routes() == ("run_trav", "run_pindle")
    panel.route_vars["run_pindle"].set(False)
    assert panel.selected_routes() == ("run_trav",)
    assert panel.save_runs()
    assert panel.run_settings.load() == ("run_trav",)


def test_no_selection_blocks_start_without_worker(panel, monkeypatch):
    import cn_gui
    errors = Mock()
    monkeypatch.setattr(cn_gui.messagebox, "showerror", errors)
    popen = Mock()
    monkeypatch.setattr(cn_gui.subprocess, "Popen", popen)
    panel.route_vars["run_pindle"].set(False)
    panel.start()
    errors.assert_called_once()
    popen.assert_not_called()


def test_running_disables_routes_and_save(panel):
    panel.process = SimpleNamespace(poll=lambda: None)
    panel.state = "running"
    panel._refresh_buttons()
    assert all(str(w["state"]) == "disabled" for w in panel.route_widgets)
    assert str(panel.route_save_button["state"]) == "disabled"


def test_corrupt_settings_block_start(panel, monkeypatch):
    import cn_gui
    panel.run_error = "corrupt settings"
    error = Mock()
    monkeypatch.setattr(cn_gui.messagebox, "showerror", error)
    panel.start()
    error.assert_called_once()
    assert panel.process is None


def test_missing_trav_calibration_blocks_start_without_saving(panel, monkeypatch):
    import cn_gui
    from cn_trav import WaypointCalibration
    panel.route_vars["run_pindle"].set(False)
    panel.route_vars["run_trav"].set(True)
    error = Mock()
    monkeypatch.setattr(cn_gui.messagebox, "showerror", error)
    monkeypatch.setattr(WaypointCalibration, "load", Mock(side_effect=ValueError("missing calibration")))
    panel.start()
    error.assert_called_once()
    cn_gui.subprocess.Popen.assert_not_called()
    assert not panel.run_settings.path.exists()
