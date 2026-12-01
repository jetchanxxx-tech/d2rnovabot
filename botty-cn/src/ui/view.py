import time
import cv2
from screen import grab
from config import Config
import keyboard
from utils.custom_mouse import mouse
from logger import Logger
from utils.misc import wait
from ui_manager import wait_until_hidden, wait_until_visible, detect_screen_object, select_screen_object_match, ScreenObjects, list_visible_objects, is_visible
from inventory import common, personal
from cn_corpse import CNCorpseState
from cn_support import CNProfile
from screen import convert_screen_to_monitor

def enable_no_pickup() -> bool:
    # """
    # Checks the best match between enabled and disabled an retrys if already set.
    # :return: Returns True if we succesfully set the nopickup option
    # """
    keyboard.send('enter')
    wait(0.1, 0.25)
    keyboard.write('/nopickup',delay=.20)
    keyboard.send('enter')
    wait(0.1, 0.25)
    if not (item_pickup_text := wait_until_visible(ScreenObjects.ItemPickupText, timeout=1.3)).valid:
         return False
    if item_pickup_text.name == "ITEM_PICKUP_DISABLED":
         return True
    keyboard.send('enter')
    wait(0.1, 0.25)
    keyboard.send('up')
    wait(0.1, 0.25)
    keyboard.send('enter')
    wait(0.1, 0.25)
    return True

def save_and_exit() -> bool:
    """
    Performes save and exit action from within game
    :return: Bool if action was successful
    """
    # The software cursor can cover the Chinese label after a loot click.
    if Config().cn["enabled"]:
        mouse.move(*convert_screen_to_monitor((1050, 650)))
        wait(0.1)
    # if exit button isn't detected already, press escape
    attempts = 1
    success = False
    while attempts <= 2 and not success:
        if not (exit_button := detect_screen_object(ScreenObjects.SaveAndExit)).valid:
            keyboard.send("esc")
            # wait for exit button to appear
            exit_button = wait_until_visible(ScreenObjects.SaveAndExit, 3)
            if Config().cn["enabled"]:
                cv2.imwrite(f"log/screenshots/info/cn-exit-{attempts}.png", grab())
        # if exit button is found, double click it to be sure
        if exit_button.valid:
            select_screen_object_match(exit_button, delay_factor=(0.02, 0.05))
            wait(0.02, 0.05)
            mouse.click(button="left")
            # if center icon on player bar disappears then save/exit was successful
            success = wait_until_hidden(ScreenObjects.InGame, 3)
        attempts += 1
    if not success:
        Logger.debug("Failed to find or click save/exit button")
    return success

def dismiss_skills_icon() -> bool:
    start = time.time()
    while (match := detect_screen_object(ScreenObjects.QuestSkillBtn)).valid:
        select_screen_object_match(match)
        wait(0.6)
        common.close()
        if (time.time() - start) > 15:
            return False
    return True

def pickup_corpse():
    Logger.info("Pickup corpse")
    move_to_corpse()
    wait(0.4,0.6)
    mouse.click(button="left")
    #TODO: handle "Overburdened"

def recover_cn_corpse():
    """Recover before leaving town; old corpse-template absence is not proof."""
    state = CNCorpseState()
    profile = CNProfile()
    recovering = state.pending
    if not return_to_play():
        raise RuntimeError("cn_corpse_neutral_screen_unverified")
    town_frame = grab()
    if is_visible(ScreenObjects.Corpse, town_frame):
        state.mark_death()
        recovering = True
    for attempt in range(4):
        try:
            personal.open()
            mouse.move(*convert_screen_to_monitor((700, 550)))
            wait(0.1)
            first = grab()
            first_equipped = profile.equipment_restored(first)
            wait(0.15)
            second = grab()
            second_equipped = profile.equipment_restored(second)
        finally:
            common.close()
        if not return_to_play():
            raise RuntimeError("cn_corpse_inventory_close_unverified")
        if first_equipped and second_equipped:
            if recovering:
                stamp = time.strftime("%Y%m%d_%H%M%S")
                cv2.imwrite(f"log/screenshots/info/cn-corpse-equipped-{stamp}-1.png", first)
                cv2.imwrite(f"log/screenshots/info/cn-corpse-equipped-{stamp}-2.png", second)
                state.recovered()
                Logger.info("CN corpse recovery verified by two equipped inventory frames")
            return recovering
        if not state.pending:
            cv2.imwrite("log/screenshots/info/cn-corpse-town-unexplained.png", town_frame)
            cv2.imwrite("log/screenshots/info/cn-equipment-unexplained.png", second)
            raise RuntimeError("cn_equipment_unverified_without_death")
        if attempt == 3:
            cv2.imwrite("log/screenshots/info/cn-corpse-unverified.png", second)
            raise RuntimeError("cn_corpse_recovery_unverified")
        # Keep the mature original pickup input, but no longer depend on its old skin template.
        pickup_corpse()
        wait(0.5)

def move_to_corpse():
    pos = convert_screen_to_monitor((Config().ui_pos["corpse_x"], Config().ui_pos["corpse_y"]))
    mouse.move(*pos)

def return_to_play() -> bool:
    substrings = ("NPC", "Panel", "SaveAndExit")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        img = grab()
        match = detect_screen_object(ScreenObjects.InGame, img)
        visible = list_visible_objects(img)
        need_escape = any(part in name for name in visible for part in substrings)
        # The native CN HUD matches the legacy DARK anchor even in normal play.
        # Use explicit panel/menu evidence there, not the English brightness label.
        if match.valid and not Config().cn["enabled"] and "DARK" in match.name:
            need_escape = True
        if match.valid and not need_escape:
            return True
        if need_escape:
            keyboard.send("esc")
            wait(1)
        else:
            # Loading/unknown frames are not proof of a neutral in-game screen.
            wait(0.1)
    Logger.error("return_to_play(): failed to return to neutral play screen")
    return False

# Testing
if __name__ == "__main__":
    import keyboard
    import os
    from screen import start_detecting_window, stop_detecting_window
    start_detecting_window()
    keyboard.add_hotkey('f12', lambda: Logger.info('Force Exit (f12)') or stop_detecting_window() or os._exit(1))
    print("Go to D2R window and press f11 to start game")
    keyboard.wait("f11")
    from config import Config
    import template_finder

    return_to_play()
