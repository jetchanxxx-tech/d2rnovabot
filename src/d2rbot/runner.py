from __future__ import annotations

import secrets
from dataclasses import asdict
from datetime import datetime

from .control import Control
from .model import MercenaryDied, RunResult, StopRequested, Unsafe
from .protection import Protection
from .state import StateStore
from .vision import write_image


class Runner:
    def __init__(self, ctl: Control, store: StateStore):
        self.ctl, self.store = ctl, store
        self.state = store.load()

    def event(self, event, **data):
        if self.ctl.event_sink:
            self.ctl.event_sink({"event": event, **data})

    def stage(self, name):
        self.event("stage", name=name, game=self.state.game_sequence)

    def _create_online_game(self):
        c, cfg = self.ctl, self.ctl.cfg
        self.stage("create_online_game")
        entry = c.wait_any(("online_lobby", "character_select"))
        if entry.has("character_select"):
            c.wait_for("online_character_selected")
            c.click("lobby_button", require="online_character_selected")
            c.wait_for("online_lobby")
        c.wait_for("online_selected")
        c.click("create_tab")
        c.wait_for("create_form")
        c.wait_for("online_selected")
        room = (
            cfg.game.room_prefix + secrets.token_hex(3) + f"{self.state.game_sequence % 4096:03x}"
        )
        password = "replay" if getattr(c.port, "replay", False) and not c.live else cfg.password()
        for template, value in [("room_name", room), ("room_password", password)]:
            c.click(template)
            c.key("a", modifiers=("ctrl",), require="create_form")
            c.text(value)
        c.click("difficulty_" + cfg.game.difficulty)
        c.wait_for("difficulty_" + cfg.game.difficulty + "_selected")
        c.wait_for("online_selected")
        privacy = c.observe()
        if privacy.has("friends_join_enabled") and privacy.has("friends_join_disabled"):
            raise Unsafe("ambiguous_friends_join_status")
        if privacy.has("friends_join_enabled"):
            c.click("friends_join_toggle", require="create_form")
        c.wait_for("friends_join_disabled")
        c.click("create_submit", require="friends_join_disabled")
        c.wait_for("in_game")
        # D2R may start a fresh game with the automap closed. The calibrated
        # location label is only visible with the map open; try Tab once, then
        # still require actual Act V evidence before taking any town route.
        if not c.observe().has("a5_town"):
            c.key("tab", require="in_game")
        c.wait_for("a5_town", stable=0.2)

    def _revive_mercenary(self):
        c = self.ctl
        self.stage("revive_mercenary")
        c.allow_dead_merc = True
        c.route("town_to_merc")
        c.wait_for("revive_option")
        c.click("revive_option")
        end = c.clock.now() + c.cfg.timing.stage_timeout
        alive_since = None
        while c.clock.now() <= end:
            frame = c.observe()
            if frame.has("revive_failed"):
                raise Unsafe("mercenary_revive_failed")
            if (
                frame.has("merc_alive")
                and not frame.has("merc_dead")
                and frame.merc_health is not None
                and frame.merc_health > 0
            ):
                alive_since = c.clock.now() if alive_since is None else alive_since
                if c.clock.now() - alive_since >= 0.3:
                    self.state.pending_merc_revive = False
                    self.store.save(self.state)
                    c.allow_dead_merc = False
                    self.event("mercenary_revived")
                    return
            else:
                alive_since = None
            c.sleep(c.cfg.timing.poll_seconds)
        raise Unsafe("mercenary_revive_not_confirmed")

    def _town_maintenance(self, *, revived):
        c = self.ctl
        cfg = c.cfg
        if not cfg.maintenance.enabled:
            return False
        from .maintenance import MaintenanceController

        service = MaintenanceController(c)
        self.stage("town_maintenance")
        c.route("merc_to_stash" if revived else "town_to_stash")
        c.wait_for("stash_open")
        c.click("shared_stash_tab", require="stash_open")
        service.deposit_surplus()
        if self.state.stash_due(cfg.maintenance.every_successful_runs):
            transferred = service.stack_items()
            self.state.last_stash_run = self.state.successful_runs
            self.store.save(self.state)
            self.event("stack_maintenance_verified", transferred=transferred)
        c.key("esc", require="stash_open")
        c.wait_absent("stash_open")
        if self.state.repair_due(cfg.maintenance.every_successful_runs):
            c.route("stash_to_repair")
            service.repair()
            self.state.last_repair_run = self.state.successful_runs
            self.store.save(self.state)
            self.event("repair_maintenance_verified")
            c.key("esc", require="repair_vendor_open")
            c.wait_absent("repair_vendor_open")
            c.route("repair_to_portal")
        else:
            c.route("stash_to_portal")
        return True

    def _prebuff(self):
        c = self.ctl
        self.stage("cta_energy_shield_thunder_storm")
        c.wait_for("main_hand")
        c.key(c.cfg.keys.weapon_swap, require="main_hand")
        c.wait_for("cta_hand")
        c.cast("battle_command", "skill_bc", "bc_applied")
        c.cast("battle_orders", "skill_bo", "bo_applied")
        c.key(c.cfg.keys.weapon_swap, require="cta_hand")
        # Do not select another skill before proving the switch back. Otherwise a
        # native sorceress skill on the CTA set could mask a failed weapon switch.
        c.wait_for("main_hand")
        c.cast("energy_shield", "skill_es", "energy_shield_active")
        c.cast("thunder_storm", "skill_thunder_storm", "thunder_storm_active")
        c.require_buffs = True

    def _combat(self):
        c = self.ctl
        self.stage("nova_combat")
        c.wait_for("pindle_alive")
        if c.cfg.casting.mode != "quick":
            c.key(c.cfg.keys.nova, require="pindle_alive")
        c.wait_for("skill_nova")
        end = c.clock.now() + c.cfg.timing.combat_timeout
        dead_since = None
        while c.clock.now() <= end:
            frame = c.observe()
            if frame.has("pindle_alive") and frame.has("pindle_dead"):
                raise Unsafe("ambiguous_boss_evidence")
            if frame.has("pindle_dead"):
                dead_since = c.clock.now() if dead_since is None else dead_since
                if c.clock.now() - dead_since >= 0.3:
                    return
            elif frame.has("pindle_alive"):
                dead_since = None
                if c.cfg.casting.mode == "quick":
                    c.cast_at(c.cfg.keys.nova, (640, 360), require="pindle_alive")
                else:
                    c.click_point((640, 360), button="right", require="pindle_alive")
                c.sleep(c.cfg.timing.cast_seconds)
            else:
                dead_since = None
            c.sleep(c.cfg.timing.poll_seconds)
        raise Unsafe("combat_unverified")

    def _loot(self):
        c = self.ctl
        if not c.cfg.loot.enabled:
            self.event("loot_skipped", reason="disabled")
            return 0
        self.stage("whitelist_loot")
        from .loot import LootController

        if c.profile.loot_ocr is not None:
            from .ocr import OfflineOCR

            spec = c.profile.loot_ocr
            return LootController(
                c, ocr=OfflineOCR(tessdata=spec.tessdata), catalog=spec.catalog, loot_roi=spec.roi
            ).run()
        return LootController(c).run()

    def _exit_game(self, *, emergency=False):
        c = self.ctl
        if not emergency:
            c.observe()  # Catch confirmed mercenary death before suppressing exit policy.
        self.stage("exit_game")
        c.require_buffs = False
        c.exiting = True
        try:
            frame = c.observe()
            if not frame.has("save_exit"):
                if not frame.has("in_game"):
                    return False
                c.key("esc", require="in_game")
            frame = c.wait_for("save_exit")
            if (
                not emergency
                and not self.state.pending_merc_revive
                and frame.has("merc_dead")
                and not frame.has("merc_alive")
            ):
                since = c.clock.now()
                while frame.has("merc_dead") and not frame.has("merc_alive"):
                    if c.clock.now() - since >= 0.3:
                        raise MercenaryDied("mercenary_death_during_exit")
                    c.clock.sleep(c.cfg.timing.poll_seconds)
                    frame = c.observe()
            c.click("save_exit")
            destination = c.wait_any(("online_lobby", "character_select"), stable=0.2)
            c.wait_for(
                "online_character_selected"
                if destination.has("character_select")
                else "online_selected"
            )
            return True
        finally:
            c.exiting = False

    def _failure_screenshot(self):
        last = self.ctl.last
        if last is None or last.image is None or not last.has("in_game") or last.has("create_form"):
            return
        path = (
            self.ctl.cfg.paths.logs
            / f"failure-{self.state.game_sequence}-{datetime.now():%Y%m%d-%H%M%S-%f}.png"
        )
        try:
            write_image(path, last.image)
        except OSError:
            self.event("screenshot_failed")

    def _best_effort_exit(self):
        try:
            return self._exit_game(emergency=True)
        except (Unsafe, StopRequested, MercenaryDied):
            return False

    def run(self, max_games=None):
        count = self.ctl.cfg.game.max_games if max_games is None else max_games
        if type(count) is not int or not 1 <= count <= self.ctl.cfg.game.max_games:
            raise ValueError("requested game count must be within configured budget")
        results = []
        try:
            with self.store.lock():
                self.state = self.store.load()
                for index in range(count):
                    self.state.game_sequence += 1
                    self.store.save(self.state)
                    self.ctl.policy = Protection(self.ctl.cfg)
                    self.ctl.allow_dead_merc = self.state.pending_merc_revive
                    self.ctl.require_buffs = False
                    kill_proven = False
                    picked = 0
                    try:
                        self._create_online_game()
                        revived = self.state.pending_merc_revive
                        if revived:
                            self._revive_mercenary()
                        self.stage("approach_portal")
                        if not self._town_maintenance(revived=revived):
                            self.ctl.route("merc_to_portal" if revived else "town_to_portal")
                        self.ctl.click("red_portal")
                        self.ctl.wait_for("pindle_entry")
                        self._prebuff()
                        self.ctl.route("entry_to_boss")
                        self._combat()
                        kill_proven = True
                        picked = self._loot()
                        exited = self._exit_game()
                        if not exited:
                            raise Unsafe("exit_not_confirmed")
                        self.state.successful_runs += 1
                        self.store.save(self.state)
                        result = RunResult(
                            self.state.game_sequence,
                            "kill_confirmed",
                            kill_confirmed=True,
                            exit_confirmed=True,
                            picked=picked,
                        )
                    except MercenaryDied:
                        self.state.pending_merc_revive = True
                        self.store.save(self.state)  # Durable BEFORE attempting any exit input.
                        self._failure_screenshot()
                        exited = self._best_effort_exit()
                        result = RunResult(
                            self.state.game_sequence,
                            "merc_dead",
                            "revive_next_game",
                            kill_confirmed=kill_proven,
                            exit_confirmed=exited,
                            picked=picked,
                        )
                    except StopRequested:
                        result = RunResult(
                            self.state.game_sequence,
                            "aborted",
                            "stop_requested",
                            kill_confirmed=kill_proven,
                            exit_confirmed=False,
                            picked=picked,
                        )
                    except Unsafe as error:
                        self._failure_screenshot()
                        exited = self._best_effort_exit()
                        reason = str(error)
                        result = RunResult(
                            self.state.game_sequence,
                            "combat_unverified" if reason == "combat_unverified" else "failed",
                            reason,
                            kill_confirmed=kill_proven,
                            exit_confirmed=exited,
                            picked=picked,
                        )
                    results.append(result)
                    self.event("game_result", **asdict(result))
                    if (
                        result.status not in {"kill_confirmed", "merc_dead"}
                        or not result.exit_confirmed
                    ):
                        break
                    if index + 1 < count:
                        self.stage("cooldown")
                        try:
                            self.ctl.sleep(self.ctl.cfg.game.cooldown_seconds)
                        except StopRequested:
                            self.event("run_stopped_between_games")
                            break
        finally:
            self.ctl.close()
        return results
