from dataclasses import replace
from types import SimpleNamespace

import pytest

from d2rbot.config import Casting, Config
from d2rbot.model import Action, Evidence, Unsafe
from d2rbot.windows import WindowsPort
from tests.test_config_state import config_data
from tests.test_control import control


def test_quick_cast_is_explicit_config_not_assumed_from_key_bindings(tmp_path):
    raw = config_data()
    raw["casting"] = {"mode": "quick"}
    assert Config.from_dict(raw, tmp_path).casting.mode == "quick"
    raw["casting"] = {"mode": "unknown"}
    with pytest.raises(ValueError):
        Config.from_dict(raw, tmp_path)


def test_quick_buff_does_not_wait_for_persistent_selected_skill_or_right_click(tmp_path):
    ctl, port, _ = control(tmp_path)
    ctl.cfg = replace(ctl.cfg, casting=Casting("quick"))
    port.frame = replace(
        port.frame, evidence={**port.frame.evidence, "bo_applied": Evidence(1, (10, 10))}
    )
    ctl.cast("battle_orders", "never_selected", "bo_applied", point=(650, 350))
    assert [a.kind for a in port.actions] == ["cast_key"]
    assert port.actions[0].point == (650, 350)
    assert port.actions[0].value == ctl.cfg.keys.battle_orders


def test_quick_cast_refuses_to_cast_with_inventory_open(tmp_path):
    ctl, port, _ = control(tmp_path)
    port.frame = replace(
        port.frame, evidence={**port.frame.evidence, "inventory_open": Evidence(1, (10, 10))}
    )
    with pytest.raises(Unsafe, match="cast_with_panel_open"):
        ctl.cast_at("f2", (640, 360))
    assert not port.actions


def test_quick_cast_rechecks_occlusion_and_targets_before_key(monkeypatch):
    from tests.test_vision_protection import obs

    port = WindowsPort.__new__(WindowsPort)
    port.input_enabled = True
    port.last_window = obs().window
    port.metadata = lambda: port.last_window
    port.held_keys = set()
    port.held_mouse = set()
    events = []
    port.user = SimpleNamespace(
        WindowFromPoint=lambda p: port.last_window.hwnd,
        GetAncestor=lambda h, f: h,
        SetCursorPos=lambda x, y: events.append(("move", x, y)) or True,
    )
    port._key_event = lambda vk, *a, **k: events.append(("key", vk))
    port.release_all = lambda: events.append(("release",))
    monkeypatch.setattr("d2rbot.windows.time.sleep", lambda s: None)
    port.send(Action("cast_key", "f2", (400, 200)))
    assert [e[0] for e in events] == ["move", "key", "release"]
    events.clear()
    port.user.WindowFromPoint = lambda p: 999
    with pytest.raises(Unsafe, match="occluded"):
        port.send(Action("cast_key", "f2", (400, 200)))
    assert events == [("release",)]
