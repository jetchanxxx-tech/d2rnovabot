from dataclasses import replace

import cv2
import numpy as np
import pytest

from d2rbot.config import Config, MeterSpec, Profile, TemplateSpec
from d2rbot.model import Evidence, MercenaryDied, Observation, Unsafe, WindowInfo
from d2rbot.protection import Protection
from d2rbot.vision import Vision, read_meter
from tests.test_config_state import config_data


def obs(now=0, hp=1, mp=1, merc=1, *extra):
    names = [
        "in_game",
        "merc_alive",
        "energy_shield_active",
        "thunder_storm_active",
        "belt_1",
        "belt_2",
        "belt_3",
        "belt_4",
        *extra,
    ]
    return Observation(
        now,
        WindowInfo(1, 2, "D2R.exe", True, False, (100, 100, 1280, 720)),
        {name: Evidence(1, (10, 10)) for name in names},
        hp,
        mp,
        merc,
    )


def meter():
    return MeterSpec((0, 0, 10, 10), (0, 0, 180), (20, 20, 255), (0, 0, 0), (20, 20, 20))


@pytest.mark.parametrize("rows,expected", [(10, 1), (5, 0.5), (0, 0)])
def test_meter_fill_empty_and_partial(rows, expected):
    img = np.zeros((10, 10, 3), np.uint8)
    img[:rows] = (0, 0, 220)
    assert read_meter(img, meter()) == pytest.approx(expected)


def test_occluded_or_invalid_meter_is_unknown_not_full():
    image = np.full((10, 10, 3), 200, np.uint8)
    assert read_meter(image, meter()) is None
    assert read_meter(image[:2], meter()) is None


def test_mercenary_mana_is_explicitly_unsupported():
    assert obs().merc_mana is None


def test_template_search_returns_client_coordinates_and_rejects_duplicates(tmp_path):
    rng = np.random.default_rng(42)
    template = rng.integers(0, 255, (12, 15, 3), dtype=np.uint8)
    path = tmp_path / "test.png"
    cv2.imwrite(str(path), template)
    profile = Profile(True, {"anchor": TemplateSpec(path, (100, 40, 80, 50), 0.95)}, {}, {})
    vision = Vision(profile)
    image = np.zeros((720, 1280, 3), np.uint8)
    image[50:62, 120:135] = template
    result = vision.inspect(image, 1, obs().window)
    assert result.evidence["anchor"].point == (127, 56)
    image[70:82, 155:170] = template
    assert not vision.inspect(image, 2, obs().window).has("anchor")


def test_flat_template_is_rejected(tmp_path):
    path = tmp_path / "flat.png"
    cv2.imwrite(str(path), np.ones((10, 10, 3), np.uint8) * 100)
    with pytest.raises(ValueError, match="flat"):
        Vision(Profile(True, {"flat": TemplateSpec(path, (0, 0, 100, 100), 0.95)}, {}, {}))


def test_player_health_and_mana_use_matching_visible_belt_slots(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    action = policy.decide(obs(hp=0.7), 0)[0]
    assert (action.value, action.modifiers) == ("1", ())
    action = policy.decide(obs(now=2, mp=0.5), 2)[0]
    assert (action.value, action.modifiers) == ("2", ())


def test_low_resources_prioritize_player_rejuvenation(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    action = policy.decide(obs(hp=0.4, mp=0.2, merc=0.1), 0)[0]
    assert action.value in {"3", "4"} and not action.modifiers


def test_mercenary_healing_uses_shift_and_never_a_mana_potion(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    action = policy.decide(obs(merc=0.6), 0)[0]
    assert action.value == "1" and action.modifiers == ("shift",)
    action = policy.decide(obs(now=2, merc=0.2), 2)[0]
    assert action.value in {"3", "4"} and action.modifiers == ("shift",)


def test_empty_belt_is_not_treated_as_stocked(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    frame = obs(hp=0.6)
    for slot in ["belt_1", "belt_3", "belt_4"]:
        frame.evidence.pop(slot)
    with pytest.raises(Unsafe, match="potions_unavailable"):
        policy.decide(frame, 0)


def test_same_slot_is_not_spammed_during_cooldown(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    assert policy.decide(obs(hp=0.7), 0)
    assert policy.decide(obs(now=0.1, hp=0.7), 0.1) == []


@pytest.mark.parametrize("field", ["health", "mana", "merc_health"])
def test_unreadable_vitals_do_not_default_to_safe(tmp_path, field):
    frame = replace(obs(), **{field: None})
    with pytest.raises(Unsafe, match="unknown"):
        Protection(Config.from_dict(config_data(), tmp_path)).decide(frame, 0)


@pytest.mark.parametrize("hp,mp", [(0.2, 1), (1, 0.05)])
def test_critical_resources_abort_instead_of_attacking(tmp_path, hp, mp):
    with pytest.raises(Unsafe, match="critical"):
        Protection(Config.from_dict(config_data(), tmp_path)).decide(obs(hp=hp, mp=mp), 0)


def test_sustained_low_mana_aborts_even_if_potions_remain(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    policy.decide(obs(mp=0.5), 0)
    with pytest.raises(Unsafe, match="not_recovering"):
        policy.decide(obs(now=5, mp=0.5), 5)


def test_merc_death_requires_repeated_explicit_evidence_and_not_missing_portrait(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    frame = obs()
    frame.evidence.pop("merc_alive")
    with pytest.raises(Unsafe, match="mercenary_state_unknown"):
        policy.decide(frame, 0)
    frame.evidence["merc_dead"] = Evidence(1, (0, 0))
    assert policy.decide(frame, 0)[0].kind == "hold"
    with pytest.raises(MercenaryDied):
        policy.decide(replace(frame, timestamp=0.4), 0.4)
    assert policy.decide(frame, 0.5, allow_dead_merc=True) == []


def test_contradictory_mercenary_evidence_is_unsafe(tmp_path):
    frame = obs(0, 1, 1, 1, "merc_dead")
    with pytest.raises(Unsafe, match="ambiguous"):
        Protection(Config.from_dict(config_data(), tmp_path)).decide(frame, 0)


def test_buffs_must_remain_visible_during_combat(tmp_path):
    frame = obs()
    frame.evidence.pop("energy_shield_active")
    with pytest.raises(Unsafe, match="buff_lost"):
        Protection(Config.from_dict(config_data(), tmp_path)).decide(frame, 0, require_buffs=True)


def test_simultaneous_needs_do_not_starve_mana_during_health_cooldown(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    assert policy.decide(obs(hp=0.7, mp=0.5), 0)[0].value == "1"
    next_action = policy.decide(obs(now=0.1, hp=0.7, mp=0.5), 0.1)[0]
    assert next_action.value == "2"


def test_critically_hurt_merc_gets_rejuv_before_noncritical_player_health(tmp_path):
    policy = Protection(Config.from_dict(config_data(), tmp_path))
    action = policy.decide(obs(hp=0.7, merc=0.2), 0)[0]
    assert action.modifiers == ("shift",) and action.value in {"3", "4"}


@pytest.mark.parametrize(
    "hp,mp,merc,modifiers",
    [(0.7, 1, 1, ()), (1, 0.5, 1, ()), (1, 1, 0.6, ("shift",)), (1, 1, 0.2, ("shift",))],
)
def test_custom_full_rejuvenation_belt_uses_configured_keys_and_merc_modifier(
    tmp_path, hp, mp, merc, modifiers
):
    raw = config_data()
    raw["keys"]["weapon_swap"] = "x"
    for slot, key in zip(raw["belt"], "qwer", strict=True):
        slot.update(key=key, kind="rejuv")
    policy = Protection(Config.from_dict(raw, tmp_path))
    action = policy.decide(obs(hp=hp, mp=mp, merc=merc), 0)[0]
    assert (action.value, action.modifiers) == ("q", modifiers)
