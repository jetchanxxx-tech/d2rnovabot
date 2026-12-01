import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "botty-cn/src"))

from d2rbot.inventory import Footprint, InventoryPolicy
from d2rbot.model import Unsafe


def test_extra_locks_block_footprints_and_find_space():
    p = InventoryPolicy(extra_locked_cells=((0, 0), (1, 1)))
    assert not p.may_transfer(Footprint(0, 0))
    assert not p.may_transfer(Footprint(0, 1, 2, 2))
    assert p.may_transfer(Footprint(2, 0, 2, 3))
    assert p.capacity == 30
    assert p.protected_point((850, 375))
    assert p.find_space(((1, 0), (2, 0)), 2, 1) == Footprint(1, 0, 2, 1)
    assert p.find_space(((0, 0),), 1, 1) is None


def test_extra_lock_pixel_changes_are_verified():
    p = InventoryPolicy(extra_locked_cells=((0, 0),))
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    b = a.copy()
    b[373:392, 850:870] = 255
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        p.verify_locked(a, b)


@pytest.mark.parametrize(
    "cells", [((8, 0),), ((-1, 0),), ((True, 0),), ((1, 4),), ((1, 0), (1, 0))]
)
def test_invalid_extra_locks_rejected(cells):
    with pytest.raises(ValueError):
        InventoryPolicy(extra_locked_cells=cells)


def test_lock_settings_default_roundtrip_and_validation(tmp_path):
    from cn_gui_model import LockSettings

    s = LockSettings(tmp_path / "locks.json")
    assert s.load() == ()
    s.save(((2, 1), (0, 0)), log_dir=tmp_path / "log")
    assert s.load() == ((0, 0), (2, 1))
    assert (tmp_path / "locks.json").exists()
    s.path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        s.load()


@pytest.mark.parametrize(
    "name,data",
    [
        ("cn-corpse.json", {"pending": True}),
        (
            "cn-equipment.json",
            {"version": 1, "items": [{"key": "ci3", "column": 0, "row": 0}], "intent": None},
        ),
        ("cn-equipment.json", {"version": 1, "items": [], "intent": {"key": "ci3"}}),
        ("cn-corpse.json", {"unknown": False}),
    ],
)
def test_lock_change_rejected_with_pending_journal(tmp_path, name, data):
    from cn_gui_model import LockSettings

    log = tmp_path / "log"
    log.mkdir()
    (log / name).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        LockSettings(tmp_path / "locks.json").save(((0, 0),), log_dir=log)
    assert not (tmp_path / "locks.json").exists()


def test_lock_settings_reject_running_or_all_locked(tmp_path):
    from cn_gui_model import LockSettings

    s = LockSettings(tmp_path / "locks.json")
    with pytest.raises(ValueError):
        s.save(((0, 0),), log_dir=tmp_path, running=True)
    with pytest.raises(ValueError):
        s.save(tuple((c, r) for c in range(8) for r in range(4)), log_dir=tmp_path)


def test_tail_missing_partial_utf8_truncation_and_rotation(tmp_path):
    from cn_gui_model import LineTail

    p = tmp_path / "log.txt"
    t = LineTail(p)
    assert t.read() == []
    b = "符文\n".encode()
    p.write_bytes(b[:2])
    assert t.read() == []
    with p.open("ab") as f:
        f.write(b[2:])
    assert t.read() == ["符文"]
    p.write_text("新\n", encoding="utf-8")
    assert t.read() == ["新"]
    q = tmp_path / "old"
    p.rename(q)
    p.write_text("轮转\n", encoding="utf-8")
    assert t.read() == ["轮转"]


def test_tail_bounded_initial_history_and_long_line(tmp_path):
    from cn_gui_model import LineTail

    p = tmp_path / "log"
    p.write_bytes(b"old\n" + b"x" * 5000 + b"\nlast\n")
    t = LineTail(p, limit=128)
    assert t.read() == ["last"]
    assert len(t.pending) <= 128


def test_events_never_count_attempt_as_collected():
    from cn_gui_model import pickup_row

    assert pickup_row({"event": "other"}) is None
    for status in ("verified", "unverified_stopping", "skipped_capacity_unknown_or_full"):
        row = pickup_row(
            {"event": "cn_pickup", "time": 0, "name": "拉尔符文", "key": "r08", "result": status}
        )
        assert row["collected"] == (status == "verified")
        assert row["name"] == "拉尔符文"
    assert pickup_row({"event": "cn_equipment_stash", "result": "verified"})["collected"] is False


def test_worker_args_are_explicit_and_no_start_by_default():
    from cn_launcher import parse_args

    args = parse_args(["--worker", "--status", "x.json"])
    assert args.worker and not args.start
    assert parse_args([]).console is False
    with pytest.raises(SystemExit):
        parse_args(["--worker"])
    with pytest.raises(SystemExit):
        parse_args(["--worker", "--diagnose", "--status", "x"])


def test_managed_commands_idempotent_and_cleanup(tmp_path):
    from cn_gui_control import ManagedControl

    class Runtime:
        def __init__(self):
            self.calls = []

        def start(self):
            self.calls.append("start")

        def pause(self):
            self.calls.append("pause")

        def resume(self):
            self.calls.append("resume")

        def stop(self):
            self.calls.append("stop")

    r = Runtime()
    c = ManagedControl(r, tmp_path / "status")
    for cmd in ("start", "start", "pause", "pause", "resume", "resume", "stop"):
        c.command(cmd)
    assert r.calls == ["start", "pause", "resume", "stop"]
    assert c.state == "stopped"
    assert json.loads((tmp_path / "status").read_text())["state"] == "stopped"
    c.command("start")
    assert r.calls[-1] == "stop"


def test_worker_failure_is_reported_and_stopped(tmp_path):
    from cn_gui_control import ManagedControl

    class Runtime:
        def start(self):
            raise RuntimeError("window_not_ready")

        def stop(self):
            self.stopped = True

    r = Runtime()
    c = ManagedControl(r, tmp_path / "s")
    c.command("start")
    assert c.state == "error" and r.stopped
    assert "window_not_ready" in json.loads((tmp_path / "s").read_text())["error"]


def test_single_instance_releases_on_close(tmp_path):
    from cn_gui_model import InstanceLock

    a = InstanceLock(tmp_path / "l")
    a.acquire()
    b = InstanceLock(tmp_path / "l")
    with pytest.raises(RuntimeError):
        b.acquire()
    a.close()
    b.acquire()
    b.close()


def test_profile_refuses_empty_new_lock_and_keeps_capacity():
    from cn_support import CNProfile
    from d2rbot.sensors import GridReading
    from types import SimpleNamespace

    p = CNProfile.__new__(CNProfile)
    p.policy = InventoryPolicy(extra_locked_cells=((0, 0),))
    p.visible = lambda *args: True
    p.sensors = {"inventory": SimpleNamespace(read=lambda *args: GridReading(((0, 0), (1, 0))))}
    assert p.inventory(None) is None
    p.sensors = {"inventory": SimpleNamespace(read=lambda *args: GridReading(((1, 0),)))}
    assert p.inventory(None).empty_cells == ((1, 0),)


def test_journal_respects_current_policy(tmp_path):
    from cn_equipment import EquipmentJournal

    path = tmp_path / "journal"
    path.write_text(
        json.dumps({"version": 1, "items": [{"key": "ci3", "column": 0, "row": 0}], "intent": None})
    )
    with pytest.raises(Unsafe):
        EquipmentJournal(path, policy=InventoryPolicy(extra_locked_cells=((0, 0),)))
    assert json.loads(path.read_text())["items"]


def test_gui_default_idle_grid_edit_and_real_log_tail(monkeypatch, tmp_path):
    import tkinter as tk
    import cn_gui

    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(
        cn_gui,
        "LockSettings",
        lambda: __import__("cn_gui_model").LockSettings(tmp_path / "profiles/locks.json"),
    )
    root = tk.Tk()
    root.withdraw()
    try:
        panel = cn_gui.Panel(root, max_routes=1)
        assert panel.process is None and panel.state == "idle"
        panel.toggle_cell(0, 0)
        assert panel.locks == {(0, 0)}
        assert panel.save_locks()
        assert panel.lock_settings.load() == ((0, 0),)
        assert panel.cell_buttons[8, 0]["state"] == "disabled"
        (tmp_path / "log/cn-events.jsonl").write_text(
            json.dumps(
                {
                    "event": "cn_pickup",
                    "name": "艾尔符文",
                    "key": "r01",
                    "result": "verified",
                    "time": 1,
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        panel._tick()
        assert len(panel.tree.get_children()) == 1
        assert panel.visible_rows()[0]["collected"]
        panel.filter_var.set("missing")
        panel.logs.append("normal")
        panel.render_logs()
        assert panel.log_text.get("1.0", "end").strip() == ""
        panel.reset_locks()
        assert panel.locks == set()
        panel.destroyed = True
    finally:
        root.destroy()


def test_external_worker_blocks_config_save(tmp_path):
    from cn_gui_model import InstanceLock, LockSettings

    lock = InstanceLock(tmp_path / "worker.lock")
    lock.acquire()
    try:
        with pytest.raises((ValueError, RuntimeError)):
            LockSettings(tmp_path / "settings").save(((1, 1),), log_dir=tmp_path)
    finally:
        lock.close()


def test_worker_command_in_frozen_uses_hidden_console_companion(monkeypatch, tmp_path):
    import cn_gui

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    command = cn_gui.worker_command(tmp_path / "status", 1)
    assert command[0] == str(tmp_path / "BottyCN-Console.exe")
    assert "--worker" in command and "--start" not in command


def test_pythonw_gui_worker_uses_python_with_pipe_streams(monkeypatch):
    import cn_gui

    monkeypatch.setattr(sys, "executable", r"C:\app\pythonw.exe")
    assert cn_gui.worker_command(Path("s"))[0] == r"C:\app\python.exe"


def test_gui_layout_fits_minimum_window(monkeypatch, tmp_path):
    import tkinter as tk
    import cn_gui

    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(
        cn_gui, "LockSettings", lambda: __import__("cn_gui_model").LockSettings(tmp_path / "locks")
    )
    root = tk.Tk()
    try:
        panel = cn_gui.Panel(root)
        root.geometry("960x700")
        root.update()
        lock_page = panel.book.nametowidget(panel.book.tabs()[0])
        assert lock_page.winfo_reqheight() <= lock_page.winfo_height()
        panel.destroyed = True
    finally:
        root.destroy()


def test_gui_owns_subprocess_start_pause_resume_stop_without_game(monkeypatch, tmp_path):
    import tkinter as tk
    import time
    import cn_gui

    script = tmp_path / "fake_worker.py"
    script.write_text(
        """import sys,json,os
from pathlib import Path
p=Path(sys.argv[1])
for line in sys.stdin:
 c=json.loads(line)['command']
 state={'start':'running','pause':'pause_requested','resume':'running','stop':'stopped'}[c]
 p.write_text(json.dumps({'pid':os.getpid(),'state':state,'error':''}))
 if c=='stop':break
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(
        cn_gui, "LockSettings", lambda: __import__("cn_gui_model").LockSettings(tmp_path / "locks")
    )
    monkeypatch.setattr(
        cn_gui, "worker_command", lambda status, limit: [sys.executable, str(script), str(status)]
    )
    root = tk.Tk()
    root.withdraw()
    panel = cn_gui.Panel(root)

    def until(predicate):
        deadline = time.monotonic() + 6
        while not predicate() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.03)
        assert predicate()

    try:
        panel.start_button.invoke()
        until(lambda: panel.state == "running")
        assert panel.alive and str(panel.save_button["state"]) == "disabled"
        panel.pause_button.invoke()
        until(lambda: panel.state == "pause_requested")
        panel.start_button.invoke()
        until(lambda: panel.state == "running")
        panel.stop_button.invoke()
        until(lambda: panel.process is None)
        assert panel.state == "stopped"
        panel.close()
        assert panel.destroyed
    finally:
        if panel.alive:
            panel.process.kill()
            panel.process.wait()
        if not panel.destroyed:
            panel.destroyed = True
            root.destroy()


def test_tail_reads_legacy_gbk_log_lines(tmp_path):
    from cn_gui_model import LineTail

    p = tmp_path / "log"
    p.write_bytes("旧版中文日志\n".encode("gbk"))
    assert LineTail(p).read() == ["旧版中文日志"]


def test_managed_pipe_eof_cancels_queued_start_and_releases(monkeypatch, tmp_path):
    import io
    import types
    import cn_gui_control as control

    calls = []
    runtime = types.SimpleNamespace(
        start=lambda: calls.append("start"), stop=lambda: calls.append("stop")
    )
    monkeypatch.setattr(control, "LiveRuntime", lambda controllers: runtime)
    monkeypatch.setitem(
        sys.modules, "keyboard", types.SimpleNamespace(add_hotkey=lambda *args: None)
    )
    monkeypatch.setitem(
        sys.modules,
        "config",
        types.SimpleNamespace(
            Config=lambda: types.SimpleNamespace(
                advanced_options={"resume_key": "f11", "exit_key": "f12"}
            )
        ),
    )
    monkeypatch.setitem(
        sys.modules, "utils", types.SimpleNamespace(restart=types.SimpleNamespace())
    )
    monkeypatch.setattr(
        sys, "stdin", io.StringIO("{bad\n" + json.dumps({"command": "start"}) + "\n")
    )
    assert control.run_managed(None, tmp_path / "status") == 0
    assert calls == ["stop"]


def test_gui_stays_open_for_corrupt_counter_file(monkeypatch, tmp_path):
    import tkinter as tk
    import cn_gui

    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(
        cn_gui, "LockSettings", lambda: __import__("cn_gui_model").LockSettings(tmp_path / "locks")
    )
    (tmp_path / "log").mkdir()
    (tmp_path / "log/cn-state.json").write_text("[]")
    root = tk.Tk()
    root.withdraw()
    try:
        panel = cn_gui.Panel(root)
        assert "不可读" in panel.summary.get()
        assert (tmp_path / "log/cn-state.json").read_text() == "[]"
        panel.destroyed = True
    finally:
        root.destroy()


def test_gui_export_uses_display_filter_and_preserves_log(monkeypatch, tmp_path):
    import csv
    import tkinter as tk
    import cn_gui

    monkeypatch.setattr(cn_gui, "application_root", lambda: tmp_path)
    monkeypatch.setattr(
        cn_gui, "LockSettings", lambda: __import__("cn_gui_model").LockSettings(tmp_path / "locks")
    )
    target = tmp_path / "export.csv"
    monkeypatch.setattr(cn_gui.filedialog, "asksaveasfilename", lambda **kwargs: str(target))
    root = tk.Tk()
    root.withdraw()
    try:
        panel = cn_gui.Panel(root)
        for result in ("verified", "unverified_stopping"):
            panel.rows.append(
                cn_gui.pickup_row(
                    {"event": "cn_pickup", "result": result, "name": "=danger", "key": "r01"}
                )
            )
        panel.verified_only.set(True)
        panel.export()
        rows = list(csv.reader(target.open(encoding="utf-8-sig")))
        assert len(rows) == 2 and rows[1][1] == "'=danger"
        assert not (tmp_path / "log/cn-events.jsonl").exists()
        panel.destroyed = True
    finally:
        root.destroy()
