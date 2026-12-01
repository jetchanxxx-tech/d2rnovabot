import ctypes
import os
from dataclasses import replace

import pytest

from d2rbot.model import Action, Unsafe
from d2rbot.windows import INPUT, WindowsPort, verify_snapshot
from tests.test_vision_protection import obs


def test_input_disabled_before_even_touching_win32():
    port = WindowsPort.__new__(WindowsPort)
    port.input_enabled = False
    with pytest.raises(Unsafe, match="not_armed"):
        port.send(Action("key", "f2"))


@pytest.mark.skipif(os.name != "nt", reason="Windows ABI")
def test_sendinput_abi_size():
    assert ctypes.sizeof(INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


@pytest.mark.parametrize(
    "changes",
    [
        {"pid": 999},
        {"hwnd": 888},
        {"foreground": False},
        {"rect": (101, 100, 1280, 720)},
        {"process": "bad.exe"},
    ],
)
def test_immediate_native_precheck_detects_race_after_capture(changes):
    previous = obs().window
    with pytest.raises(Unsafe):
        verify_snapshot(previous, replace(previous, **changes))


def test_overlay_window_prevents_a_mouse_click_even_while_game_is_foreground():
    from types import SimpleNamespace

    port = WindowsPort.__new__(WindowsPort)
    port.input_enabled = True
    port.last_window = obs().window
    port.metadata = lambda: port.last_window
    port.held_keys, port.held_mouse = set(), set()
    moved = []
    port.user = SimpleNamespace(
        WindowFromPoint=lambda point: 99,
        GetAncestor=lambda handle, flag: 99,
        SetCursorPos=lambda x, y: moved.append((x, y)),
    )
    with pytest.raises(Unsafe, match="occluded"):
        port.send(Action("click", "left", (10, 10)))
    assert not moved


@pytest.mark.skipif(os.name != "nt", reason="Windows API binding check only")
def test_native_adapter_constructs_readonly_without_capture_or_input():
    port = WindowsPort(None)
    try:
        assert port.input_enabled is False
        assert port.sct is None and port.last_window is None
        assert not port.held_keys and not port.held_mouse
    finally:
        port.close()


def test_native_move_only_targets_and_checks_window_without_clicking(monkeypatch):
    from types import SimpleNamespace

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
        SetCursorPos=lambda x, y: events.append("move") or True,
    )
    port._mouse_event = lambda *a, **k: events.append("click")
    port.release_all = lambda: events.append("release")
    monkeypatch.setattr("d2rbot.windows.time.sleep", lambda s: None)
    port.send(Action("move", point=(700, 550)))
    assert events == ["move", "release"]
