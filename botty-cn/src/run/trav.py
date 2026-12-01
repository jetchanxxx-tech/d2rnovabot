from char import IChar
from logger import Logger
from pather import Location, Pather
from item.pickit import PickIt
import template_finder
import time
import math
import cv2
from town.town_manager import TownManager
from utils.misc import wait

from ui import waypoint, view
from config import Config
from screen import grab, convert_screen_to_monitor
from ui_manager import ScreenObjects, wait_until_visible
from utils.custom_mouse import mouse
from cn_trav import WaypointCalibration
from health_manager import get_panel_check_paused, set_panel_check_paused, set_pause_state
from cn_vision_diagnostics import save_scene_diagnostic

class Trav:

    name = "run_trav"

    def __init__(
        self,
        pather: Pather,
        town_manager: TownManager,
        char: IChar,
        pickit: PickIt,
        runs: list[str]
    ):
        self._pather = pather
        self._town_manager = town_manager
        self._char = char
        self._pickit = pickit
        self._runs = runs
        self._cn_waypoint = None
        self._cn_started = None
        self._cn_departed = None
        self._cn_stages = {}

    def approach(self, start_loc: Location) -> bool | Location:
        # Go to Travincal via waypoint
        Logger.info("Run Trav")
        if Config().cn["enabled"]:
            self._cn_started = time.monotonic()
            self._cn_departed = None
            self._cn_stages = {}
        if not self._town_manager.open_wp(start_loc):
            return False
        wait(0.4)
        if Config().cn["enabled"]:
            self._cn_departed = time.monotonic()
        if waypoint.use_wp("Travincal"):
            if Config().cn["enabled"]:
                self._cn_stages["outbound"] = time.monotonic() - self._cn_departed
            return Location.A3_TRAV_START
        return False

    def battle(self, do_pre_buff: bool) -> bool | tuple[Location, bool]:
        # Kill Council
        started = time.monotonic()
        if not template_finder.search_and_wait(["TRAV_0", "TRAV_1", "TRAV_20"], threshold=0.65, timeout=20).valid:
            return False
        if do_pre_buff:
            self._char.pre_buff()
        if Config().cn["enabled"]:
            self._cn_stages["buff_and_scene"] = time.monotonic() - started
        started = time.monotonic()
        if self._char.capabilities.can_teleport_natively:
            if not self._pather.traverse_nodes_fixed("trav_safe_dist", self._char):
                return False
        else:
            if not self._pather.traverse_nodes((Location.A3_TRAV_START, Location.A3_TRAV_CENTER_STAIRS), self._char, force_move=True):
                return False
        if self._char.kill_council() is not True:
            return False
        if Config().cn["enabled"]:
            self._cn_stages["combat_and_tp"] = time.monotonic() - started
            started = time.monotonic()
            departed = self._cn_departed if self._cn_departed is not None else started
            deadline = (departed + Config().cn["trav_run_budget_s"]
                        - Config().cn["trav_return_reserve_s"])

            def move_to_landing(node):
                return self._pather.traverse_nodes(
                    [node], self._char, timeout=5, force_tp=True, threshold=.90,
                    reached_node_dist=Config().cn.get("council_landing_dist", 100), max_node_moves=3)

            try:
                picked = self._pickit.pick_up_council(self._char, move_to_landing, deadline=deadline)
            finally:
                self._cn_stages["loot"] = time.monotonic() - started
            if picked is None:
                return False
            return (Location.A3_TRAV_CENTER_STAIRS, picked)
        picked_up_items = self._pickit.pick_up_items(self._char)
        wait(0.2, 0.3)
        # Upstream non-CN route checks inside again.
        if self._char.capabilities.can_teleport_natively or self._char.capabilities.can_teleport_with_charges:
            if not self._pather.traverse_nodes([229], self._char, timeout=2.5, use_tp_charge=self._char.capabilities.can_teleport_with_charges):
                if not self._pather.traverse_nodes([228, 229], self._char, timeout=2.5, use_tp_charge=self._char.capabilities.can_teleport_with_charges):
                    return False
            picked_up_items |= self._pickit.pick_up_items(self._char)
        # If travincal run is not the last run
        if self.name != self._runs[-1]:
            # Make sure we go back to the center to not hide the tp
            if not self._pather.traverse_nodes([230], self._char, timeout=2.5):
                return False
        return (Location.A3_TRAV_CENTER_STAIRS, picked_up_items)

    def prepare_cn_return(self):
        self._cn_waypoint = WaypointCalibration().load()

    def verify_a5(self):
        return self._town_manager.verify_a5()

    def _return_failed(self, stage):
        Logger.error("CN K3C return failed: " + stage + "; not a completed cycle")
        save_scene_diagnostic("trav-return-" + stage,
                              references=["TRAV_0", "TRAV_1", "A5_TOWN_0", "A5_TOWN_1"])
        return False

    def return_to_a5(self):
        started = time.monotonic()
        target = False
        portal_allowed = Config().cn.get("trav_town_portal_fallback", True)
        try:
            if portal_allowed and Config().cn.get("trav_portal_first", True):
                Logger.info("CN K3C fast return: town portal -> A3 WP -> A5 (no A3 maintenance)")
                target = self._return_via_town_portal()
                if target != Location.A5_WP:
                    # A failed portal proof may already be in town. Never run
                    # field teleport nodes against an unverified A3 scene.
                    Logger.warning("CN K3C portal return unverified; stop this attempt without field-node retries")
            else:
                target = self._return_via_field_wp()
                if target != Location.A5_WP and portal_allowed:
                    Logger.warning("CN K3C field WP return failed; using town portal -> A3 WP -> A5")
                    target = self._return_via_town_portal()
            return target
        finally:
            self._cn_stages["return"] = time.monotonic() - started
            self._log_cn_timing(target == Location.A5_WP)

    def _log_cn_timing(self, returned_a5):
        now = time.monotonic()
        if self._cn_departed is None:
            return
        elapsed = now - self._cn_departed
        target = Config().cn["trav_run_budget_s"]
        stages = ", ".join(f"{key}={value:.2f}s" for key, value in self._cn_stages.items())
        Logger.info(f"CN K3C timing: {stages}; WP_departure_to_A5={elapsed:.2f}s, "
                    f"target={target:.1f}s, within_target={returned_a5 and elapsed <= target}, "
                    f"returned_a5={returned_a5}; town_walk_included="
                    f"{now - self._cn_started:.2f}s")
        if elapsed > target:
            Logger.warning("CN K3C time target exceeded; loading, critical-loot proof and safe return "
                           "are not bypassed to meet the timer; optional loot uses a bounded separate allowance")

    def _return_via_town_portal(self):
        # User-authorized transit only: no A3 vendor, stash or merc actions.
        if not view.return_to_play():
            return self._return_failed("town-portal-panel")
        if not self._prepare_portal_spot():
            return self._return_failed("town-portal-clear-landing")
        if not self._char.tp_town():
            return self._return_failed("town-portal")
        location = self._town_manager.wait_for_tp(Location.A3_TRAV_CENTER_STAIRS)
        if not location:
            return self._return_failed("a3-portal-spawn")
        self._char._cn_in_town = True
        # A3 is now positively verified town, just as A5 maintenance is. The WP
        # panel covers the merc portrait; field-only missing-portrait protection
        # must not save/exit in the middle of this verified town transfer.
        set_pause_state(True)
        previous_panel_guard = get_panel_check_paused()
        set_panel_check_paused(True)
        try:
            if self._town_manager.go_to_act(5, location) != Location.A5_WP:
                return self._return_failed("fallback-a5-unproven")
        finally:
            set_panel_check_paused(previous_panel_guard)
        Logger.info("CN K3C return to A5 verified via town portal and A3 WP")
        return Location.A5_WP

    def _prepare_portal_spot(self):
        # Near node227 the default portal spawns behind the foreground pillars.
        # Use the SAME registered combat landmark, but land southwest on the
        # open platform before casting. Field-WP-side returns stay unchanged.
        from cn_council import council_locator
        locator = council_locator()
        frame = grab(force_new=True)
        cv2.imwrite("log/screenshots/info/cn-town-portal-prepare-before.png", frame)
        match = locator.locate(frame, 227)
        # Go past the well as well as the pillars. The target can leave the
        # playable viewport even while 227 is less than 250px from the char.
        offset = (-420, 160)
        point = match.point if match is not None else (640, 360)
        target = (point[0] + offset[0], point[1] + offset[1])
        if (match is None or math.dist(point, (640, 360)) > 250
                or not (70 < target[0] < 1210 and 40 < target[1] < 570)):
            # Loot always approaches by TP, so the final pickup may leave us
            # back inside the chamber. Never treat a distant/missing 227 as
            # proof that we are already on the open platform. Recenter also
            # when the clear target hits the HUD; do not clip its world point.
            Logger.info(f"CN K3C portal preparation: recenter 227 before clear spot; node={point}, target={target}")
            if not self._pather.traverse_nodes(
                    [227], self._char, timeout=5, force_tp=True, threshold=.90,
                    # Center->clear y=520 leaves only 50px before the HUD.
                    # Combat's 120px range can accept the same invalid view.
                    reached_node_dist=min(Config().cn.get("council_landing_dist", 120), 40), max_node_moves=3):
                Logger.warning("CN K3C portal preparation: outside landing unreachable; no blind portal cast")
                return False
            match = locator.locate(grab(force_new=True), 227)
            # traverse_nodes just proved the landing within its existing
            # tolerance. A transient effect need not require pixel-perfect
            # reacquisition before moving southwest to the clear platform.
        point = match.point if match is not None else (640, 360)
        target = (point[0] + offset[0], point[1] + offset[1])
        if not (70 < target[0] < 1210 and 40 < target[1] < 570):
            Logger.warning(f"CN K3C portal preparation: clear target still outside viewport after recenter; node={point}, target={target}")
            return False
        Logger.info(f"CN K3C portal clear spot: node227 offset={offset}, target={target}")
        self._char.move(convert_screen_to_monitor(target), force_tp=True)
        wait(.2)
        frame = grab(force_new=True)
        cv2.imwrite("log/screenshots/info/cn-town-portal-clear-landing.png", frame)
        arrived = locator.locate(frame, 227)
        if arrived is None:
            Logger.debug("CN K3C portal clear spot obscured; use portal/town evidence, not pixel-perfect landing")
            return True
        spot = (arrived.point[0] + offset[0], arrived.point[1] + offset[1])
        if math.dist(spot, (640, 360)) > Config().cn.get("council_landing_dist", 120):
            Logger.debug("CN K3C portal landing offset; trying visible portal before any path fallback")
            return True
        Logger.info("CN K3C portal clear spot verified; casting away from pillars")
        return True

    def _return_via_field_wp(self):
        if self._cn_waypoint is None or not view.return_to_play():
            return self._return_failed("unprepared")
        # Leave the chamber using the already proven combat landing first.
        # Node226's old stairs anchors are often invisible from indoor node230.
        if not self._pather.traverse_nodes([227], self._char, timeout=5, force_tp=True,
                                           threshold=.90,
                                           reached_node_dist=Config().cn.get("council_landing_dist", 100),
                                           max_node_moves=3):
            return self._return_failed("outside-landing")
        # Reuse the original field nodes and report the precise failing leg.
        for node in (226, 225, 224, 223, 222, 221):
            Logger.debug(f"CN K3C return field node={node}")
            if not self._pather.traverse_nodes([node], self._char, timeout=3, force_tp=True):
                return self._return_failed("node-" + str(node))
        first = self._cn_waypoint.locate(grab(force_new=True))
        wait(.15)
        second = self._cn_waypoint.locate(grab(force_new=True))
        # The calibrated WP itself is stronger destination evidence than an
        # upstream node-220 landmark absent from this CN camera view.
        if first is None or second is None:
            if not self._pather.traverse_nodes([220], self._char, timeout=3, force_tp=True):
                return self._return_failed("last-node")
            first = self._cn_waypoint.locate(grab(force_new=True))
            wait(.15)
            second = self._cn_waypoint.locate(grab(force_new=True))
        if first is None or second is None or max(abs(a-b) for a,b in zip(first, second)) > 8:
            return self._return_failed("waypoint-unproven")
        # Only suppress auto-closing UI panels. HP/MP/merc protection stays
        # active in the field and may still interrupt this return at any time.
        previous_panel_guard = get_panel_check_paused()
        set_panel_check_paused(True)
        try:
            mouse.move(*convert_screen_to_monitor(second), randomize=0)
            mouse.click(button="left")
            if not wait_until_visible(ScreenObjects.WaypointTabs, timeout=4).valid:
                return self._return_failed("menu")
            if not waypoint.use_wp("Harrogath") or not self.verify_a5():
                return self._return_failed("a5-unproven")
        finally:
            set_panel_check_paused(previous_panel_guard)
        self._char._cn_in_town = True
        Logger.info("CN K3C return to A5 verified; normal save/exit is permitted")
        return Location.A5_WP
