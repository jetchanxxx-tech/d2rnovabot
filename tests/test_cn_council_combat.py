"""Exercise Council combat with controlled perception, navigation and key timing."""
import ast
import configparser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def actor(states, *, nodes=(True, True), first=5, maximum=5):
    source = ast.parse((ROOT / 'botty-cn/src/char/sorceress/cn_nova_sorc.py').read_text('utf-8'))
    cls = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == 'CNNovaSorc')
    cls.bases = []
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'kill_council']
    settings = SimpleNamespace(char={'atk_len_trav': 14}, cn={
        'council_landing_dist': 120, 'council_first_cast_s': first,
        'council_second_cast_max_s': maximum})
    env = dict(Config=lambda: settings, cv2=SimpleNamespace(imwrite=lambda *_: None),
               grab=lambda **_: object(), Logger=Mock())
    exec(compile(ast.Module(body=[cls], type_ignores=[]), '<council-combat>', 'exec'), env)
    char = env['CNNovaSorc']()
    events = []
    moves = iter(nodes)
    readings = iter(states)

    def move(path, _actor, **kw):
        assert kw['force_tp'] and kw['max_node_moves'] == 3
        assert kw['reached_node_dist'] == 120 and kw['threshold'] >= .9
        events.append(('tp', path[0]))
        return next(moves)

    def probe():
        state = next(readings)
        events.append(('probe', state))
        return state

    char._pather = SimpleNamespace(traverse_nodes=move)
    char._nova = lambda seconds: events.append(('nova', seconds))
    char._council_enemies = probe
    return char, events


def test_clear_second_point_skips_casting_but_visits_both_landings():
    char, events = actor([False])
    assert char.kill_council() is True
    assert events == [('tp', 227), ('nova', 5), ('tp', 230), ('probe', False)]


def test_second_point_stops_after_two_chunks_when_visible_targets_disappear():
    char, events = actor([True, True, False])
    assert char.kill_council() is True
    assert [e[1] for e in events if e[0] == 'nova'] == [5, 1, 1]
    assert [e for e in events if e[0] == 'tp'] == [('tp', 227), ('tp', 230)]


@pytest.mark.parametrize('state', [True, None])
def test_alive_or_unknown_second_point_never_casts_more_than_five_seconds(state):
    char, events = actor([state] * 5)
    assert char.kill_council() is True
    casts = [e[1] for e in events if e[0] == 'nova']
    assert casts[0] == 5 and sum(casts[1:]) == 5
    assert all(0 < seconds <= 1 for seconds in casts[1:])


def test_unknown_does_not_count_as_clear_but_later_clear_can_end_combat():
    char, events = actor([None, False])
    assert char.kill_council() is True
    assert [e[1] for e in events if e[0] == 'nova'] == [5, 1]


@pytest.mark.parametrize('nodes,casts', [((False,), []), ((True, False), [5])])
def test_failed_landing_never_attacks_or_probes_that_point(nodes, casts):
    char, events = actor([], nodes=nodes)
    assert char.kill_council() is False
    assert [e[1] for e in events if e[0] == 'nova'] == casts
    assert not any(e[0] == 'probe' for e in events)


def test_fractional_remaining_budget_is_not_rounded_into_an_extra_second():
    char, events = actor([True] * 3, maximum=2.25)
    assert char.kill_council() is True
    assert [e[1] for e in events if e[0] == 'nova'] == [5, 1, 1, .25]


def load_cn(values):
    """Execute the real config parsing/validation block without global services."""
    tree = ast.parse((ROOT / 'botty-cn/src/config.py').read_text('utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Config')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'load_data')
    start = next(i for i, n in enumerate(method.body)
                 if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'cn' for t in n.targets))
    end = next(i for i, n in enumerate(method.body)
               if isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == 'general' for t in n.targets))
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_dict({'cn': values})
    instance = SimpleNamespace(configs={'custom': {'parser': parser}})
    exec(compile(ast.Module(body=method.body[start:end], type_ignores=[]), '<cn-config>', 'exec'), {'self': instance})
    return instance.cn


def test_combat_configuration_defaults_and_fractional_overrides():
    cn = load_cn({})
    assert cn['council_first_cast_s'] == 5 and cn['council_second_cast_max_s'] == 5
    cn = load_cn({'council_first_cast_s': '6', 'council_second_cast_max_s': '2.25'})
    assert cn['council_first_cast_s'] == 6 and cn['council_second_cast_max_s'] == 2.25


@pytest.mark.parametrize('key', ['council_first_cast_s', 'council_second_cast_max_s'])
@pytest.mark.parametrize('value', ['0', '-1', 'nan', 'inf', '31'])
def test_invalid_cast_budget_is_rejected_instead_of_hanging_or_skipping(key, value):
    with pytest.raises(ValueError, match=key):
        load_cn({key: value})
