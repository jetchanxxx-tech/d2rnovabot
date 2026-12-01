from dataclasses import replace

import pytest

from d2rbot.model import Evidence, Unsafe
from tests.test_runner import setup


def test_online_character_selection_is_entered_before_create_form(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    port.phase = "character"
    original_refresh = port.refresh
    original_send = port.send

    def refresh():
        if port.phase == "character":
            port.frame = replace(
                port.frame,
                evidence={
                    "character_select": Evidence(1, (100, 100)),
                    "online_character_selected": Evidence(1, (100, 100)),
                    "lobby_button": Evidence(1, (600, 650)),
                },
            )
        else:
            original_refresh()

    def send(action):
        if action.kind == "click" and action.point == (600, 650):
            port.actions.append(action)
            port.phase = "lobby"
            refresh()
        else:
            original_send(action)

    port.refresh = refresh
    port.send = send
    refresh()
    runner._create_online_game()
    assert port.phase == "town"
    assert any(a.point == (600, 650) for a in port.actions)


def test_private_game_disallows_friends_list_bypass_before_create(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    original_refresh = port.refresh
    original_send = port.send
    port.friends = True

    def refresh():
        original_refresh()
        if port.phase == "create":
            ev = dict(port.frame.evidence)
            ev.pop("friends_join_disabled", None)
            ev["friends_join_enabled" if port.friends else "friends_join_disabled"] = Evidence(
                1, (870, 343)
            )
            ev["friends_join_toggle"] = Evidence(1, (870, 343))
            port.frame = replace(port.frame, evidence=ev)

    def send(action):
        if action.kind == "click" and action.point == (870, 343):
            port.actions.append(action)
            port.friends = False
            refresh()
        else:
            if action.point == (120, 100):
                assert port.friends is False
            original_send(action)

    port.refresh = refresh
    port.send = send
    refresh()
    runner._create_online_game()
    assert port.friends is False
    assert port.phase == "town"


def test_unknown_friends_join_status_prevents_submission(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    original = port.refresh

    def refresh():
        original()
        port.frame.evidence.pop("friends_join_disabled", None)

    port.refresh = refresh
    refresh()
    with pytest.raises(Unsafe, match="friends_join"):
        runner._create_online_game()
    assert not any(a.point == (120, 100) for a in port.actions)
