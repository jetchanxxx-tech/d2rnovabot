from dataclasses import replace

import pytest

from d2rbot.config import Config, Profile
from d2rbot.control import Control
from d2rbot.model import Action, Evidence, StopRequested, Unsafe
from tests.test_config_state import config_data
from tests.test_vision_protection import obs


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


class FakePort:
    replay = False

    def __init__(self, clock, frame=None):
        self.clock = clock
        self.frame = frame or obs()
        self.actions = []
        self.releases = 0
        self.signal = None
        self.after = None

    def capture(self):
        return replace(self.frame, timestamp=self.clock.now())

    def send(self, action):
        self.actions.append(action)
        if self.after:
            self.after(action)

    def release_all(self):
        self.releases += 1

    def poll_signal(self):
        return self.signal


def control(tmp_path, live=True):
    clock = FakeClock()
    port = FakePort(clock)
    cfg = Config.from_dict(config_data(), tmp_path)
    return Control(cfg, Profile(False, {}, {}, {}), port, clock, live=live), port, clock


@pytest.mark.parametrize(
    "change",
    [
        {"foreground": False},
        {"minimized": True},
        {"rect": (0, 0, 1920, 1080)},
        {"process": "notepad.exe"},
    ],
)
def test_unsafe_window_refuses_all_input_and_releases(tmp_path, change):
    ctl, port, _ = control(tmp_path)
    port.frame = replace(port.frame, window=replace(port.frame.window, **change))
    with pytest.raises(Unsafe):
        ctl.key("f2")
    ctl.close()
    assert not port.actions
    assert port.releases


def test_target_handle_and_pid_are_pinned(tmp_path):
    ctl, port, _ = control(tmp_path)
    ctl.observe()
    port.frame = replace(port.frame, window=replace(port.frame.window, hwnd=5))
    with pytest.raises(Unsafe, match="identity"):
        ctl.key("f2")
    assert not port.actions


def test_stale_and_future_frames_are_rejected(tmp_path):
    ctl, port, clock = control(tmp_path)
    clock.value = 5
    port.capture = lambda: replace(port.frame, timestamp=0)
    with pytest.raises(Unsafe, match="stale"):
        ctl.key("f2")
    port.capture = lambda: replace(port.frame, timestamp=10)
    with pytest.raises(Unsafe, match="stale"):
        ctl.key("f2")


def test_default_readonly_control_does_not_send_input(tmp_path):
    ctl, port, _ = control(tmp_path, live=False)
    ctl.key("f2")
    assert not port.actions
    assert ctl.events[-1]["value"] == "f2"


def test_stop_interrupts_wait_and_releases_owned_inputs(tmp_path):
    ctl, port, clock = control(tmp_path)
    original = clock.sleep

    def stop_soon(seconds):
        original(seconds)
        port.signal = "stop"

    clock.sleep = stop_soon
    with pytest.raises(StopRequested):
        ctl.sleep(10)
    ctl.close()
    assert clock.now() < 1
    assert port.releases


def test_missing_click_evidence_is_not_a_coordinate_fallback(tmp_path):
    ctl, port, _ = control(tmp_path)
    with pytest.raises(Unsafe, match="evidence_missing"):
        ctl.click("not_visible")
    assert not port.actions


def test_fresh_belt_evidence_before_potion_dispatch(tmp_path):
    ctl, port, _ = control(tmp_path)
    port.frame = obs(hp=0.7)
    ctl.observe()
    assert port.actions[0] == Action("key", "1")


def test_click_outside_client_rejected_and_text_redacted(tmp_path):
    ctl, port, _ = control(tmp_path)
    with pytest.raises(Unsafe):
        ctl.click_point((1280, 0))
    port.frame.evidence["create_form"] = Evidence(1, (10, 10))
    ctl.text("private123")
    assert all("private123" not in str(x) for x in ctl.events)
    assert "private123" not in repr(Action("text", "private123"))


def test_wait_requires_evidence_not_elapsed_time(tmp_path):
    ctl, _, clock = control(tmp_path)
    with pytest.raises(Unsafe, match="timeout"):
        ctl.wait_for("missing", timeout=0.3)
    assert clock.now() <= 0.41


def test_cast_waits_for_selected_skill_and_cast_effect(tmp_path):
    ctl, port, _ = control(tmp_path)

    def after(action):
        if action.kind == "key" and action.value == "f4":
            port.frame.evidence["skill_es"] = Evidence(1, (100, 100))
        elif action.kind == "click":
            port.frame.evidence["energy_shield_active"] = Evidence(1, (100, 100))

    port.after = after
    ctl.cast("energy_shield", "skill_es", "energy_shield_active")
    assert [a.kind for a in port.actions] == ["key", "click"]


def test_route_teleport_does_not_click_without_selected_skill_evidence(tmp_path):
    from d2rbot.config import RouteStep

    ctl, port, _ = control(tmp_path)
    ctl.profile = Profile(
        False, {}, {}, {"move": (RouteStep("cast", "in_game", point=(700, 300), key="teleport"),)}
    )
    with pytest.raises(Unsafe, match="skill_teleport"):
        ctl.route("move")
    assert [a.kind for a in port.actions] == ["key"]


def test_template_route_recomputes_position_from_the_input_frame(tmp_path):
    from d2rbot.config import RouteStep

    ctl, port, _ = control(tmp_path)
    port.frame.evidence["red_portal"] = Evidence(1, (100, 100))
    ctl.profile = Profile(
        False, {}, {}, {"move": (RouteStep("click", "in_game", template="red_portal"),)}
    )
    original = ctl.wait_for

    def move_after_observation(name, **kwargs):
        result = original(name, **kwargs)
        if name == "red_portal":
            port.frame = replace(
                port.frame, evidence={**port.frame.evidence, "red_portal": Evidence(1, (111, 111))}
            )
        return result

    ctl.wait_for = move_after_observation
    ctl.route("move")
    assert port.actions[-1].point == (111, 111)


def test_stop_between_capture_and_delivery_prevents_input(tmp_path):
    ctl, port, clock = control(tmp_path)

    def capture_then_stop():
        port.signal = "stop"
        return replace(port.frame, timestamp=clock.now())

    port.capture = capture_then_stop
    with pytest.raises(StopRequested):
        ctl.key("f2")
    assert not port.actions


def test_slow_event_sink_cannot_make_stale_input_appear_fresh(tmp_path):
    ctl, port, clock = control(tmp_path)
    ctl.event_sink = lambda event: clock.sleep(1)
    with pytest.raises(Unsafe, match="stale"):
        ctl.key("f2")
    assert not port.actions
