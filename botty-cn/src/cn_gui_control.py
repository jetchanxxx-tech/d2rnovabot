"""Serialized worker command state machine and production adapter."""

import json
import os
import queue
import sys
import threading

from cn_gui_model import atomic_json


class ManagedControl:
    def __init__(self, runtime, status_path):
        self.runtime = runtime
        self.status_path = status_path
        self.state = "ready"
        self.error = ""
        self.publish()

    def publish(self):
        atomic_json(
            self.status_path, {"pid": os.getpid(), "state": self.state, "error": self.error}
        )

    def command(self, command):
        if self.state in ("stopped", "error"):
            return
        try:
            if command == "start" and self.state == "ready":
                self.state = "starting"
                self.publish()
                self.runtime.start()
                self.state = "running"
            elif command == "pause" and self.state == "running":
                self.runtime.pause()
                self.state = "pause_requested"
            elif command in ("resume", "start") and self.state == "pause_requested":
                self.runtime.resume()
                self.state = "running"
            elif command == "stop":
                self.runtime.stop()
                self.state = "stopped"
            else:
                return
        except Exception as exc:
            self.state = "error"
            self.error = str(exc)
            try:
                self.runtime.stop()
            except Exception as stop_exc:
                self.error += "; cleanup: " + str(stop_exc)
        self.publish()


class LiveRuntime:
    def __init__(self, controllers):
        self.controllers = controllers

    def start(self):
        from main import start_or_pause_bot

        start_or_pause_bot(self.controllers)

    def pause(self):
        bot = self.controllers.game.bot
        if bot is None:
            raise RuntimeError("bot_not_ready")
        if not bot._pausing:
            bot.toggle_pause()

    def resume(self):
        import screen

        screen.start_detecting_window()
        bot = self.controllers.game.bot
        if bot is not None and bot._pausing:
            bot.toggle_pause()

    def stop(self):
        import keyboard
        import screen
        from config import Config
        from utils.custom_mouse import mouse
        from utils.misc import restore_d2r_window_visibility

        # Stop input producers before releasing held inputs.
        try:
            self.controllers.game.stop()
            self.controllers.debugger.stop()
            screen.stop_detecting_window()
        finally:
            for key in (Config().char["show_items"], Config().char["stand_still"], "ctrl", "shift"):
                keyboard.release(key)
            mouse.release(button="left")
            mouse.release(button="right")
            restore_d2r_window_visibility()
            keyboard.unhook_all_hotkeys()


def run_managed(controllers, status_path):
    """EOF from GUI is also STOP; no child survives a normal GUI close/crash."""
    import keyboard
    from config import Config
    from utils import restart

    commands = queue.Queue()
    exited = threading.Event()
    exit_code = [0]

    def request_exit(code):
        exit_code[0] = code
        commands.put("stop")
        exited.wait(12)

    restart.managed_exit_callback = request_exit
    control = ManagedControl(LiveRuntime(controllers), status_path)

    def reader():
        try:
            for line in sys.stdin:
                try:
                    value = json.loads(line)
                    if isinstance(value, dict) and value.get("command") in (
                        "start",
                        "pause",
                        "resume",
                        "stop",
                    ):
                        commands.put(value["command"])
                except ValueError:
                    continue
        finally:
            commands.put("stop")

    threading.Thread(target=reader, daemon=True).start()
    keyboard.add_hotkey(Config().advanced_options["resume_key"], lambda: commands.put("toggle"))
    keyboard.add_hotkey(Config().advanced_options["exit_key"], lambda: commands.put("stop"))
    try:
        while control.state not in ("stopped", "error"):
            command = commands.get()
            waiting = []
            while not commands.empty():
                waiting.append(commands.get_nowait())
            if "stop" in waiting:
                command = "stop"
            else:
                for item in waiting:
                    commands.put(item)
            if command == "toggle":
                command = "pause" if control.state == "running" else "start"
            control.command(command)
    finally:
        if control.state not in ("stopped", "error"):
            control.command("stop")
        exited.set()
    return 1 if control.state == "error" else exit_code[0]
