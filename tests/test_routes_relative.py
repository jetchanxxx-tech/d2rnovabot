from dataclasses import fields, replace

import pytest

from d2rbot.config import Casting, Profile, RouteStep
from d2rbot.model import Action, Evidence, Unsafe
from tests.test_control import control


def route_profile(tmp_path, step):
    return Profile.from_dict(
        {
            "version": 1,
            "calibrated": False,
            "templates": {
                name: {"file": f"{name}.png", "roi": [0, 0, 1280, 720], "threshold": 0.95}
                for name in ("anchor", "in_game", "skill_teleport")
            },
            "routes": {"move": [step]},
        },
        tmp_path,
    )


def test_route_step_offset_is_last_and_defaults_to_zero(tmp_path):
    assert [f.name for f in fields(RouteStep)] == [
        "kind",
        "expect",
        "template",
        "point",
        "key",
        "offset",
    ]
    step = RouteStep("cast", "in_game", "anchor", None, "teleport")
    assert step.offset == (0, 0)
    old = route_profile(tmp_path, {"kind": "click", "expect": "in_game", "template": "anchor"})
    assert old.routes["move"][0].offset == (0, 0)


@pytest.mark.parametrize("kind", ["click", "cast"])
@pytest.mark.parametrize("offset", [[25, -30], (-1279, 719), (1279, -719)])
def test_profile_accepts_template_relative_offset(tmp_path, kind, offset):
    step = {"kind": kind, "expect": "in_game", "template": "anchor", "offset": offset}
    if kind == "cast":
        step["key"] = "teleport"
    parsed = route_profile(tmp_path, step).routes["move"][0]
    assert parsed.offset == tuple(offset)
    assert type(parsed.offset) is tuple


@pytest.mark.parametrize(
    "offset",
    [
        None,
        True,
        1,
        0.0,
        "12",
        {0: 1, 1: 2},
        {1, 2},
        [],
        [1],
        [1, 2, 3],
        [True, 0],
        [0, False],
        [1.0, 0],
        [0, -1.0],
        ["1", 0],
        [0, None],
        [1280, 0],
        [-1280, 0],
        [0, 720],
        [0, -720],
        [10**30, 0],
    ],
)
def test_profile_rejects_invalid_offset(tmp_path, offset):
    with pytest.raises(ValueError, match="offset"):
        route_profile(
            tmp_path,
            {"kind": "click", "expect": "in_game", "template": "anchor", "offset": offset},
        )


@pytest.mark.parametrize(
    "step",
    [
        {"kind": "click", "point": [300, 200]},
        {"kind": "cast", "key": "teleport", "point": [300, 200]},
        {"kind": "wait", "template": "anchor"},
        {"kind": "key", "key": "esc", "template": "anchor"},
        {"kind": "wait"},
        {"kind": "key", "key": "esc"},
    ],
)
def test_nonzero_offset_requires_template_click_or_cast(tmp_path, step):
    with pytest.raises(ValueError, match="offset"):
        route_profile(tmp_path, {**step, "expect": "in_game", "offset": [-1, 2]})


@pytest.mark.parametrize(
    "step",
    [
        {"kind": "click", "point": [300, 200]},
        {"kind": "cast", "key": "teleport", "point": [300, 200]},
        {"kind": "wait"},
        {"kind": "key", "key": "esc"},
    ],
)
@pytest.mark.parametrize("offset_fields", [{}, {"offset": [0, 0]}])
def test_zero_offset_preserves_existing_route_kinds(tmp_path, step, offset_fields):
    parsed = route_profile(tmp_path, {**step, "expect": "in_game", **offset_fields})
    assert parsed.routes["move"][0].offset == (0, 0)


def relative_control(tmp_path, *, mode="classic"):
    ctl, port, clock = control(tmp_path, live=False)
    port.replay = True  # Synthetic FakePort only; never construct a WindowsPort.
    ctl.cfg = replace(ctl.cfg, casting=Casting(mode))
    port.frame = replace(
        port.frame,
        evidence={
            **port.frame.evidence,
            "anchor": Evidence(1, (100, 100)),
            "skill_teleport": Evidence(1, (10, 10)),
        },
    )
    return ctl, port, clock


def set_anchor(port, point):
    port.frame = replace(port.frame, evidence={**port.frame.evidence, "anchor": Evidence(1, point)})


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({}, (400, 300)),
        ({"offset": (0, 0)}, (400, 300)),
        ({"offset": (-25, 30)}, (375, 330)),
        ({"offset": (25, -30)}, (425, 270)),
    ],
)
def test_click_relocates_template_and_delivers_from_the_same_fresh_frame(
    tmp_path, kwargs, expected
):
    ctl, port, _ = relative_control(tmp_path)
    ctl.observe()  # Cached location must not be reused.
    set_anchor(port, (400, 300))
    capture = port.capture
    captures = []

    def moving_capture():
        frame = capture()
        captures.append(frame)
        set_anchor(port, (600, 500))  # A second capture would require another target.
        return frame

    port.capture = moving_capture
    ctl.click("anchor", require="in_game", **kwargs)
    assert port.actions == [Action("click", "left", expected)]
    assert len(captures) == 1


@pytest.mark.parametrize(
    "offset, expected",
    [((-100, -100), (0, 0)), ((1179, 619), (1279, 719))],
)
def test_click_accepts_targets_at_client_edges(tmp_path, offset, expected):
    ctl, port, _ = relative_control(tmp_path)
    ctl.click("anchor", offset=offset)
    assert port.actions == [Action("click", "left", expected)]


@pytest.mark.parametrize("offset", [(-101, 0), (1180, 0), (0, -101), (0, 620)])
def test_click_rejects_relative_target_outside_client_without_input(tmp_path, offset):
    ctl, port, _ = relative_control(tmp_path)
    with pytest.raises(Unsafe, match="click_outside_client"):
        ctl.click("anchor", offset=offset)
    assert not port.actions


def test_click_checks_inventory_lock_at_offset_target_not_template_center(tmp_path):
    ctl, port, _ = relative_control(tmp_path)
    ctl.cfg = replace(ctl.cfg, inventory=replace(ctl.cfg.inventory, grid=(800, 400, 400, 200)))
    set_anchor(port, (1000, 450))
    port.frame.evidence["inventory_open"] = Evidence(1, (10, 10))
    assert not ctl.cfg.inventory.protected_point((1000, 450))
    assert ctl.cfg.inventory.protected_point((1150, 450))
    with pytest.raises(Unsafe, match="locked_inventory_click_blocked"):
        ctl.click("anchor", offset=(150, 0))
    assert not port.actions


@pytest.mark.parametrize("missing", ["anchor", "in_game"])
def test_click_offset_still_requires_fresh_target_and_scene_evidence(tmp_path, missing):
    ctl, port, _ = relative_control(tmp_path)
    del port.frame.evidence[missing]
    with pytest.raises(Unsafe, match=f"evidence_missing:{missing}"):
        ctl.click("anchor", require="in_game", offset=(-25, 30))
    assert not port.actions


@pytest.mark.parametrize("mode", ["quick", "classic"])
@pytest.mark.parametrize("kind", ["click", "cast"])
@pytest.mark.parametrize(
    "offset, expected",
    [((-25, 30), (375, 330)), ((25, -30), (425, 270)), ((0, 0), (400, 300))],
)
def test_route_relocates_template_offset_on_the_actual_delivery_frame(
    tmp_path, mode, kind, offset, expected
):
    ctl, port, _ = relative_control(tmp_path, mode=mode)
    step = {"kind": kind, "expect": "in_game", "template": "anchor", "offset": offset}
    if kind == "cast":
        step["key"] = "teleport"
    ctl.profile = route_profile(tmp_path, step)
    wait_for, capture = ctl.wait_for, port.capture
    relocated = False
    captured = []
    delivered = []

    def moving_capture():
        frame = capture()
        captured.append(frame)
        if relocated:
            set_anchor(port, (600, 500))
        return frame

    def relocate_after_wait(name, **kwargs):
        nonlocal relocated
        frame = wait_for(name, **kwargs)
        if name == "anchor":
            set_anchor(port, (400, 300))
            relocated = True
        return frame

    port.capture = moving_capture
    port.after = lambda action: delivered.append(captured[-1])
    ctl.wait_for = relocate_after_wait
    ctl.route("move")
    expected_actions = (
        [Action("cast_key", "f1", expected)]
        if kind == "cast" and mode == "quick"
        else [Action("key", "f1"), Action("click", "right", expected)]
        if kind == "cast"
        else [Action("click", "left", expected)]
    )
    assert port.actions == expected_actions
    assert delivered[-1].evidence["anchor"].point == (400, 300)


@pytest.mark.parametrize("mode", ["quick", "classic"])
@pytest.mark.parametrize("kind", ["click", "cast"])
@pytest.mark.parametrize("offset", [(-101, 0), (1180, 0), (0, -101), (0, 620)])
def test_route_rejects_offset_targets_beyond_each_client_edge(tmp_path, mode, kind, offset):
    ctl, port, _ = relative_control(tmp_path, mode=mode)
    ctl.profile = route_profile(
        tmp_path,
        {
            "kind": kind,
            "expect": "in_game",
            "template": "anchor",
            "offset": offset,
            **({"key": "teleport"} if kind == "cast" else {}),
        },
    )
    with pytest.raises(Unsafe, match="outside_client"):
        ctl.route("move")
    assert port.actions == ([Action("key", "f1")] if kind == "cast" and mode == "classic" else [])


@pytest.mark.parametrize("mode", ["quick", "classic"])
@pytest.mark.parametrize("kind", ["click", "cast"])
def test_route_offset_preserves_panel_and_locked_inventory_guards(tmp_path, mode, kind):
    ctl, port, _ = relative_control(tmp_path, mode=mode)
    ctl.cfg = replace(ctl.cfg, inventory=replace(ctl.cfg.inventory, grid=(800, 400, 400, 200)))
    set_anchor(port, (1000, 450))
    ctl.profile = route_profile(
        tmp_path,
        {
            "kind": kind,
            "expect": "in_game",
            "template": "anchor",
            "offset": [150, 0],
            **({"key": "teleport"} if kind == "cast" else {}),
        },
    )
    wait_for = ctl.wait_for

    def open_inventory_after_wait(name, **kwargs):
        frame = wait_for(name, **kwargs)
        if name == "anchor":
            port.frame.evidence["inventory_open"] = Evidence(1, (10, 10))
        return frame

    ctl.wait_for = open_inventory_after_wait
    reason = (
        "cast_with_panel_open"
        if kind == "cast" and mode == "quick"
        else "locked_inventory_click_blocked"
    )
    with pytest.raises(Unsafe, match=reason):
        ctl.route("move")
    assert port.actions == ([Action("key", "f1")] if kind == "cast" and mode == "classic" else [])


@pytest.mark.parametrize("mode", ["quick", "classic"])
@pytest.mark.parametrize("missing", ["anchor", "skill_teleport"])
def test_route_template_cast_rechecks_required_evidence_after_wait(tmp_path, mode, missing):
    ctl, port, _ = relative_control(tmp_path, mode=mode)
    ctl.profile = route_profile(
        tmp_path,
        {
            "kind": "cast",
            "expect": "in_game",
            "template": "anchor",
            "key": "teleport",
            "offset": [-25, 30],
        },
    )
    wait_for = ctl.wait_for

    def lose_evidence_after_wait(name, **kwargs):
        frame = wait_for(name, **kwargs)
        if name == "anchor":
            port.frame = replace(
                port.frame, evidence={n: e for n, e in port.frame.evidence.items() if n != missing}
            )
        return frame

    ctl.wait_for = lose_evidence_after_wait
    with pytest.raises(Unsafe, match=f"evidence_missing:{missing}"):
        ctl.route("move")
    assert port.actions == ([Action("key", "f1")] if mode == "classic" else [])


@pytest.mark.parametrize("mode", ["quick", "classic"])
def test_absolute_point_teleport_routes_remain_unchanged(tmp_path, mode):
    ctl, port, _ = relative_control(tmp_path, mode=mode)
    ctl.profile = route_profile(
        tmp_path,
        {"kind": "cast", "expect": "in_game", "point": [700, 300], "key": "teleport"},
    )
    ctl.route("move")
    assert port.actions == (
        [Action("cast_key", "f1", (700, 300))]
        if mode == "quick"
        else [Action("key", "f1"), Action("click", "right", (700, 300))]
    )


@pytest.mark.parametrize("mode", ["quick", "classic"])
@pytest.mark.parametrize("kind", ["wait", "key", "click", "cast"])
def test_route_expect_requires_point_two_seconds_of_continuous_evidence(tmp_path, mode, kind):
    ctl, port, clock = relative_control(tmp_path, mode=mode)
    step = {"kind": kind, "expect": "in_game"}
    if kind in {"click", "cast"}:
        step.update(template="anchor", offset=[-25, 30])
    if kind in {"key", "cast"}:
        step["key"] = "teleport" if kind == "cast" else "esc"
    ctl.profile = route_profile(tmp_path, step)
    capture = port.capture

    def flickering_expect():
        frame = capture()
        if 0.1 <= clock.now() < 0.2:
            frame = replace(
                frame, evidence={name: e for name, e in frame.evidence.items() if name != "in_game"}
            )
        return frame

    port.capture = flickering_expect
    ctl.route("move")
    assert clock.now() >= 0.4  # 0.1s dropout resets the 0.2s confirmation window.


def test_quick_template_cast_preserves_unknown_scene_rejection(tmp_path):
    ctl, port, _ = relative_control(tmp_path, mode="quick")
    ctl.profile = route_profile(
        tmp_path,
        {
            "kind": "cast",
            "expect": "in_game",
            "template": "anchor",
            "key": "teleport",
            "offset": [-25, 30],
        },
    )
    wait_for = ctl.wait_for

    def lose_scene_after_wait(name, **kwargs):
        frame = wait_for(name, **kwargs)
        if name == "anchor":
            port.frame = replace(
                port.frame,
                evidence={n: e for n, e in port.frame.evidence.items() if n != "in_game"},
            )
        return frame

    ctl.wait_for = lose_scene_after_wait
    with pytest.raises(Unsafe, match="input_scene_unknown"):
        ctl.route("move")
    assert not port.actions


def test_stable_route_anchor_cannot_finish_while_camera_keeps_moving(tmp_path):
    from dataclasses import replace

    ctl, port, clock = control(tmp_path)
    original_capture = port.capture

    def moving_camera():
        frame = original_capture()
        return replace(
            frame,
            evidence={
                **frame.evidence,
                "anchor": Evidence(1, (100 + round(clock.now() * 100), 200)),
            },
        )

    port.capture = moving_camera
    with pytest.raises(Unsafe, match="timeout:anchor"):
        ctl.wait_for("anchor", stable=0.3, timeout=0.6)
    assert not port.actions


def test_stable_anchor_tracks_drift_from_start_not_just_last_frame(tmp_path):
    from dataclasses import replace

    ctl, port, clock = control(tmp_path)
    original_capture = port.capture

    def slow_camera():
        frame = original_capture()
        return replace(
            frame,
            evidence={
                **frame.evidence,
                "anchor": Evidence(1, (100 + round(clock.now() * 10), 200)),
            },
        )

    port.capture = slow_camera
    with pytest.raises(Unsafe, match="timeout:anchor"):
        ctl.wait_for("anchor", stable=0.5, timeout=0.9)


def test_stable_route_anchor_waits_until_camera_stops(tmp_path):
    from dataclasses import replace

    ctl, port, clock = control(tmp_path)
    original_capture = port.capture

    def stopping_camera():
        frame = original_capture()
        return replace(
            frame,
            evidence={
                **frame.evidence,
                "anchor": Evidence(1, (100 + round(min(0.6, clock.now()) * 100), 200)),
            },
        )

    port.capture = stopping_camera
    frame = ctl.wait_for("anchor", stable=0.3, timeout=1.5)
    assert clock.now() >= 0.9
    assert frame.evidence["anchor"].point == (160, 200)
