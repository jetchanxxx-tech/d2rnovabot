"""Run the production deposit flow against a game-dialog scene, without input I/O."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from d2rbot.model import Unsafe

ROOT = Path(__file__).resolve().parents[1]


class DepositScene:
    def __init__(self, *, gold=900000, shared=100000, shared_available=True,
                 dialog_available=True, stuck_dialog=False):
        self.gold = gold
        self.shared = shared
        self.shared_available = shared_available
        self.dialog_available = dialog_available
        self.stuck_dialog = stuck_dialog
        self.page = 'rune_stash_selected'
        self.dialog = False
        self.stash_open = True
        self.events = []

    def select(self, page):
        self.events.append(page)
        if not self.stash_open or not self.shared_available:
            raise Unsafe('cn_ui_unproven:shared_stash_selected')
        self.page = page

    def click(self, name):
        assert self.page == 'shared_stash_selected' and self.stash_open
        self.events.append(name)
        if name == 'gold_deposit_button':
            self.dialog = self.dialog_available
        elif name == 'gold_deposit_confirm':
            assert self.dialog
            amount = min(self.gold, 10000000 - self.shared)
            self.gold -= amount
            self.shared += amount
            self.dialog = self.stuck_dialog
        else:
            raise AssertionError('Amount must not be edited: ' + name)

    def wait(self, name, *, present=True, **kwargs):
        visible = {'gold_deposit_dialog': self.dialog,
                   'shared_stash_selected': self.page == 'shared_stash_selected',
                   'stash_open': self.stash_open}[name]
        if visible != present:
            raise Unsafe('cn_ui_unproven:' + name)


def service_for(scene):
    source = ast.parse((ROOT / 'botty-cn/src/cn_maintenance.py').read_text('utf-8'))
    cls = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == 'CNMaintenance')
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef)
                and n.name in ('deposit_shared', 'run', '_require_a5')]
    forbidden = Mock(side_effect=AssertionError('Deposit must not use keyboard or amount OCR'))
    env = dict(Unsafe=Unsafe, Logger=Mock(), common=SimpleNamespace(close=lambda: None),
               keyboard=SimpleNamespace(write=forbidden, send=forbidden))
    exec(compile(ast.Module(body=[cls], type_ignores=[]), '<cn-gold-deposit>', 'exec'), env)
    service = env['CNMaintenance']()
    service._balances = service._number = forbidden
    service._wait, service._click, service._select_stash = scene.wait, scene.click, scene.select
    service._open_stash = lambda: setattr(scene, 'stash_open', True)
    service.profile = SimpleNamespace(policy=SimpleNamespace(capacity=32))
    service.inventory = lambda: (SimpleNamespace(free=32), scene.gold)
    service.ensure_merc = service.ensure_town_portals = lambda: None
    service.equipment = SimpleNamespace(pending=False)
    service.bot = SimpleNamespace(_curr_loc='a5_town_start', _char=SimpleNamespace(),
                                  _cn_state=SimpleNamespace(due=False))
    return service


@pytest.mark.parametrize('starting_page', ['rune_stash_selected', 'gem_stash_selected',
                                          'shared_stash_selected'])
def test_default_deposit_selects_shared_and_stores_all_gold_without_amount_ocr(starting_page):
    scene = DepositScene()
    scene.page = starting_page
    assert service_for(scene).deposit_shared() is True
    assert (scene.gold, scene.shared, scene.dialog) == (0, 1000000, False)
    assert scene.events == ['shared_stash_selected', 'gold_deposit_button', 'gold_deposit_confirm']


def test_client_handles_partial_capacity_without_entering_a_computed_amount():
    scene = DepositScene(shared=9995000)
    assert service_for(scene).deposit_shared() is True
    assert (scene.gold, scene.shared) == (895000, 10000000)


def test_missing_shared_page_never_clicks_personal_gold():
    scene = DepositScene(shared_available=False)
    with pytest.raises(Unsafe, match='shared_stash_selected'):
        service_for(scene).deposit_shared()
    assert (scene.gold, scene.shared) == (900000, 100000)
    assert scene.events == ['shared_stash_selected']


def test_missing_deposit_dialog_never_blindly_clicks_confirm():
    scene = DepositScene(dialog_available=False)
    with pytest.raises(Unsafe, match='gold_deposit_dialog'):
        service_for(scene).deposit_shared()
    assert 'gold_deposit_confirm' not in scene.events
    assert (scene.gold, scene.shared) == (900000, 100000)


def test_unclosed_dialog_is_still_an_interface_failure():
    scene = DepositScene(stuck_dialog=True)
    with pytest.raises(Unsafe, match='gold_deposit_dialog'):
        service_for(scene).deposit_shared()
    assert scene.dialog


@pytest.mark.parametrize('gold,remaining,shared', [
    (799999, 799999, 100000), (800000, 800000, 100000), (800001, 0, 900001),
])
def test_maintenance_only_triggers_above_eight_hundred_thousand(gold, remaining, shared):
    scene = DepositScene(gold=gold)
    service_for(scene).run()
    assert (scene.gold, scene.shared) == (remaining, shared)
    assert scene.events.count('shared_stash_selected') == (1 if gold > 800000 else 0)


def test_maintenance_never_deposits_before_arriving_in_a5():
    scene = DepositScene()
    service = service_for(scene)
    service.bot._curr_loc = 'a3_town_start'
    with pytest.raises(Unsafe, match='cn_maintenance_requires_a5'):
        service.run()
    assert scene.events == []
