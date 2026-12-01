from copy import deepcopy

import pytest

from d2rbot.config import Config, Profile
from d2rbot.state import PersistentState, StateStore


def config_data():
    return {
        "game": {
            "mode": "online",
            "process_name": "D2R.exe",
            "room_prefix": "kp",
            "password_env": "D2RBOT_GAME_PASSWORD",
            "difficulty": "hell",
            "max_games": 3,
            "max_runtime_seconds": 600,
            "cooldown_seconds": 30,
        },
        "window": {"width": 1280, "height": 720},
        "keys": {
            "teleport": "f1",
            "nova": "f2",
            "energy_shield": "f4",
            "thunder_storm": "f5",
            "battle_command": "f6",
            "battle_orders": "f7",
            "weapon_swap": "w",
            "show_items": "alt",
        },
        "timing": {
            "cast_seconds": 0.5,
            "poll_seconds": 0.1,
            "stage_timeout": 5,
            "combat_timeout": 4,
            "frame_max_age": 0.4,
        },
        "protection": {
            "health_potion": 0.8,
            "mana_potion": 0.65,
            "rejuv_health": 0.5,
            "rejuv_mana": 0.3,
            "exit_health": 0.25,
            "exit_mana": 0.08,
            "merc_health_potion": 0.7,
            "merc_rejuv": 0.35,
            "potion_cooldown": 1.0,
            "recovery_timeout": 4.0,
        },
        "belt": [
            {"key": str(i), "kind": kind, "template": f"belt_{i}"}
            for i, kind in enumerate(["health", "mana", "rejuv", "rejuv"], 1)
        ],
        "paths": {
            "profile": "profiles/test.json",
            "state": "runtime/state.json",
            "logs": "runtime/logs",
        },
        "loot": {"enabled": False},
    }


def test_valid_config_is_online_only_and_secrets_only_in_env(tmp_path, monkeypatch):
    cfg = Config.from_dict(config_data(), tmp_path)
    assert cfg.game.mode == "online"
    assert cfg.paths.profile == tmp_path / "profiles/test.json"
    monkeypatch.setenv("D2RBOT_GAME_PASSWORD", "private123")
    assert cfg.password() == "private123"
    assert "private123" not in repr(cfg)


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("game", "mode", "offline"),
        ("window", "width", 1920),
        ("game", "max_games", 0),
        ("game", "max_games", True),
        ("game", "cooldown_seconds", -1),
        ("game", "room_prefix", "space bad"),
        ("keys", "nova", "f12"),
        ("keys", "nova", "w"),
        ("protection", "exit_mana", 0.9),
        ("protection", "exit_mana", float("nan")),
        ("loot", "enabled", "false"),
        ("game", "password", "must-not-be-kept"),
    ],
)
def test_reject_unsafe_config(tmp_path, section, key, value):
    raw = config_data()
    raw[section][key] = value
    with pytest.raises(ValueError):
        Config.from_dict(raw, tmp_path)


def test_reject_mana_only_belt_for_merc_and_duplicate_slots(tmp_path):
    raw = config_data()
    raw["belt"] = [{"key": "1", "kind": "mana", "template": "belt_1"}] * 4
    with pytest.raises(ValueError):
        Config.from_dict(raw, tmp_path)


def test_empty_or_unicode_password_rejected_without_disclosing_it(tmp_path, monkeypatch):
    cfg = Config.from_dict(config_data(), tmp_path)
    for secret in ["", "密码敏感", "x" * 16]:
        monkeypatch.setenv(cfg.game.password_env, secret)
        with pytest.raises(ValueError) as error:
            cfg.password()
        assert not secret or secret not in str(error.value)


def test_profile_requires_actual_calibration_and_restricts_paths(tmp_path):
    raw = {"version": 1, "calibrated": False, "templates": {}, "meters": {}, "routes": {}}
    profile = Profile.from_dict(raw, tmp_path)
    assert profile.live_issues()
    for path in ["../outside.png", str(tmp_path / "absolute.png")]:
        escaped = deepcopy(raw)
        escaped["templates"] = {
            "online_selected": {"file": path, "roi": [0, 0, 50, 50], "threshold": 0.95}
        }
        with pytest.raises(ValueError):
            Profile.from_dict(escaped, tmp_path)


def test_reject_invalid_roi_and_impossible_threshold(tmp_path):
    for roi, threshold in [([0, 0, 2000, 50], 0.9), ([0, 0, 0, 1], 0.9), ([0, 0, 10, 10], 0.4)]:
        with pytest.raises(ValueError):
            Profile.from_dict(
                {
                    "version": 1,
                    "calibrated": True,
                    "templates": {"test": {"file": "a.png", "roi": roi, "threshold": threshold}},
                    "meters": {},
                    "routes": {},
                },
                tmp_path,
            )


def test_pending_revive_survives_restart_and_only_changes_when_saved(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(path)
    assert store.load() == PersistentState()
    state = PersistentState(pending_merc_revive=True, game_sequence=17)
    store.save(state)
    assert StateStore(path).load() == state
    assert not list(tmp_path.glob("*.tmp"))
    assert "password" not in path.read_text()


def test_corrupt_state_is_not_silently_reset(tmp_path):
    path = tmp_path / "state.json"
    for payload in [
        "broken",
        '{"pending_merc_revive":"false","game_sequence":0}',
        '{"pending_merc_revive":false,"game_sequence":-1}',
    ]:
        path.write_text(payload)
        with pytest.raises(ValueError):
            StateStore(path).load()


def test_exclusive_runtime_lock_does_not_override_an_existing_lock(tmp_path):
    store = StateStore(tmp_path / "state.json")
    with store.lock():
        with pytest.raises(RuntimeError):
            with store.lock():
                pytest.fail("second live runner acquired the lock")
    with store.lock():
        pass


def test_live_profile_requires_selected_difficulty_and_loot_destination_sensors(tmp_path):
    raw = config_data()
    raw["loot"]["enabled"] = True
    cfg = Config.from_dict(raw, tmp_path)
    profile = Profile(False, {}, {}, {})
    issues = profile.live_issues(cfg)
    assert any("difficulty_hell_selected" in x for x in issues)
    assert any("inventory" in x for x in issues)
    assert any("belt" in x for x in issues)


def test_profile_rejects_boolean_version_and_overlapping_meter_colors(tmp_path):
    for raw in [
        {"version": True, "calibrated": False},
        {
            "version": 1,
            "calibrated": False,
            "meters": {
                "health": {
                    "roi": [0, 0, 10, 10],
                    "fill_bgr_min": [0, 0, 0],
                    "fill_bgr_max": [200, 200, 200],
                    "empty_bgr_min": [0, 0, 0],
                    "empty_bgr_max": [20, 20, 20],
                }
            },
        },
    ]:
        with pytest.raises(ValueError):
            Profile.from_dict(raw, tmp_path)


def test_runtime_lock_conflict_is_a_user_visible_bot_error(tmp_path):
    from d2rbot.model import BotError

    store = StateStore(tmp_path / "state.json")
    with store.lock():
        with pytest.raises(BotError):
            with store.lock():
                pytest.fail("acquired an existing lock")


def test_custom_belt_keys_preserve_user_skill_bindings_and_column_order(tmp_path):
    raw = config_data()
    raw["keys"] = {
        "teleport": "f",
        "nova": "a",
        "energy_shield": "3",
        "thunder_storm": "4",
        "battle_command": "1",
        "battle_orders": "2",
        "weapon_swap": "x",
        "show_items": "alt",
    }
    for slot, key in zip(raw["belt"], "qwer", strict=True):
        slot.update(key=key, kind="rejuv")
    cfg = Config.from_dict(raw, tmp_path)
    assert [slot.key for slot in cfg.belt] == list("qwer")
    assert [slot.template for slot in cfg.belt] == [f"belt_{i}" for i in range(1, 5)]
    assert cfg.keys.battle_command == "1" and cfg.keys.weapon_swap == "x"


@pytest.mark.parametrize("key", ["2", "f11", "f12", "shift", "ctrl", "alt", "invalid", 1])
def test_invalid_duplicate_or_modifier_belt_keys_are_rejected(tmp_path, key):
    raw = config_data()
    raw["belt"][0]["key"] = key
    with pytest.raises(ValueError, match="belt"):
        Config.from_dict(raw, tmp_path)


def test_custom_belt_key_must_not_conflict_with_skill_key(tmp_path):
    raw = config_data()
    raw["belt"][0]["key"] = raw["keys"]["nova"]
    with pytest.raises(ValueError, match="belt keys must not conflict"):
        Config.from_dict(raw, tmp_path)


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("health_potion", 0.20, ["exit_health=0.25", "rejuv_health=0.5", "health_potion=0.2"]),
        ("mana_potion", 0.15, ["exit_mana=0.08", "rejuv_mana=0.3", "mana_potion=0.15"]),
        ("merc_health_potion", 0.30, ["merc_rejuv=0.35", "merc_health_potion=0.3"]),
        ("health_potion", 0.50, ["rejuv_health=0.5", "health_potion=0.5"]),
        ("mana_potion", 0.30, ["rejuv_mana=0.3", "mana_potion=0.3"]),
        ("merc_health_potion", 0.35, ["merc_rejuv=0.35", "merc_health_potion=0.35"]),
    ],
)
def test_threshold_errors_identify_fields_and_current_values(tmp_path, field, value, expected):
    raw = config_data()
    raw["protection"][field] = value
    with pytest.raises(ValueError) as error:
        Config.from_dict(raw, tmp_path)
    for detail in expected:
        assert detail in str(error.value)


def test_threshold_error_reports_all_invalid_groups_at_once(tmp_path):
    raw = config_data()
    raw["protection"].update(health_potion=0.2, mana_potion=0.15, merc_health_potion=0.3)
    with pytest.raises(ValueError) as error:
        Config.from_dict(raw, tmp_path)
    for field in ["health_potion=0.2", "mana_potion=0.15", "merc_health_potion=0.3"]:
        assert field in str(error.value)
