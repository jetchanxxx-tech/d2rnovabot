"""CN casting semantics; KP stays upstream, Council uses bounded fixed regions."""

import time

import keyboard
import cv2
from logger import Logger
from inventory import personal
from health_manager import get_panel_check_paused, set_panel_check_paused
from char.sorceress.nova_sorc import NovaSorc
from cn_support import CNProfile
from cn_council_combat import probe_enemies
from config import Config
from screen import grab, convert_screen_to_monitor
from utils.custom_mouse import mouse
from utils.misc import wait
from ui_manager import ScreenObjects, detect_screen_object, wait_until_visible
from item import consumables


class CNNovaSorc(NovaSorc):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cn_profile = CNProfile()
        self._cn_in_town = True

    def pre_move(self):
        if not Config().cn["quick_cast"]:
            return super().pre_move()
        # Selecting a quick-cast hotkey casts immediately at the previous cursor.

    def select_tp(self):
        if Config().cn["quick_cast"]:
            return bool(Config().char["teleport"])
        return super().select_tp()

    def move(self, pos_monitor, force_tp=False, force_move=False):
        if not Config().cn["quick_cast"]:
            return super().move(pos_monitor, force_tp=force_tp, force_move=force_move)
        if self._cn_in_town and not force_tp:
            # Reuse original walking geometry, without an unverified force-move key.
            return self.walk(pos_monitor, force_move=False)
        mouse.move(*pos_monitor, randomize=3)
        wait(0.02)
        pressed_at = time.monotonic()
        try:
            keyboard.press(Config().char["teleport"])
            wait(0.04)
        finally:
            keyboard.release(Config().char["teleport"])
        delay = self._cast_duration + 0.02 - (time.monotonic() - pressed_at)
        if delay > 0:
            wait(delay)

    def tp_town(self):
        if not Config().cn["quick_cast"]:
            return super().tp_town()
        hotkey = Config().char["town_portal"]
        if not hotkey:
            return False
        from town.a3 import cn_portal_arrived
        # Quick cast does not select the right-hand TP icon. Reuse upstream's
        # portal object and loading evidence, not its select-skill precheck.
        mouse.move(*convert_screen_to_monitor((640, 360)), randomize=0)
        self._cast_cn(hotkey)
        consumables.increment_need("tp", 1)
        wait(.5)
        cv2.imwrite("log/screenshots/info/cn-town-portal-created.png", grab(force_new=True))
        deadline = time.monotonic() + 8
        consecutive = 0
        click_count = 0
        while time.monotonic() < deadline:
            # Fast loads can finish between samples. Destination evidence must
            # stop the clicks, otherwise the town-side portal sends us back.
            consecutive = consecutive + 1 if cn_portal_arrived(grab(force_new=True)) else 0
            if consecutive:
                if consecutive >= 2:
                    Logger.info("CN town portal: A3 arrival verified in two strict scene frames")
                    return True
                wait(.15)
                continue
            match = detect_screen_object(ScreenObjects.TownPortal)
            if match.valid:
                x, y = match.center_monitor
                Logger.debug(f"CN town portal click: {(x, y + 30)}")
                mouse.move(x, y + 30, randomize=3)
                mouse.click(button="left")
                loading = wait_until_visible(ScreenObjects.Loading, timeout=2).valid
                click_count += 1
                cv2.imwrite(f"log/screenshots/info/cn-town-portal-after-click-{click_count}.png", grab(force_new=True))
                if loading:
                    return True
            wait(.15)
        cv2.imwrite("log/screenshots/info/cn-town-portal-unverified.png", grab())
        return False

    def _cast_cn(self, hotkey):
        if not hotkey:
            raise RuntimeError("cn_skill_hotkey_missing")
        keyboard.press(hotkey)
        try:
            wait(0.08)
        finally:
            keyboard.release(hotkey)
        wait(max(0.55, self._cast_duration + 0.16))

    def _current_hand(self):
        image = grab()
        # Read actual highlighted weapon bank I/II, never the skill bar.
        if self._cn_profile.visible("weapon_set_2", image):
            return "cta_hand"
        if self._cn_profile.visible("weapon_set_1", image):
            return "main_hand"
        return None

    def _hand(self, wanted):
        previous_panel_guard = get_panel_check_paused()
        set_panel_check_paused(True)
        try:
            if personal.open() is None:
                raise RuntimeError("cn_hand_inventory_open_failed")
            return self._select_hand(wanted)
        finally:
            try:
                if personal.close() is None:
                    raise RuntimeError("cn_hand_inventory_close_failed")
            finally:
                set_panel_check_paused(previous_panel_guard)

    def _select_hand(self, wanted):
        current = self._current_hand()
        if current == wanted:
            return
        if current is None:
            raise RuntimeError("weapon_hand_unproven")
        for attempt in range(2):
            Logger.debug(f"CN weapon state {current}; switching to {wanted}, attempt {attempt + 1}")
            keyboard.press(Config().char["weapon_switch"])
            wait(0.1)
            keyboard.release(Config().char["weapon_switch"])
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline:
                wait(0.12)
                current = self._current_hand()
                if current == wanted:
                    wait(0.4)
                    return
            if current is None:
                break
        cv2.imwrite("log/screenshots/info/cn-hand-failed.png", grab())
        raise RuntimeError("weapon_switch_unverified")

    def pre_buff(self):
        if not Config().cn["quick_cast"]:
            return super().pre_buff()
        if not self._cn_in_town:
            wait(1.0)
        if Config().char["cta_available"]:
            self._hand("cta_hand")
            try:
                self._cast_cn(Config().char["battle_command"])
                self._cast_cn(Config().char["battle_orders"])
            finally:
                self._hand("main_hand")
        cv2.imwrite("log/screenshots/info/cn-latest-bo.png", grab())
        for name in ("energy_shield", "thunder_storm"):
            if self._skill_hotkeys[name]:
                self._cast_cn(self._skill_hotkeys[name])
        cv2.imwrite("log/screenshots/info/cn-latest-buffs.png", grab())
        if self._skill_hotkeys["energy_shield"]:
            self._wait_energy_shield()

    def _wait_energy_shield(self):
        deadline = time.monotonic() + 2.5
        consecutive = 0
        while time.monotonic() < deadline:
            image = grab()
            matched = any(self._cn_profile.visible(name, image) for name in (
                "energy_shield_active", "energy_shield_outdoors", "energy_shield_portal"))
            consecutive = consecutive + 1 if matched else 0
            if consecutive >= 2:
                return
            wait(0.12)
        cv2.imwrite("log/screenshots/info/cn-es-unverified.png", grab())
        raise RuntimeError("energy_shield_unverified")

    def _nova(self, time_in_s):
        if not Config().cn["quick_cast"]:
            return super()._nova(time_in_s)
        if not self._skill_hotkeys["nova"]:
            raise ValueError("You did not set nova hotkey!")
        # Inherit NovaSorc.kill_pindle: fixed landing -> static -> nova.
        # No hover/target lock, HUD polling or PNG encoding may delay casting.
        started = time.monotonic()
        deadline = started + time_in_s
        interval = max(0.12, self._cast_duration)
        hold = 0.04
        sent = 0
        while time.monotonic() < deadline:
            pressed_at = time.monotonic()
            remaining = deadline - pressed_at
            if remaining < hold:
                if remaining > 0:
                    wait(remaining)
                break
            try:
                keyboard.press(self._skill_hotkeys["nova"])
                wait(hold)
            finally:
                keyboard.release(self._skill_hotkeys["nova"])
            sent += 1
            # Count the key hold/input overhead inside the cast interval.
            delay = min(pressed_at + interval, deadline) - time.monotonic()
            if delay > 0:
                wait(delay)
        Logger.debug(f"CN Nova input pulses={sent}, elapsed={time.monotonic() - started:.3f}s, "
                     f"target_interval={interval:.3f}s (inputs, not verified casts)")

    def _cast_static(self, duration=1.4):
        if not Config().cn["quick_cast"]:
            return super()._cast_static(duration)
        if self._skill_hotkeys["static_field"]:
            self._cast_cn(self._skill_hotkeys["static_field"])

    def _council_enemies(self):
        started = time.monotonic()
        state = probe_enemies(
            self._cn_profile, grab,
            lambda point: mouse.move(*convert_screen_to_monitor(point), randomize=0, delay_factor=[0, 0]),
            wait,
        )
        Logger.debug(f"CN K3C local enemy probe: {state}, elapsed={time.monotonic() - started:.3f}s")
        return state

    def kill_council(self):
        # One pass through the existing user-selected landings. The first cast
        # stays uninterrupted; only the second landing uses between-burst checks.
        settings = Config().cn
        first = settings.get("council_first_cast_s", 5.0)
        maximum = settings.get("council_second_cast_max_s", 5.0)
        landing_dist = settings.get("council_landing_dist", 100)
        for area, node in enumerate((227, 230), 1):
            # The red cross is visible from 227; do not detour to the old chamber.
            if not self._pather.traverse_nodes([node], self, timeout=5, force_tp=True,
                                               threshold=.90, reached_node_dist=landing_dist, max_node_moves=3):
                Logger.error(f"CN K3C council node {node} not verified; skipping this region's attacks")
                return False
            cv2.imwrite(f"log/screenshots/info/cn-council-landing-{area}.png", grab())
            Logger.debug(f"CN K3C area={area}, node={node}, landing_tolerance={landing_dist}px, "
                         f"Nova_seconds={'fixed' if area == 1 else 'adaptive'}")
            if area == 1:
                self._nova(first)
                continue
            cast_s = 0.0
            while cast_s + 1e-9 < maximum:
                state = self._council_enemies()
                if state is False:
                    Logger.info(f"CN K3C second landing: no visible targets in local sweeps; "
                                f"cast={cast_s:.2f}s; continue loot, not confirmed kill")
                    break
                burst = min(1.0, maximum - cast_s)
                Logger.debug(f"CN K3C second landing: enemies={'visible' if state is True else 'unknown'}, "
                             f"Nova_burst={burst:.2f}s, used={cast_s:.2f}/{maximum:.2f}s")
                self._nova(burst)
                cast_s += burst
            else:
                Logger.info(f"CN K3C second landing: cast limit {maximum:.2f}s reached; "
                            "continue loot/return, not confirmed kill")
        return True
