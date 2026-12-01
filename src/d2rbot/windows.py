"""Windows desktop adapter. Importing this module does not capture or send input."""

from __future__ import annotations

import ctypes as ct
import os
import time
from ctypes import wintypes as wt
from pathlib import Path

import numpy as np

from .model import Action, Unsafe, WindowInfo

ULONG_PTR = ct.c_size_t


class MOUSEINPUT(ct.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ct.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ct.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class INPUTUNION(ct.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ct.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wt.DWORD), ("data", INPUTUNION)]


def verify_snapshot(previous: WindowInfo, current: WindowInfo):
    if (
        previous.hwnd != current.hwnd
        or previous.pid != current.pid
        or previous.rect != current.rect
        or not current.foreground
        or current.minimized
        or current.process.lower() != "d2r.exe"
    ):
        raise Unsafe("desktop_changed_since_capture")


def virtual_key(name):
    fixed = {
        "esc": 0x1B,
        "enter": 0x0D,
        "tab": 9,
        "space": 32,
        "shift": 0x10,
        "ctrl": 0x11,
        "alt": 0x12,
        "backspace": 8,
        "grave": 0xC0,
        "home": 0x24,
        "end": 0x23,
    }
    if name in fixed:
        return fixed[name]
    if len(name) == 1 and name.isascii() and name.isalnum():
        return ord(name.upper())
    if name.startswith("f") and name[1:].isdigit() and 1 <= int(name[1:]) <= 12:
        return 0x70 + int(name[1:]) - 1
    raise Unsafe("unsupported_input_key")


class WindowsPort:
    replay = False

    def __init__(self, vision, process_name="D2R.exe"):
        if os.name != "nt":
            raise Unsafe("Windows is required for desktop capture/input")
        self.vision, self.process_name = vision, process_name
        self.input_enabled = False
        self.hwnd = None
        self.last_window = None
        self.sct = None
        self.held_keys = set()
        self.held_mouse = set()
        self.edges = {}
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        signatures = [
            (self.user.GetForegroundWindow, [], wt.HWND),
            (self.user.GetWindowThreadProcessId, [wt.HWND, ct.POINTER(wt.DWORD)], wt.DWORD),
            (self.user.IsWindowVisible, [wt.HWND], wt.BOOL),
            (self.user.IsIconic, [wt.HWND], wt.BOOL),
            (self.user.GetClientRect, [wt.HWND, ct.POINTER(wt.RECT)], wt.BOOL),
            (self.user.ClientToScreen, [wt.HWND, ct.POINTER(wt.POINT)], wt.BOOL),
            (self.user.GetAsyncKeyState, [ct.c_int], ct.c_short),
            (self.user.SendInput, [wt.UINT, ct.POINTER(INPUT), ct.c_int], wt.UINT),
            (self.user.SetCursorPos, [ct.c_int, ct.c_int], wt.BOOL),
            (self.user.WindowFromPoint, [wt.POINT], wt.HWND),
            (self.user.GetAncestor, [wt.HWND, wt.UINT], wt.HWND),
            (self.kernel.OpenProcess, [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE),
            (
                self.kernel.QueryFullProcessImageNameW,
                [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)],
                wt.BOOL,
            ),
            (self.kernel.CloseHandle, [wt.HANDLE], wt.BOOL),
        ]
        for fn, args, result in signatures:
            fn.argtypes, fn.restype = args, result
        # Must precede mss construction and client coordinate reads. If awareness was already
        # set by the host, Windows keeps that setting; size checks remain mandatory.
        try:
            self.user.SetProcessDpiAwarenessContext.argtypes = [ct.c_void_p]
            self.user.SetProcessDpiAwarenessContext.restype = wt.BOOL
            self.user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
        except AttributeError:
            raise Unsafe("per-monitor DPI support is required") from None

    def _process(self, hwnd):
        pid = wt.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return pid.value, ""
        try:
            text = ct.create_unicode_buffer(32768)
            size = wt.DWORD(len(text))
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, text, ct.byref(size)):
                return pid.value, ""
            return pid.value, Path(text.value).name
        finally:
            self.kernel.CloseHandle(handle)

    def find_window(self):
        callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        found = []

        def visit(hwnd, _):
            if (
                self.user.IsWindowVisible(hwnd)
                and self._process(hwnd)[1].lower() == self.process_name.lower()
            ):
                found.append(hwnd)
            return True

        self.user.EnumWindows.argtypes = [callback_type, wt.LPARAM]
        self.user.EnumWindows.restype = wt.BOOL
        if not self.user.EnumWindows(callback_type(visit), 0):
            raise Unsafe("cannot_enumerate_windows")
        if len(found) != 1:
            raise Unsafe("expected_exactly_one_visible_D2R_window")
        self.hwnd = found[0]
        return self.hwnd

    def metadata(self):
        hwnd = self.hwnd or self.find_window()
        rect, point = wt.RECT(), wt.POINT(0, 0)
        if not self.user.GetClientRect(hwnd, ct.byref(rect)) or not self.user.ClientToScreen(
            hwnd, ct.byref(point)
        ):
            raise Unsafe("cannot_read_game_client_rect")
        pid, process = self._process(hwnd)
        return WindowInfo(
            hwnd,
            pid,
            process,
            self.user.GetForegroundWindow() == hwnd,
            bool(self.user.IsIconic(hwnd)),
            (point.x, point.y, rect.right - rect.left, rect.bottom - rect.top),
        )

    def raw_capture(self):
        before = self.metadata()
        verify_snapshot(before, before)
        if before.rect[2:] != (1280, 720):
            raise Unsafe("game_client_must_be_1280x720")
        if self.sct is None:
            import mss

            self.sct = mss.mss()
        x, y, w, h = before.rect
        stamp = time.monotonic()
        image = np.array(self.sct.grab({"left": x, "top": y, "width": w, "height": h}))[
            :, :, :3
        ].copy()
        verify_snapshot(before, self.metadata())
        self.last_window = before
        return image, stamp, before

    def capture(self):
        if self.vision is None:
            raise Unsafe("vision_not_configured")
        return self.vision.inspect(*self.raw_capture())

    def _edge(self, vk):
        down = bool(self.user.GetAsyncKeyState(vk) & 0x8000)
        edge = down and not self.edges.get(vk, False)
        self.edges[vk] = down
        return edge

    def poll_signal(self):
        f12, f11 = self._edge(0x7B), self._edge(0x7A)
        return "stop" if f12 or f11 else None

    def wait_for_arm(self):
        self.metadata()  # Locate only; user can focus the game before pressing F11.
        self._edge(0x7A)
        while True:
            if self._edge(0x7B):
                raise Unsafe("arming_cancelled")
            if self._edge(0x7A):
                meta = self.metadata()
                verify_snapshot(meta, meta)
                if meta.rect[2:] != (1280, 720):
                    raise Unsafe("game_client_must_be_1280x720")
                self.input_enabled = True
                return
            time.sleep(0.05)

    def _emit(self, event):
        if self.user.SendInput(1, ct.byref(event), ct.sizeof(INPUT)) != 1:
            raise Unsafe("SendInput_failed_check_integrity_level")

    def _key_event(self, vk, scan=0, flags=0, up=False):
        event = INPUT(type=1)
        event.ki = KEYBDINPUT(vk, scan, flags | (2 if up else 0), 0, 0)
        self._emit(event)
        key = (vk, scan, flags)
        if up:
            self.held_keys.discard(key)
        else:
            self.held_keys.add(key)

    def _mouse_event(self, button, up=False):
        flags = {("left", False): 2, ("left", True): 4, ("right", False): 8, ("right", True): 16}
        if (button, up) not in flags:
            raise Unsafe("unsupported_mouse_button")
        event = INPUT(type=0)
        event.mi = MOUSEINPUT(0, 0, 0, flags[(button, up)], 0, 0)
        self._emit(event)
        if up:
            self.held_mouse.discard(button)
        else:
            self.held_mouse.add(button)

    def send(self, action: Action):
        if not self.input_enabled:
            raise Unsafe("native_input_not_armed")
        if self.last_window is None:
            raise Unsafe("capture_required_before_input")
        verify_snapshot(self.last_window, self.metadata())
        try:
            for modifier in action.modifiers:
                if modifier not in {"shift", "ctrl", "alt"}:
                    raise Unsafe("unsupported_modifier")
                self._key_event(virtual_key(modifier))
            if action.kind == "key":
                self._key_event(virtual_key(action.value))
                time.sleep(0.02)
            elif action.kind == "text":
                if (
                    len(action.value) != 1
                    or not action.value.isascii()
                    or not action.value.isalnum()
                ):
                    raise Unsafe("only_one_ASCII_alphanumeric_per_text_action")
                self._key_event(0, ord(action.value), 4)
                time.sleep(0.02)
            elif action.kind in {"click", "cast_key", "move"}:
                if action.point is None or not (
                    0 <= action.point[0] < 1280 and 0 <= action.point[1] < 720
                ):
                    raise Unsafe("click_outside_client")
                x, y, _, _ = self.last_window.rect
                hit = self.user.WindowFromPoint(wt.POINT(x + action.point[0], y + action.point[1]))
                if self.user.GetAncestor(hit, 2) != self.last_window.hwnd:
                    raise Unsafe("click_target_occluded_by_another_window")
                if not self.user.SetCursorPos(x + action.point[0], y + action.point[1]):
                    raise Unsafe("cursor_move_failed")
                verify_snapshot(self.last_window, self.metadata())
                if action.kind == "cast_key":
                    self._key_event(virtual_key(action.value))
                elif action.kind == "click":
                    self._mouse_event(action.value)
                time.sleep(0.03)
            else:
                raise Unsafe("unsupported_action_kind")
        finally:
            self.release_all()

    def release_all(self):
        errors = []
        for button in tuple(self.held_mouse):
            try:
                self._mouse_event(button, up=True)
            except Unsafe as error:
                errors.append(error)
        for vk, scan, flags in tuple(self.held_keys):
            try:
                self._key_event(vk, scan, flags, up=True)
            except Unsafe as error:
                errors.append(error)
        if errors:
            raise Unsafe("failed_to_release_owned_inputs")

    def close(self):
        try:
            self.release_all()
        finally:
            if self.sct:
                self.sct.close()
