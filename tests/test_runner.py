from dataclasses import replace

from d2rbot.config import Config, Profile, RouteStep
from d2rbot.control import Control
from d2rbot.model import Evidence
from d2rbot.runner import Runner
from d2rbot.state import StateStore
from tests.test_config_state import config_data
from tests.test_control import FakeClock, FakePort
from tests.test_vision_protection import obs


class GamePort(FakePort):
    """Synthetic game model: no Windows imports, captures or actual input."""

    replay = True

    def __init__(
        self,
        clock,
        *,
        merc_dies=False,
        revive_fails=False,
        online=True,
        kill_proof=True,
        switch_back=True,
    ):
        super().__init__(clock)
        self.phase = "lobby"
        self.online = online
        self.game = 0
        self.dead = False
        self.cta = False
        self.skill = "nova"
        self.buffs = set()
        self.boss_dead = False
        self.merc_dies, self.revive_fails = merc_dies, revive_fails
        self.kill_proof, self.switch_back = kill_proof, switch_back
        self.revived = False
        self.trace = []
        self.refresh()

    def refresh(self):
        names = set()
        if self.phase == "lobby":
            names.update(["online_lobby", "create_tab"])
        if self.phase in {"lobby", "create"} and self.online:
            names.add("online_selected")
        if self.phase == "create":
            names.update(
                [
                    "create_form",
                    "friends_join_disabled",
                    "room_name",
                    "room_password",
                    "create_submit",
                    "difficulty_hell",
                    "difficulty_hell_selected",
                ]
            )
        if self.phase not in {"lobby", "create"}:
            names.update(
                [
                    "in_game",
                    "belt_1",
                    "belt_2",
                    "belt_3",
                    "belt_4",
                    "merc_dead" if self.dead else "merc_alive",
                ]
            )
            names.update(self.buffs)
            names.add("cta_hand" if self.cta else "main_hand")
            names.add(
                "skill_"
                + {"battle_command": "bc", "battle_orders": "bo", "energy_shield": "es"}.get(
                    self.skill, self.skill
                )
            )
            if self.phase in {"town", "npc"}:
                names.update(["a5_town", "red_portal", "npc_revive"])
            if self.phase == "npc":
                names.add("revive_option")
                if self.revive_fails:
                    names.add("revive_failed")
            if self.phase == "entry":
                names.add("pindle_entry")
            if self.phase == "boss":
                if self.boss_dead:
                    if self.kill_proof:
                        names.add("pindle_dead")
                else:
                    names.add("pindle_alive")
            if self.phase == "exit":
                names.add("save_exit")
        base = obs(self.clock.now(), 1, 1, None if self.dead else 1)
        # Distinct positions let the synthetic model identify template clicks.
        order = [
            "create_tab",
            "room_name",
            "room_password",
            "create_submit",
            "difficulty_hell",
            "red_portal",
            "npc_revive",
            "revive_option",
            "save_exit",
        ]
        evidence = {
            n: Evidence(1, ((order.index(n) + 1) * 30, 100) if n in order else (100, 100))
            for n in names
        }
        self.frame = replace(base, evidence=evidence)

    def send(self, action):
        self.actions.append(action)
        self.trace.append((self.game, self.phase, action.kind, action.value, action.point))
        if action.kind == "key":
            skill_keys = {
                "f2": "nova",
                "f4": "energy_shield",
                "f5": "thunder_storm",
                "f6": "battle_command",
                "f7": "battle_orders",
            }
            if action.value in skill_keys:
                self.skill = skill_keys[action.value]
            if action.value == "w":
                if not self.cta:
                    self.cta = True
                elif self.switch_back:
                    self.cta = False
                    self.skill = "nova"
            if action.value == "esc":
                if self.phase == "npc" and not self.dead:
                    self.phase = "town"
                elif self.phase not in {"lobby", "create"}:
                    self.phase = "exit"
        elif action.kind == "click" and action.value == "left":
            targets = {
                "create_tab": (30, 100),
                "room_name": (60, 100),
                "room_password": (90, 100),
                "create_submit": (120, 100),
                "difficulty_hell": (150, 100),
                "red_portal": (180, 100),
                "npc_revive": (210, 100),
                "revive_option": (240, 100),
                "save_exit": (270, 100),
            }
            target = next((k for k, point in targets.items() if point == action.point), None)
            if target == "create_tab":
                self.phase = "create"
            elif target == "create_submit":
                self.phase = "town"
                self.game += 1
                self.buffs.clear()
                self.boss_dead = False
            elif target == "red_portal":
                self.phase = "entry"
            elif target == "npc_revive":
                self.phase = "npc"
            elif target == "revive_option" and not self.revive_fails:
                self.dead = False
                self.revived = True
            elif target == "save_exit":
                self.phase = "lobby"
            elif action.point == (700, 300):
                self.phase = "boss"
        elif action.kind == "click" and action.value == "right":
            buff = {
                "battle_command": "bc_applied",
                "battle_orders": "bo_applied",
                "energy_shield": "energy_shield_active",
                "thunder_storm": "thunder_storm_active",
            }.get(self.skill)
            if buff:
                self.buffs.add(buff)
            elif self.skill == "nova" and self.phase == "boss":
                if self.merc_dies and self.game == 1:
                    self.dead = True
                else:
                    self.boss_dead = True
        self.refresh()


def setup(tmp_path, monkeypatch, **options):
    monkeypatch.setenv("D2RBOT_GAME_PASSWORD", "private123")
    cfg = Config.from_dict(config_data(), tmp_path)
    profile = Profile(
        True,
        {},
        {},
        {
            "town_to_portal": (RouteStep("wait", "red_portal"),),
            "entry_to_boss": (RouteStep("click", "pindle_alive", point=(700, 300)),),
            "town_to_merc": (RouteStep("click", "revive_option", template="npc_revive"),),
            "merc_to_portal": (RouteStep("key", "red_portal", key="esc"),),
        },
    )
    clock = FakeClock()
    port = GamePort(clock, **options)
    ctl = Control(cfg, profile, port, clock)
    store = StateStore(cfg.paths.state)
    return Runner(ctl, store), port, store


def test_online_full_game_buff_order_and_confirmed_kill(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch)
    results = runner.run(1)
    assert len(results) == 1
    assert results[0].status == "kill_confirmed" and results[0].exit_confirmed
    keys = [a.value for a in port.actions if a.kind == "key"]
    assert (
        keys.index("f6") < keys.index("f7") < keys.index("f4") < keys.index("f5") < keys.index("f2")
    )
    assert keys.count("w") == 2
    assert not store.load().pending_merc_revive
    assert not any("private123" in str(e) for e in runner.ctl.events)


def test_offline_or_unconfirmed_online_never_creates_game(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch, online=False)
    result = runner.run(1)[0]
    assert result.status == "failed"
    assert not port.actions


def test_switch_back_failure_prevents_energy_shield_and_attacks(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch, switch_back=False)
    result = runner.run(1)[0]
    assert result.status == "failed"
    assert not any(a.kind == "key" and a.value in {"f4", "f5", "f2"} for a in port.actions)


def test_attack_time_is_not_kill_proof(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch, kill_proof=False)
    result = runner.run(1)[0]
    assert not result.kill_confirmed
    assert result.status == "combat_unverified"
    assert port.game == 1


def test_mercenary_death_persisted_before_exit_and_revived_next_game(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch, merc_dies=True)
    seen_pending_at_exit = []
    original_send = port.send

    def send(action):
        if action.kind == "key" and action.value == "esc" and port.dead:
            seen_pending_at_exit.append(store.load().pending_merc_revive)
        original_send(action)

    port.send = send
    results = runner.run(2)
    assert [r.status for r in results] == ["merc_dead", "kill_confirmed"]
    assert seen_pending_at_exit == [True]
    assert port.revived and not store.load().pending_merc_revive
    revive_click = next(i for i, t in enumerate(port.trace) if t[0] == 2 and t[4] == (240, 100))
    cta_click = next(i for i, t in enumerate(port.trace) if t[0] == 2 and t[3] == "w")
    assert revive_click < cta_click


def test_last_game_death_leaves_pending_flag_for_next_program_run(tmp_path, monkeypatch):
    runner, _, store = setup(tmp_path, monkeypatch, merc_dies=True)
    assert runner.run(1)[0].status == "merc_dead"
    assert store.load().pending_merc_revive
    next_runner, next_port, _ = setup(tmp_path, monkeypatch)
    next_port.dead = True
    next_port.refresh()
    assert next_runner.run(1)[0].status == "kill_confirmed"
    assert next_port.revived and not store.load().pending_merc_revive


def test_failed_revive_keeps_flag_exits_and_does_not_attack(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch, merc_dies=True, revive_fails=True)
    results = runner.run(3)
    assert [r.status for r in results] == ["merc_dead", "failed"]
    assert store.load().pending_merc_revive
    assert port.game == 2 and port.phase == "lobby"
    assert not any(t[0] == 2 and t[3] in {"w", "f2"} for t in port.trace)


def test_replay_runner_needs_no_real_password(tmp_path, monkeypatch):
    runner, _, _ = setup(tmp_path, monkeypatch)
    monkeypatch.delenv("D2RBOT_GAME_PASSWORD")
    assert runner.run(1)[0].kill_confirmed


def test_confirmed_kill_is_not_erased_when_exit_fails(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    original = port.send

    def fail_exit(action):
        if action.kind == "click" and action.point == (270, 100):
            port.actions.append(action)
            return
        original(action)

    port.send = fail_exit
    result = runner.run(2)[0]
    assert result.status == "failed" and result.kill_confirmed
    assert not result.exit_confirmed and port.game == 1


def test_sensitive_menu_frames_are_not_written_as_failure_screenshots(tmp_path, monkeypatch):
    import numpy as np

    import d2rbot.runner as module

    runner, port, _ = setup(tmp_path, monkeypatch)
    port.phase = "create"
    port.refresh()
    runner.ctl.last = replace(port.frame, image=np.zeros((720, 1280, 3), np.uint8))
    writes = []
    monkeypatch.setattr(module, "write_image", lambda *args: writes.append(args))
    runner._failure_screenshot()
    assert not writes


def test_death_at_exit_is_recorded_for_immediate_next_game(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch)
    original_exit = runner._exit_game
    fired = False

    def die_just_before_exit(*args, **kwargs):
        nonlocal fired
        if not fired:
            fired = True
            port.dead = True
            port.refresh()
        return original_exit(*args, **kwargs)

    runner._exit_game = die_just_before_exit
    results = runner.run(2)
    assert results[0].kill_confirmed and results[0].status == "merc_dead"
    assert results[1].kill_confirmed and port.revived
    assert not store.load().pending_merc_revive


def test_stop_during_cooldown_returns_previous_result_without_new_game(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    original_sleep = runner.ctl.sleep

    def stop_on_cooldown(seconds):
        if seconds == runner.ctl.cfg.game.cooldown_seconds:
            port.signal = "stop"
        return original_sleep(seconds)

    runner.ctl.sleep = stop_on_cooldown
    result = runner.run(2)
    assert len(result) == 1 and result[0].kill_confirmed
    assert port.game == 1 and port.releases


def test_merc_death_while_exit_menu_opens_does_not_waste_the_next_game(tmp_path, monkeypatch):
    runner, port, store = setup(tmp_path, monkeypatch)
    original = port.send
    fired = False

    def die_on_exit_menu(action):
        nonlocal fired
        original(action)
        if not fired and action.kind == "key" and action.value == "esc" and port.phase == "exit":
            fired = True
            port.dead = True
            port.refresh()

    port.send = die_on_exit_menu
    results = runner.run(2)
    assert results[1].kill_confirmed and port.revived
    assert not store.load().pending_merc_revive


def test_new_game_expands_automap_once_when_town_label_is_not_visible(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    original_refresh = port.refresh
    original_send = port.send
    port.map_visible = False

    def refresh():
        original_refresh()
        if not port.map_visible:
            port.frame.evidence.pop("a5_town", None)

    def send(action):
        if action.kind == "key" and action.value == "tab":
            port.map_visible = not port.map_visible
        original_send(action)

    port.refresh = refresh
    port.send = send
    port.refresh()
    runner._create_online_game()
    assert port.map_visible
    assert [a.value for a in port.actions if a.kind == "key"].count("tab") == 1


def test_new_game_does_not_toggle_visible_town_map(tmp_path, monkeypatch):
    runner, port, _ = setup(tmp_path, monkeypatch)
    runner._create_online_game()
    assert not any(a.kind == "key" and a.value == "tab" for a in port.actions)
