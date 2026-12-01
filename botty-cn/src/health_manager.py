from inventory import belt
from pather import Location
import cv2
import time
import keyboard
import threading
from utils.custom_mouse import mouse
from utils.misc import wait
from logger import Logger
from screen import grab
import time
from config import Config
from inventory import common
from ui import view, meters
from ui_manager import ScreenObjects, is_visible
from random import uniform
from cn_support import MercPresence

pause_state = True
panel_check_paused = False
panel_check_generation = 0
panel_check_lock = threading.RLock()

def get_pause_state():
    return pause_state

def set_pause_state(state: bool):
    global pause_state
    prev = get_pause_state()
    if prev != state:
        debug_str = "paused" if state else "active"
        Logger.info(f"Health Manager is now {debug_str}")
        pause_state = state

def get_panel_check_paused():
    return panel_check_paused

def set_panel_check_paused(state: bool):
    global panel_check_paused, panel_check_generation
    # A worker must pause before opening a panel. Serialize that transition
    # with recovery so the monitor cannot close a newly intentional panel.
    with panel_check_lock:
        prev = get_panel_check_paused()
        if prev != state:
            panel_check_paused = state
            panel_check_generation += 1
            debug_str = "pausing" if state else "activating"
            Logger.info(f"Health Manager is now {debug_str} inventory panel check")

class HealthManager:
    def __init__(self):
        self._do_monitor = False
        self._did_chicken = False
        self._last_rejuv = time.time()
        self._last_health = time.time()
        self._last_mana = time.time()
        self._last_merc_heal = time.time()
        self._callback = None
        self._last_chicken_screenshot = None
        self._count_panel_detects = 0
        self._panel_generation = panel_check_generation
        self._merc_presence = MercPresence()

    def _cn_merc_missing(self, img):
        active = (Config().cn["enabled"] and Config().char["use_merc"]
                  and not get_pause_state() and is_visible(ScreenObjects.InGame, img)
                  # The left WP panel covers the merc portrait, not a death.
                  and not is_visible(ScreenObjects.WaypointTabs, img))
        return self._merc_presence.dead(
            visible=is_visible(ScreenObjects.MercIcon, img) if active else False,
            active=active, now=time.monotonic())

    def stop_monitor(self):
        self._do_monitor = False

    def set_callback(self, callback):
        self._callback = callback

    def did_chicken(self):
        return self._did_chicken

    def reset_chicken_flag(self):
        self._did_chicken = False
        self._count_panel_detects = 0
        set_pause_state(True)

    def _check_panels(self):
        with panel_check_lock:
            if self._panel_generation != panel_check_generation:
                self._panel_generation = panel_check_generation
                self._count_panel_detects = 0
            if get_pause_state() or get_panel_check_paused():
                self._count_panel_detects = 0
                return
            # Never reuse the HP/MP frame: the worker may have opened AND
            # closed its inventory while this monitoring pass was running.
            image = grab(force_new=True)
            if not is_visible(ScreenObjects.InGame, image) or not (
                    is_visible(ScreenObjects.LeftPanel, image)
                    or is_visible(ScreenObjects.RightPanel, image)):
                self._count_panel_detects = 0
                return
            Logger.warning("Found an unexpected open panel in a fresh frame. Close it.")
            self._count_panel_detects += 1
            if self._count_panel_detects >= 2:
                self._count_panel_detects = 0
                Logger.warning("Panel recovery failed on consecutive checks. Chicken to dismiss.")
                self._do_chicken(image)
                return
            common.close(image)
            after = grab(force_new=True)
            if not (is_visible(ScreenObjects.LeftPanel, after)
                    or is_visible(ScreenObjects.RightPanel, after)):
                self._count_panel_detects = 0

    def _do_chicken(self, img):
        if self._callback is not None:
            self._callback()
            self._callback = None
        # clean up key presses that might be pressed in the run_thread
        keyboard.release(Config().char["stand_still"])
        keyboard.release(Config().char["show_items"])
        mouse.release(button="left")
        mouse.release(button="right")
        view.save_and_exit()
        if Config().general["info_screenshots"]:
            self._last_chicken_screenshot = "./log/screenshots/info/info_debug_chicken_" + time.strftime("%Y%m%d_%H%M%S") + ".png"
            cv2.imwrite(self._last_chicken_screenshot, img)
        self._did_chicken = True
        set_pause_state(True)

    def start_monitor(self):
        Logger.info("Start health monitoring")
        self._do_monitor = True
        self._did_chicken = False
        start = time.time()

        while self._do_monitor:
            if self._did_chicken or get_pause_state():
                self._count_panel_detects = 0
                self._merc_presence.dead(visible=False, active=False, now=time.monotonic())
                wait(1)
                continue
            fn_start = time.perf_counter()
            img = grab()
            if self._cn_merc_missing(img):
                Logger.warning("Merc portrait missing in active game; exit now and revive next game")
                self._do_chicken(img)
                continue
            if is_visible(ScreenObjects.InGame, img):
                health_percentage = meters.get_health(img)
                mana_percentage = meters.get_mana(img)

                lp_hp_potion_delay = 0 if health_percentage >= 0.99 else uniform(9, 10)
                lp_mp_potion_delay = 0 if mana_percentage >= 0.99 else uniform(9, 10)

                # check rejuv
                success_drink_rejuv = False
                last_drink = time.time() - self._last_rejuv
                if (health_percentage <= Config().char["take_rejuv_potion_health"] and last_drink > 1) or \
                   (mana_percentage <= Config().char["take_rejuv_potion_mana"] and last_drink > 2):
                    success_drink_rejuv = belt.drink_potion("rejuv", stats=[health_percentage, mana_percentage])
                    self._last_rejuv = time.time()
                if (Config().cn["enabled"] and not success_drink_rejuv
                        and mana_percentage <= Config().cn["exit_mana"]):
                    Logger.warning("CN low-mana emergency exit; no rejuvenation available")
                    self._do_chicken(img)
                    continue
                # in case no rejuv was used, check for chicken, health pot and mana pot usage
                if not success_drink_rejuv:
                    # check health
                    last_drink = time.time() - self._last_health
                    if health_percentage <= Config().char["take_health_potion"] and last_drink > lp_hp_potion_delay:
                        belt.drink_potion("health", stats=[health_percentage, mana_percentage])
                        self._last_health = time.time()
                    # give the chicken a 6 sec delay to give time for a healing pot and avoid endless loop of chicken
                    elif health_percentage <= Config().char["chicken"] and (time.time() - start) > 6:
                        Logger.warning(f"Trying to chicken, player HP {(health_percentage*100):.1f}%!")
                        self._do_chicken(img)
                    # check mana
                    last_drink = time.time() - self._last_mana
                    if mana_percentage <= Config().char["take_mana_potion"] and last_drink > lp_mp_potion_delay:
                        belt.drink_potion("mana", stats=[health_percentage, mana_percentage])
                        self._last_mana = time.time()
                # check merc
                if any([Config().char[x] for x in ["heal_rejuv_merc", "merc_chicken", "heal_merc"]]):
                    if is_visible(ScreenObjects.MercIcon, img):
                        merc_health_percentage = meters.get_merc_health(img)
                        merc_hp_potion_delay = 0 if merc_health_percentage == 1 else uniform(9, 10)
                        last_drink = time.time() - self._last_merc_heal
                        if Config().char["merc_chicken"] and (merc_health_percentage <= Config().char["merc_chicken"]):
                            Logger.warning(f"Trying to chicken, merc HP {(merc_health_percentage*100):.1f}%!")
                            self._do_chicken(img)
                        if Config().char["heal_rejuv_merc"] and (merc_health_percentage <= Config().char["heal_rejuv_merc"] and last_drink > 4.0):
                            belt.drink_potion("rejuv", merc=True, stats=[merc_health_percentage])
                            self._last_merc_heal = time.time()
                        elif Config().char["heal_merc"] and (merc_health_percentage <= Config().char["heal_merc"] and last_drink > merc_hp_potion_delay):
                            belt.drink_potion("health", merc=True, stats=[merc_health_percentage])
                            self._last_merc_heal = time.time()
                if not self._did_chicken:
                    self._check_panels()
            fn_end = time.perf_counter()
            wait_time = 3/25 - (fn_end - fn_start)
            if wait_time > 0:
                wait(wait_time) # wait 3 frames before rechecking
        Logger.debug("Stop health monitoring")


# Testing: Start dying or losing mana and see if it works
if __name__ == "__main__":
    import threading
    import keyboard
    import os
    from health_manager import set_pause_state
    from screen import start_detecting_window, stop_detecting_window, grab
    keyboard.add_hotkey('f12', lambda: Logger.info('Force Exit (f12)') or os._exit(1))
    Logger.info("Open d2r window and press f11 to start health manager")
    keyboard.wait("f11")
    start_detecting_window()

    manager = HealthManager()
    set_pause_state(False)
    Logger.info("Press f12 to exit health manager")
    health_monitor_thread = threading.Thread(target=manager.start_monitor)
    health_monitor_thread.start()
    while 1:
        if manager.did_chicken():
            manager.stop_monitor()
            health_monitor_thread.join()
            break
        wait(0.5)
