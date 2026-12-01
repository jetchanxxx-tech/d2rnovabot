from char import IChar
from town.i_act import IAct
from screen import grab
from npc_manager import Npc, open_npc_menu, press_npc_btn
from pather import Pather, Location
import template_finder
from utils.misc import wait
from ui_manager import ScreenObjects, is_visible
from config import Config
import time


def cn_portal_arrived(image):
    # Old A3_TOWN_10 also matches Travincal masonry; a real town layout
    # must stop portal clicks even when the loading frame was missed.
    from cn_a3 import portal_arrived
    return portal_arrived(image)


class A3(IAct):
    def __init__(self, pather: Pather, char: IChar):
        self._pather = pather
        self._char = char

    def get_wp_location(self) -> Location: return Location.A3_STASH_WP
    def can_buy_pots(self) -> bool: return True
    def can_identify(self) -> bool: return True
    def can_heal(self) -> bool: return True
    def can_identify(self) -> bool: return True
    def can_stash(self) -> bool: return True

    def heal(self, curr_loc: Location) -> Location | bool:
        if not self._pather.traverse_nodes((curr_loc, Location.A3_ORMUS), self._char, force_move=True): return False
        open_npc_menu(Npc.ORMUS)
        return Location.A3_ORMUS

    def open_trade_menu(self, curr_loc: Location) -> Location | bool:
        if not self._pather.traverse_nodes((curr_loc, Location.A3_ORMUS), self._char, force_move=True): return False
        if open_npc_menu(Npc.ORMUS):
            press_npc_btn(Npc.ORMUS, "trade")
            return Location.A3_ORMUS
        return False

    def open_stash(self, curr_loc: Location) -> Location | bool:
        if not self._pather.traverse_nodes((curr_loc, Location.A3_STASH_WP), self._char, force_move=True):
            return False
        wait(0.3)
        def stash_is_open_func():
            img = grab()
            found = is_visible(ScreenObjects.GoldBtnInventory, img)
            found |= is_visible(ScreenObjects.GoldBtnStash, img)
            return found
        if not self._char.select_by_template("A3_STASH", stash_is_open_func, telekinesis=True):
            return False
        return Location.A3_STASH_WP

    def open_wp(self, curr_loc: Location) -> bool:
        # Hovering the pad's Chinese label is not proof the menu is open.
        found_wp_func = lambda: is_visible(
            ScreenObjects.WaypointTabs if Config().cn["enabled"] else ScreenObjects.WaypointLabel)
        if (Config().cn["enabled"] and curr_loc == Location.A3_STASH_WP
                and cn_portal_arrived(grab(force_new=True))):
            # The portal landing already sees the town WP. Use the upstream
            # object interaction rather than require an obsolete node-188 crop.
            if self._char.select_by_template("A3_WP", found_wp_func, timeout=5,
                                              threshold=.80, telekinesis=True):
                return True
        kwargs = {"max_node_moves": 8} if Config().cn["enabled"] else {}
        if not self._pather.traverse_nodes((curr_loc, Location.A3_STASH_WP), self._char,
                                          force_move=True, **kwargs): return False
        wait(0.5, 0.7)
        return self._char.select_by_template("A3_WP", found_wp_func, telekinesis=True)

    def wait_for_tp(self) -> Location | bool:
        if Config().cn["enabled"]:
            deadline = time.monotonic() + 20
            consecutive = 0
            while time.monotonic() < deadline:
                consecutive = consecutive + 1 if cn_portal_arrived(grab(force_new=True)) else 0
                if consecutive >= 2:
                    return Location.A3_STASH_WP
                wait(.15)
            return False
        template_match = template_finder.search_and_wait("A3_TOWN_10", timeout=20)
        if template_match.valid:
            self._pather.traverse_nodes((Location.A3_STASH_WP, Location.A3_STASH_WP), self._char, force_move=True)
            return Location.A3_STASH_WP
        return False

    def identify(self, curr_loc: Location) -> Location | bool:
        if not self._pather.traverse_nodes((curr_loc, Location.A3_STASH_WP), self._char, force_move=True): return False
        if open_npc_menu(Npc.CAIN):
            press_npc_btn(Npc.CAIN, "identify")
            return Location.A3_STASH_WP
        return False
