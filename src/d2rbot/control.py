from __future__ import annotations

import time
from typing import Protocol

from .config import Config, Profile
from .model import Action, Observation, StopRequested, Unsafe
from .protection import Protection


class Port(Protocol):
    replay: bool

    def capture(self) -> Observation: ...
    def send(self, action: Action) -> None: ...
    def release_all(self) -> None: ...
    def poll_signal(self) -> str | None: ...


class Clock:
    @staticmethod
    def now():
        return time.monotonic()

    @staticmethod
    def sleep(seconds):
        time.sleep(seconds)


class Control:
    def __init__(
        self, cfg: Config, profile: Profile, port: Port, clock=None, *, live=False, event_sink=None
    ):
        self.cfg, self.profile, self.port = cfg, profile, port
        self.clock = clock or Clock()
        self.live = live
        self.policy = Protection(cfg)
        self.events = []
        self.event_sink = event_sink
        self.bound = None
        self.last: Observation | None = None
        self.deadline = self.clock.now() + cfg.game.max_runtime_seconds
        self.allow_dead_merc = False
        self.require_buffs = False
        self.exiting = False

    def _frame(self):
        if self.port.poll_signal() == "stop" or self.clock.now() >= self.deadline:
            raise StopRequested("stop_requested_or_runtime_limit")
        obs = self.port.capture()
        self.last = obs
        w = obs.window
        age = self.clock.now() - obs.timestamp
        if age < -0.01 or age > self.cfg.timing.frame_max_age:
            raise Unsafe("stale_or_future_frame")
        if (
            not w.foreground
            or w.minimized
            or w.process.lower() != self.cfg.game.process_name.lower()
            or w.rect[2:] != (1280, 720)
        ):
            raise Unsafe("unsafe_window_or_client_size")
        identity = (w.hwnd, w.pid)
        if self.bound is None:
            self.bound = identity
        elif self.bound != identity:
            raise Unsafe("window_identity_changed")
        if obs.has("character_dead") or obs.has("disconnected"):
            raise Unsafe("disconnected_or_character_dead")
        return obs

    def observe(self):
        obs = self._frame()
        if self.exiting:
            return obs
        while True:
            actions = self.policy.decide(
                obs,
                self.clock.now(),
                allow_dead_merc=self.allow_dead_merc,
                require_buffs=self.require_buffs,
            )
            if actions and actions[0].kind == "hold":
                self.clock.sleep(self.cfg.timing.poll_seconds)
                obs = self._frame()
                continue
            for action in actions:
                fresh = self._frame()
                slot = next(s for s in self.cfg.belt if s.key == action.value)
                if not fresh.has(slot.template) or not fresh.has("in_game"):
                    raise Unsafe("potion_evidence_changed")
                self._deliver(action, fresh)
                obs = self._frame()
            return obs

    def _deliver(self, action: Action, obs: Observation):
        if action.kind == "cast_key" and any(
            obs.has(n) for n in ("inventory_open", "stash_open", "repair_vendor_open", "save_exit")
        ):
            raise Unsafe("cast_with_panel_open")
        if (
            action.kind == "click"
            and action.point is not None
            and any(
                obs.has(name) for name in ("inventory_open", "stash_open", "repair_vendor_open")
            )
            and self.cfg.inventory.protected_point(action.point)
        ):
            raise Unsafe("locked_inventory_click_blocked")
        if self.clock.now() - obs.timestamp > self.cfg.timing.frame_max_age:
            raise Unsafe("stale_frame_before_input")
        event = action.public()
        self.events.append(event)
        if self.event_sink:
            self.event_sink({"event": "action", **event})
        # Logging may block; recheck stop/freshness at the actual delivery boundary.
        if self.port.poll_signal() == "stop" or self.clock.now() >= self.deadline:
            raise StopRequested("stop_requested_before_input")
        if self.clock.now() - obs.timestamp > self.cfg.timing.frame_max_age:
            raise Unsafe("stale_frame_after_logging")
        if self.live or getattr(self.port, "replay", False):
            self.port.send(action)

    def _input(self, action, require=None):
        obs = self.observe()
        if require and not obs.has(require):
            raise Unsafe(f"evidence_missing:{require}")
        if not any(obs.has(x) for x in ["in_game", "online_lobby", "create_form", "save_exit"]):
            raise Unsafe("input_scene_unknown")
        self._deliver(action, obs)

    def key(self, key, *, modifiers=(), require=None):
        self._input(Action("key", key, modifiers=modifiers), require)

    def text(self, text, *, require="create_form"):
        # Per-character guards prevent a long password/name write from ignoring focus loss.
        for char in text:
            self._input(Action("text", char), require)

    def click(self, template, *, button="left", require=None, offset=(0, 0)):
        self._template_input("click", button, template, require=require, offset=offset)

    def cast_template(self, key, template, *, require="in_game", offset=(0, 0)):
        self._template_input("cast_key", key, template, require=require, offset=offset)

    def _template_input(self, kind, value, template, *, require, offset):
        obs = self.observe()
        if require and not obs.has(require):
            raise Unsafe(f"evidence_missing:{require}")
        if not obs.has(template):
            raise Unsafe(f"evidence_missing:{template}")
        if kind == "cast_key" and not any(
            obs.has(x) for x in ["in_game", "online_lobby", "create_form", "save_exit"]
        ):
            raise Unsafe("input_scene_unknown")
        point = obs.evidence[template].point
        point = (point[0] + offset[0], point[1] + offset[1])
        if any(type(x) is not int for x in point) or not (
            0 <= point[0] < 1280 and 0 <= point[1] < 720
        ):
            raise Unsafe("cast_outside_client" if kind == "cast_key" else "click_outside_client")
        self._deliver(Action(kind, value, point), obs)

    def click_point(self, point, *, button="left", require="in_game", modifiers=()):
        if (
            len(point) != 2
            or any(type(x) is not int for x in point)
            or not (0 <= point[0] < 1280 and 0 <= point[1] < 720)
        ):
            raise Unsafe("click_outside_client")
        self._input(Action("click", button, tuple(point), modifiers=modifiers), require)

    def move_point(self, point, *, require="in_game"):
        if (
            len(point) != 2
            or any(type(v) is not int for v in point)
            or not (0 <= point[0] < 1280 and 0 <= point[1] < 720)
        ):
            raise Unsafe("move_outside_client")
        self._input(Action("move", point=tuple(point)), require)

    def wait_for(self, name, *, timeout=None, stable=0):
        end = self.clock.now() + (self.cfg.timing.stage_timeout if timeout is None else timeout)
        since = None
        origin = None
        while self.clock.now() <= end:
            obs = self.observe()
            if obs.has(name):
                point = obs.evidence[name].point
                # Presence is not arrival: an anchor can remain visible while the
                # camera is moving. Measure drift from the stability window's origin.
                if (
                    origin is None
                    or max(abs(a - b) for a, b in zip(point, origin, strict=True)) > 2
                ):
                    since, origin = self.clock.now(), point
                if self.clock.now() - since >= stable:
                    return obs
            else:
                since, origin = None, None
            self.clock.sleep(self.cfg.timing.poll_seconds)
        raise Unsafe(f"timeout:{name}")

    def wait_any(self, names, *, timeout=None, stable=0):
        end = self.clock.now() + (self.cfg.timing.stage_timeout if timeout is None else timeout)
        since = None
        previous = None
        while self.clock.now() <= end:
            frame = self.observe()
            present = tuple(n for n in names if frame.has(n))
            if len(present) == 1:
                since = self.clock.now() if present != previous else since
                if self.clock.now() - since >= stable:
                    return frame
            else:
                since = None
            previous = present
            self.clock.sleep(self.cfg.timing.poll_seconds)
        raise Unsafe("timeout_any:" + ",".join(names))

    def wait_absent(self, name, *, timeout=None):
        end = self.clock.now() + (self.cfg.timing.stage_timeout if timeout is None else timeout)
        while self.clock.now() <= end:
            obs = self.observe()
            if not obs.has(name):
                return obs
            self.clock.sleep(self.cfg.timing.poll_seconds)
        raise Unsafe(f"timeout_absent:{name}")

    def sleep(self, seconds):
        end = self.clock.now() + seconds
        while self.clock.now() < end:
            self.observe()
            self.clock.sleep(min(self.cfg.timing.poll_seconds, end - self.clock.now()))
        self.observe()

    def cast_at(self, key, point, *, require="in_game"):
        if (
            len(point) != 2
            or any(type(v) is not int for v in point)
            or not (0 <= point[0] < 1280 and 0 <= point[1] < 720)
        ):
            raise Unsafe("cast_outside_client")
        self._input(Action("cast_key", key, tuple(point)), require)

    def cast(self, skill, selected, effect=None, *, point=(640, 360)):
        if self.cfg.casting.mode == "quick":
            self.cast_at(getattr(self.cfg.keys, skill), point)
            if effect:
                self.wait_for(effect)
            self.sleep(self.cfg.timing.cast_seconds)
            return
        self.key(getattr(self.cfg.keys, skill), require="in_game")
        self.wait_for(selected)
        self.click_point(point, button="right", require=selected)
        if effect:
            self.wait_for(effect)
        self.sleep(self.cfg.timing.cast_seconds)

    def route(self, name):
        steps = self.profile.routes.get(name)
        if not steps:
            raise Unsafe(f"route_missing:{name}")
        for step in steps:
            key = getattr(self.cfg.keys, step.key, step.key) if step.key else None
            if step.kind == "cast" and self.cfg.casting.mode == "quick":
                self.wait_for("skill_teleport")
                if step.template:
                    self.wait_for(step.template)
                    self.cast_template(
                        key, step.template, require="skill_teleport", offset=step.offset
                    )
                else:
                    self.cast_at(key, step.point, require="skill_teleport")
                self.wait_for(step.expect, stable=0.2)
                continue
            if step.kind in {"key", "cast"}:
                self.key(key, require="in_game")
            if step.kind == "cast":
                self.wait_for("skill_teleport")
            if step.kind in {"click", "cast"}:
                button = "right" if step.kind == "cast" else "left"
                require = "skill_teleport" if step.kind == "cast" else "in_game"
                if step.template:
                    self.wait_for(step.template)
                    self.click(step.template, button=button, require=require, offset=step.offset)
                else:
                    self.click_point(step.point, button=button, require=require)
            self.wait_for(step.expect, stable=0.2)

    def close(self):
        self.port.release_all()
