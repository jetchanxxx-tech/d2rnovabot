import numpy as np
import pytest

from d2rbot.inventory import Footprint, InventoryPolicy, LootKind, deposit_amount
from d2rbot.model import Unsafe
from d2rbot.state import PersistentState, StateStore


@pytest.mark.parametrize(
    "column,row,width,height,allowed",
    [
        (0, 0, 1, 1, True),
        (7, 3, 1, 1, True),
        (8, 0, 1, 1, False),
        (9, 3, 1, 1, False),
        (7, 0, 2, 2, False),
        (6, 0, 2, 4, True),
        (-1, 0, 1, 1, False),
        (0, 4, 1, 1, False),
        (0, 0, 0, 1, False),
        (0, 0, 1, 5, False),
    ],
)
def test_transfers_reject_locked_overlapping_and_out_of_grid_items(
    column, row, width, height, allowed
):
    policy = InventoryPolicy()
    assert policy.may_transfer(Footprint(column, row, width, height)) is allowed


@pytest.mark.parametrize(
    "kind,belt,space,want",
    [
        (LootKind.FULL_REJUV, 1, 0, True),
        (LootKind.FULL_REJUV, 0, 30, False),
        (LootKind.FULL_REJUV, None, 30, False),
        (LootKind.FLAWLESS_GEM, 0, 1, True),
        (LootKind.RUNE, 0, 1, True),
        (LootKind.RUNE, 1, 0, False),
        (LootKind.FLAWLESS_GEM, 1, None, False),
        (LootKind.GOLD, None, None, True),
        ("rejuvenation", 5, 30, False),
        ("perfect_gem", 5, 30, False),
        ("health_potion", 5, 30, False),
        ("equipment", 5, 30, False),
    ],
)
def test_pickup_whitelist_requires_proven_relevant_capacity(kind, belt, space, want):
    assert InventoryPolicy().may_pick(kind, belt_free=belt, inventory_free=space) is want


def test_invalid_capacity_is_not_treated_as_available_space():
    for free in [True, -1, 17, 0.5]:
        assert not InventoryPolicy().may_pick(LootKind.FULL_REJUV, belt_free=free, inventory_free=2)


@pytest.mark.parametrize(
    "gold,want", [(0, 0), (799999, 0), (800000, 0), (800001, 1), (900000, 100000)]
)
def test_gold_deposits_only_the_surplus_above_strict_threshold(gold, want):
    assert (
        deposit_amount(gold, shared_gold=100000, shared_capacity=2500000, shared_selected=True)
        == want
    )


@pytest.mark.parametrize(
    "values",
    [
        dict(on_hand=900000, shared_gold=0, shared_capacity=2500000, shared_selected=False),
        dict(on_hand=None, shared_gold=0, shared_capacity=2500000, shared_selected=True),
        dict(on_hand=900000, shared_gold=None, shared_capacity=2500000, shared_selected=True),
        dict(on_hand=900000, shared_gold=2499999, shared_capacity=2500000, shared_selected=True),
        dict(on_hand=True, shared_gold=0, shared_capacity=2500000, shared_selected=True),
    ],
)
def test_gold_transfer_refuses_private_unknown_or_insufficient_capacity(values):
    with pytest.raises(Unsafe):
        deposit_amount(**values)


def test_locked_inventory_guard_checks_each_cell_not_just_total_region():
    policy = InventoryPolicy(grid=(0, 0, 100, 40))
    before = np.zeros((40, 100, 3), dtype=np.uint8)
    unlocked = before.copy()
    unlocked[0:10, 0:10] = 255
    policy.verify_locked(before, unlocked)
    changed = before.copy()
    changed[0:10, 80:90] = 255
    with pytest.raises(Unsafe, match="locked_inventory_changed"):
        policy.verify_locked(before, changed)


def test_maintenance_is_based_on_confirmed_successes_and_survives_restart(tmp_path):
    store = StateStore(tmp_path / "state.json")
    state = PersistentState(game_sequence=30, successful_runs=19)
    assert not state.stash_due(20)
    state.successful_runs += 1
    assert state.stash_due(20) and state.repair_due(20)
    store.save(state)
    loaded = store.load()
    assert loaded.successful_runs == 20
    loaded.last_stash_run = 20
    store.save(loaded)
    resumed = store.load()
    assert not resumed.stash_due(20)
    assert resumed.repair_due(20)


def test_old_state_migrates_without_discarding_pending_mercenary_revive(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"pending_merc_revive":true,"game_sequence":21}', encoding="utf-8")
    state = StateStore(path).load()
    assert state.pending_merc_revive
    assert state.game_sequence == 21
    assert state.successful_runs == 0
    assert not state.stash_due(20)


def test_maintenance_checkpoint_cannot_be_ahead_of_confirmed_success_count(tmp_path):
    with pytest.raises(ValueError):
        StateStore(tmp_path / "state.json").save(
            PersistentState(successful_runs=19, last_stash_run=20)
        )
