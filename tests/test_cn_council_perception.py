"""Local Council hover checks: real image logic, no live capture or game input."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'botty-cn/src/cn_council_combat.py'


def detector():
    assert MODULE.exists(), 'Council enemy perception is not implemented'
    spec = importlib.util.spec_from_file_location('council_combat_test', MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def frame():
    return np.zeros((720, 1280, 3), np.uint8)


def profile():
    return SimpleNamespace(visible=lambda name, image: name == 'in_game')


@pytest.mark.parametrize('filename,expected', [
    ('cal-pindle-boss-full-20261125.png', True),
    ('cal-pindle-minion-low-20261125.png', True),
    ('cal-pindle-no-title-20261125.png', False),
])
def test_generic_header_recognizes_existing_full_low_and_absent_enemy_bars(filename, expected):
    image = cv2.imread(str(ROOT / 'tests/fixtures/council' / filename))
    assert image is not None
    assert detector().enemy_bar_state(image) is expected


def test_normal_uncolored_monster_bar_is_detected_without_blue_green_sprites():
    image = frame()
    image[19:43, 602:678] = (0, 0, 100)
    assert detector().enemy_bar_state(image) is True


def test_red_effect_pixels_are_not_a_health_rectangle():
    image = frame()
    image[20:26, 625:650] = (0, 0, 180)
    assert detector().enemy_bar_state(image) is not True


def test_ambiguous_header_text_without_red_fill_is_unknown_not_clear():
    image = frame()
    cv2.putText(image, 'TARGET', (590, 37), cv2.FONT_HERSHEY_SIMPLEX, .5, (200, 200, 200), 1)
    assert detector().enemy_bar_state(image) is None


@pytest.mark.parametrize('image', [None, np.zeros((360, 640, 3), np.uint8),
                                  np.zeros((720, 1280, 3), np.float32)])
def test_invalid_capture_is_unknown(image):
    assert detector().enemy_bar_state(image) is None


def test_clear_requires_both_complete_local_sweeps_and_fresh_captures():
    mod = detector()
    capture, hover, pause = Mock(return_value=frame()), Mock(), Mock()
    assert mod.probe_enemies(profile(), capture, hover, pause) is False
    points = [point for sweep in mod.HOVER_SWEEPS for point in sweep]
    assert [c.args[0] for c in hover.call_args_list] == points + [(640, 360)]
    assert capture.call_count >= len(points)
    assert all(c.kwargs == {'force_new': True} for c in capture.call_args_list)
    assert len(mod.HOVER_SWEEPS) == 2
    assert pause.call_count >= len(points)


def test_enemy_found_during_sweep_stops_without_extra_movement():
    mod = detector()
    enemy = frame()
    enemy[19:43, 600:680] = (0, 0, 100)
    capture = Mock(side_effect=[frame(), enemy])
    hover = Mock()
    assert mod.probe_enemies(profile(), capture, hover, lambda _: None) is True
    assert hover.call_args_list[-1].args == ((640, 360),)
    assert capture.call_count == 2


@pytest.mark.parametrize('blocked', ['inventory_open', 'stash_open', 'character_dead', 'loading'])
def test_loading_panels_or_death_never_produce_clear(blocked):
    mod = detector()
    visible = lambda name, image: name == blocked or (name == 'in_game' and blocked != 'loading')
    assert mod.probe_enemies(SimpleNamespace(visible=visible), Mock(return_value=frame()),
                            Mock(), lambda _: None) is None


def test_capture_failure_restores_cursor_and_is_unknown_not_no_enemies():
    mod = detector()
    hover = Mock()
    capture = Mock(side_effect=[frame(), OSError('capture unavailable')])
    assert mod.probe_enemies(profile(), capture, hover, lambda _: None) is None
    assert hover.call_args_list[-1].args == ((640, 360),)


def test_interrupted_sweep_cannot_report_clear():
    mod = detector()
    hover = Mock(side_effect=[None, RuntimeError('input failed'), None])
    assert mod.probe_enemies(profile(), Mock(return_value=frame()), hover, lambda _: None) is None


def test_sweep_deadline_returns_unknown_not_partial_clear():
    mod = detector()
    mod.time = SimpleNamespace(monotonic=Mock(side_effect=[0, 10]))
    assert mod.probe_enemies(profile(), Mock(return_value=frame()), Mock(), lambda _: None) is None


def test_one_ambiguous_sample_prevents_clear_even_if_remaining_sweeps_are_empty():
    mod = detector()
    ambiguous = frame()
    cv2.putText(ambiguous, 'TARGET', (590, 37), cv2.FONT_HERSHEY_SIMPLEX, .5, (200, 200, 200), 1)
    frames = iter([ambiguous] + [frame()] * 29)
    assert mod.probe_enemies(profile(), lambda **_: next(frames), Mock(), lambda _: None) is None


def test_cursor_restore_failure_is_unknown_instead_of_skip_authorization():
    mod = detector()
    hover = Mock(side_effect=[None] * 30 + [OSError('cursor restore failed')])
    assert mod.probe_enemies(profile(), Mock(return_value=frame()), hover, lambda _: None) is None
