import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
import keyboard
import mouse
for module, names in ((keyboard, ("send", "press", "release", "hook", "add_hotkey")),
                      (mouse, ("move", "click", "press", "release", "wheel", "hook"))):
    for name in names:
        if hasattr(module, name):
            setattr(module, name, Mock(side_effect=AssertionError("unmocked input")))
from logger import Logger
Logger._current_log_file_path = str(ROOT.parent / "runtime/verification/test_cn_trav.log")
import run.trav as mod
import char.sorceress.cn_nova_sorc as cn


class TravContract(unittest.TestCase):
    def setUp(self):
        self.char = SimpleNamespace(capabilities=SimpleNamespace(can_teleport_natively=True, can_teleport_with_charges=False),
                                    pre_buff=Mock(), kill_council=Mock(return_value=True), _cn_in_town=False)
        self.pather = SimpleNamespace(traverse_nodes_fixed=Mock(return_value=True), traverse_nodes=Mock(return_value=True))
        self.pickit = SimpleNamespace(pick_up_items=Mock(return_value=False))
        self.run = mod.Trav(self.pather, Mock(), self.char, self.pickit, ["run_trav"])
        self.patches = [patch.object(mod.template_finder, "search_and_wait", return_value=SimpleNamespace(valid=True)),
                        patch.object(mod, "wait"), patch.object(mod, "save_scene_diagnostic")]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patches)])

    def test_failed_landing_never_attacks(self):
        self.pather.traverse_nodes_fixed.return_value = False
        self.assertIs(self.run.battle(False), False)
        self.char.kill_council.assert_not_called()
        self.pickit.pick_up_items.assert_not_called()

    def test_failed_or_missing_combat_never_loots(self):
        for result in (False, None):
            self.char.kill_council.return_value = result
            self.assertIs(self.run.battle(False), False)
        self.pickit.pick_up_items.assert_not_called()

    def test_failed_inner_loot_navigation_is_not_success(self):
        self.pather.traverse_nodes.return_value = False
        self.assertIs(self.run.battle(False), False)

    def test_combined_k3c_does_not_position_for_a_town_portal(self):
        self.run._runs=["run_trav", "run_pindle"]
        self.assertTrue(self.run.battle(False))
        # One chamber loot acquisition only, not an extra TP-positioning step.
        self.assertEqual([[230]], [call.args[0] for call in self.pather.traverse_nodes.call_args_list])

    def test_inner_loot_reacquires_proven_chamber_node_without_blind_entry(self):
        events=[]
        self.pather.traverse_nodes_fixed.side_effect=lambda path,*a,**kw: events.append(("fixed",path)) or True
        self.pather.traverse_nodes.side_effect=lambda path,*a,**kw: events.append(("node",path)) or True
        self.assertTrue(self.run.battle(False))
        self.assertEqual(events,[("fixed","trav_safe_dist"),("node",[230])])

    def test_return_failure_never_opens_waypoint_or_reports_a5(self):
        self.pather.traverse_nodes.return_value = False
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(return_value=(500, 300)))
        with patch.object(mod.waypoint, "use_wp") as use, patch.object(mod.view, "return_to_play", return_value=True):
            self.assertIs(self.run.return_to_a5(), False)
            use.assert_not_called()

    def test_unproven_a5_is_not_success_even_after_loading(self):
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(return_value=(500, 300)))
        with patch.object(mod, "grab", return_value=object()), patch.object(mod.mouse, "move"), patch.object(mod.mouse, "click"), \
             patch.object(mod, "convert_screen_to_monitor", side_effect=lambda p:p), \
             patch.object(mod.view, "return_to_play", return_value=True), \
             patch.object(mod, "wait_until_visible", return_value=SimpleNamespace(valid=True)), \
             patch.object(mod.waypoint, "use_wp", return_value=True) as use, \
             patch.object(self.run, "verify_a5", return_value=False):
            self.assertIs(self.run.return_to_a5(), False)
            use.assert_called_once_with("Harrogath")

    def test_two_waypoint_frames_must_agree_before_click(self):
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(side_effect=[(500, 300), (800, 300)]))
        with patch.object(mod, "grab", return_value=object()), patch.object(mod.view, "return_to_play", return_value=True), \
             patch.object(mod.mouse, "click") as click:
            self.assertIs(self.run.return_to_a5(), False)
            click.assert_not_called()

    def test_successful_return_uses_reversed_nodes_and_a5_wp(self):
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(return_value=(500, 300)))
        self.pather.traverse_nodes.side_effect = lambda path, *args, **kw: path == [226,225,224,223,222,221]
        with patch.object(mod, "grab", return_value=object()), patch.object(mod.mouse, "move"), patch.object(mod.mouse, "click"), \
             patch.object(mod, "convert_screen_to_monitor", side_effect=lambda p:p), \
             patch.object(mod.view, "return_to_play", return_value=True), \
             patch.object(mod, "wait_until_visible", return_value=SimpleNamespace(valid=True)), \
             patch.object(mod.waypoint, "use_wp", return_value=True), patch.object(self.run, "verify_a5", return_value=True):
            self.assertEqual(self.run.return_to_a5(), mod.Location.A5_WP)
            self.assertEqual(self.pather.traverse_nodes.call_args.args[0], [226,225,224,223,222,221])
            self.assertTrue(self.pather.traverse_nodes.call_args.kwargs["force_tp"])
            self.assertTrue(self.char._cn_in_town)

    def test_waypoint_panel_is_guarded_without_disabling_health(self):
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(return_value=(500,300)))
        states=[]
        def use_wp(label):
            self.assertEqual(states,[True])
            return True
        with patch.object(mod,"grab",return_value=object()),patch.object(mod.mouse,"move"),patch.object(mod.mouse,"click"), \
             patch.object(mod,"convert_screen_to_monitor",side_effect=lambda p:p), \
             patch.object(mod.view,"return_to_play",return_value=True), \
             patch.object(mod,"wait_until_visible",return_value=SimpleNamespace(valid=True)), \
             patch.object(mod.waypoint,"use_wp",side_effect=use_wp),patch.object(self.run,"verify_a5",return_value=True), \
             patch.object(mod,"get_panel_check_paused",return_value=False),patch.object(mod,"set_panel_check_paused",side_effect=states.append):
            self.assertEqual(self.run.return_to_a5(),mod.Location.A5_WP)
        self.assertEqual(states,[True,False])

    def test_waypoint_exception_restores_previous_panel_guard(self):
        self.run._cn_waypoint = SimpleNamespace(locate=Mock(return_value=(500,300)))
        with patch.object(mod,"grab",return_value=object()),patch.object(mod.mouse,"move"),patch.object(mod.mouse,"click"), \
             patch.object(mod,"convert_screen_to_monitor",side_effect=lambda p:p), \
             patch.object(mod.view,"return_to_play",return_value=True), \
             patch.object(mod,"wait_until_visible",side_effect=RuntimeError("menu failure")), \
             patch.object(mod,"get_panel_check_paused",return_value=True),patch.object(mod,"set_panel_check_paused") as guard:
            with self.assertRaisesRegex(RuntimeError,"menu failure"):
                self.run.return_to_a5()
            self.assertEqual([c.args[0] for c in guard.call_args_list],[True,True])


class NovaCouncil(unittest.TestCase):
    def char(self):
        char = cn.CNNovaSorc.__new__(cn.CNNovaSorc)
        char._pather = SimpleNamespace(traverse_nodes=Mock(return_value=True),
                                      traverse_nodes_fixed=Mock(return_value=True), offset_node=Mock())
        char._nova = Mock()
        char._council_enemies = Mock(return_value=False)
        char._cast_static = Mock()
        patches = [patch.object(cn, "convert_abs_to_screen", side_effect=lambda p:(640+p[0],360+p[1]), create=True),
                   patch.object(cn, "grab", return_value=object()), patch.object(cn.cv2, "imwrite"),
                   patch.object(cn, "Config", return_value=SimpleNamespace(cn={"council_landing_dist":100}))]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(patches)])
        return char

    def test_only_user_selected_227_and_230_landings_are_used(self):
        char = self.char()
        events = []
        char._pather.traverse_nodes_fixed.side_effect = lambda path, actor: events.append(('entry', path)) or True
        char._pather.traverse_nodes.side_effect = lambda path, actor, **kw: events.append(('node', path)) or True
        self.assertTrue(char.kill_council())
        self.assertEqual([event for event in events if event[0]=='node'],
                         [('node',[227]),('node',[230])])
        self.assertEqual(events, [('node',[227]),('node',[230])])
        char._pather.traverse_nodes_fixed.assert_not_called()
        char._pather.offset_node.assert_not_called()

    def test_failed_second_landing_does_not_search_or_attack_there(self):
        char = self.char()
        char._pather.traverse_nodes.side_effect = [True, False]
        self.assertFalse(char.kill_council())
        self.assertEqual([c.args[0] for c in char._pather.traverse_nodes.call_args_list],[[227],[230]])
        self.assertEqual(char._nova.call_count, 1)
        char._council_enemies.assert_not_called()
        char._pather.offset_node.assert_not_called()

    def test_failed_node_stops_attacks_without_mutating_shared_nodes(self):
        char = self.char()
        char._pather.traverse_nodes.return_value = False
        self.assertIs(char.kill_council(), False)
        char._nova.assert_not_called()
        char._pather.offset_node.assert_not_called()

    def test_cast_exception_leaves_shared_nodes_unchanged(self):
        char = self.char()
        char._nova.side_effect = RuntimeError("cast failed")
        with self.assertRaisesRegex(RuntimeError,"cast failed"):
            char.kill_council()
        char._pather.offset_node.assert_not_called()

    def test_landings_use_configured_distance_and_building_evidence(self):
        char = self.char()
        self.assertIs(char.kill_council(), True)
        self.assertEqual(char._nova.call_count, 1)
        for call in char._pather.traverse_nodes.call_args_list:
            self.assertTrue(call.kwargs["force_tp"])
            self.assertGreaterEqual(call.kwargs["threshold"],.90)
            self.assertEqual(call.kwargs.get("reached_node_dist"),100)
            self.assertEqual(call.kwargs.get("max_node_moves"),3)
            self.assertEqual(call.kwargs["timeout"],5)

    def test_council_landing_distance_can_be_tuned_without_source_edits(self):
        char = self.char()
        settings=SimpleNamespace(char={"atk_len_trav":14.0},cn={"council_landing_dist":120})
        with patch.object(cn,"Config",return_value=settings):
            self.assertTrue(char.kill_council())
        self.assertTrue(all(call.kwargs["reached_node_dist"]==120
                            for call in char._pather.traverse_nodes.call_args_list))

    def test_first_five_and_second_at_most_five_override_legacy_total(self):
        char = self.char()
        char._council_enemies.return_value = True
        with patch.object(cn, "Config", return_value=SimpleNamespace(char={"atk_len_trav":14.0},cn={"council_landing_dist":100})):
            self.assertTrue(char.kill_council())
        self.assertEqual([call.args[0] for call in char._nova.call_args_list],[5,1,1,1,1,1])
        paths = [call.args[0] for call in char._pather.traverse_nodes_fixed.call_args_list]
        self.assertEqual(paths, [])

    def test_failed_second_landing_never_starts_next_attack(self):
        char = self.char()
        char._pather.traverse_nodes.side_effect = [True,False]
        self.assertFalse(char.kill_council())
        self.assertEqual(char._nova.call_count,1)
        self.assertEqual(char._pather.traverse_nodes.call_count,2)
        char._pather.offset_node.assert_not_called()


class CouncilLandingDistance(unittest.TestCase):
    def test_bounded_landing_waits_through_effects_without_guessing_a_move(self):
        import pather
        actor=SimpleNamespace(pre_move=Mock(),move=Mock())
        path=pather.Pather.__new__(pather.Pather)
        path.find_abs_node_pos=Mock(side_effect=[None,(13,-7)])
        with patch.object(pather,"Config",return_value=SimpleNamespace(ui_pos={"reached_node_dist":100})), \
             patch.object(pather,"grab",return_value=object()), \
             patch.object(pather.time,"time",side_effect=[0,0,3.3,3.3,3.3,3.3,3.3,3.3]), \
             patch.object(pather,"get_closest_non_hud_pixel",side_effect=lambda **kw:kw["pos"]), \
             patch.object(pather,"convert_abs_to_monitor",side_effect=lambda p:p):
            self.assertTrue(path.traverse_nodes([230],actor,timeout=5,force_tp=True,
                                                reached_node_dist=80,max_node_moves=3))
        actor.move.assert_not_called()

    def test_bounded_landing_stops_after_three_ineffective_teleports(self):
        self._bounded_landing((95,0), expected_moves=3)

    def test_thirty_unrecognized_frames_cannot_be_reported_as_arrival(self):
        self._bounded_landing(None, expected_moves=0)

    def _bounded_landing(self, position, expected_moves):
        import inspect
        import pather
        self.assertIn("max_node_moves",inspect.signature(pather.Pather.traverse_nodes).parameters)
        actor=SimpleNamespace(pre_move=Mock(),move=Mock())
        path=pather.Pather.__new__(pather.Pather)
        path.find_abs_node_pos=Mock(return_value=position)
        with patch.object(pather,"Config",return_value=SimpleNamespace(ui_pos={"reached_node_dist":100})), \
             patch.object(pather,"grab",return_value=object()), \
             patch.object(pather.time,"time",return_value=0), \
             patch.object(pather,"convert_abs_to_monitor",side_effect=lambda p:p):
            self.assertFalse(path.traverse_nodes([227],actor,timeout=2.5,force_tp=True,
                                                 reached_node_dist=80,max_node_moves=3))
        self.assertEqual(actor.move.call_count,expected_moves)

    def test_default_distance_for_existing_routes_is_unchanged(self):
        self._traverse(None, expected_moves=0)

    def test_council_does_not_accept_a_position_95_pixels_from_target(self):
        import inspect
        self.assertIn("reached_node_dist", inspect.signature(mod.Pather.traverse_nodes).parameters)
        self._traverse(80, expected_moves=1, initial=(95,0))

    def test_actual_227_landing_64_pixels_away_starts_casting_without_repeated_tp(self):
        self._traverse(80, expected_moves=0, initial=(-46,-44))

    def _traverse(self, distance, expected_moves, initial=(60,0)):
        import pather
        actor = SimpleNamespace(pre_move=Mock(), move=Mock())
        path = pather.Pather.__new__(pather.Pather)
        path.find_abs_node_pos = Mock(side_effect=[initial,(0,0)])
        kwargs = {} if distance is None else {"reached_node_dist":distance}
        with patch.object(pather,"Config",return_value=SimpleNamespace(ui_pos={"reached_node_dist":100})), \
             patch.object(pather,"grab",return_value=object()), \
             patch.object(pather,"convert_abs_to_monitor",side_effect=lambda p:p):
            self.assertTrue(path.traverse_nodes([227],actor,timeout=.5,force_tp=True,**kwargs))
        self.assertEqual(actor.move.call_count,expected_moves)
        if expected_moves:
            actor.move.assert_called_once_with(initial,force_tp=True,force_move=False)


class CouncilFeatureNodes(unittest.TestCase):
    def setUp(self):
        import template_finder
        monitor=patch.object(template_finder,"convert_screen_to_monitor",side_effect=lambda p:p)
        monitor.start()
        self.addCleanup(monitor.stop)

    def test_both_nodes_survive_live_camera_and_lightning_changes(self):
        import cv2
        import pather
        path = pather.Pather()
        with patch.object(pather,"convert_screen_to_abs",side_effect=lambda p:(p[0]-640,p[1]-360)), \
             patch.object(pather,"get_closest_non_hud_pixel",side_effect=lambda pos,**kw:pos):
            cases = {"050752": ((329,147),(722,-102)),
                     "053109": ((329,147),(722,-102)),
                     "060609": ((368,131),(759,-120)),
                     "011147": ((-166,345),(231,106))}
            for stamp, targets in cases.items():
                frame=cv2.imread(str(ROOT / ("log/screenshots/info/info_failed_game_20261128_"+stamp+".png")))
                for node, target in zip((227,230),targets):
                    with self.subTest(frame=stamp,node=node):
                        actual=path.find_abs_node_pos(node,frame,threshold=.90)
                        self.assertIsNotNone(actual,"Building geometry must survive spell illumination")
                        for a,b in zip(actual,(target[0]-640,target[1]-360)):
                            self.assertAlmostEqual(a,b,delta=12)

    def test_world_translation_is_not_confused_with_fixed_hud(self):
        import cv2
        import numpy as np
        import pather
        source=cv2.imread(str(ROOT / "log/screenshots/info/info_failed_game_20261128_050752.png"))
        shifted=source.copy()
        shifted[:570]=cv2.warpAffine(source[:570],np.float32([[1,0,120],[0,1,70]]),(1280,570))
        with patch.object(pather,"convert_screen_to_abs",side_effect=lambda p:(p[0]-640,p[1]-360)), \
             patch.object(pather,"get_closest_non_hud_pixel",side_effect=lambda pos,**kw:pos):
            actual=pather.Pather().find_abs_node_pos(227,shifted,threshold=.90)
        self.assertIsNotNone(actual)
        self.assertAlmostEqual(actual[0],329+120-640,delta=6)
        self.assertAlmostEqual(actual[1],147+70-360,delta=6)

    def test_hud_only_and_unrelated_frames_never_authorize_teleport(self):
        import cv2
        import numpy as np
        import pather
        source=cv2.imread(str(ROOT / "log/screenshots/info/info_failed_game_20261128_050752.png"))
        hud_only=source.copy()
        hud_only[:570]=0
        path=pather.Pather()
        with patch.object(pather.template_finder,"search",return_value=SimpleNamespace(valid=False)) as old_search:
            for image in (hud_only,np.zeros_like(source),np.random.default_rng(7).integers(0,256,source.shape,dtype=np.uint8)):
                self.assertIsNone(path.find_abs_node_pos(227,image,threshold=.90))
            old_search.assert_not_called()

    def test_wrong_scale_and_rotation_are_rejected(self):
        import cv2
        import pather
        source=cv2.imread(str(ROOT / "log/screenshots/info/info_failed_game_20261128_050752.png"))
        path=pather.Pather()
        for angle,scale in ((0,.85),(0,.90),(0,1.10),(7,1)):
            image=cv2.warpAffine(source,cv2.getRotationMatrix2D((640,300),angle,scale),(1280,720))
            self.assertIsNone(path.find_abs_node_pos(227,image,threshold=.90))

    def test_230_lightning_frame_with_measured_five_percent_perspective_is_located(self):
        import cv2
        from cn_council import CouncilLocator
        image=cv2.imread(str(ROOT / "log/screenshots/info/info_failed_game_20261128_095404.png"))
        match=CouncilLocator().locate(image,230)
        self.assertIsNotNone(match)
        # Independent 011147 registration predicts (575.8,294.1); the
        # inside source predicts (571.3,294.4), agreeing within five pixels.
        self.assertAlmostEqual(match.point[0],574,delta=8)
        self.assertAlmostEqual(match.point[1],294,delta=8)

    def test_small_perspective_scale_tracks_world_not_hud(self):
        import cv2
        from cn_council import CouncilLocator
        source=cv2.imread(str(ROOT / "log/screenshots/info/info_failed_game_20261128_050752.png"))
        image=source.copy()
        matrix=cv2.getRotationMatrix2D((640,300),0,1.05)
        image[:570]=cv2.warpAffine(source[:570],matrix,(1280,570))
        match=CouncilLocator().locate(image,227)
        self.assertIsNotNone(match)
        self.assertAlmostEqual(match.point[0],314,delta=6)
        self.assertAlmostEqual(match.point[1],140,delta=6)

    def test_close_outside_landing_remains_locatable_after_return_from_230(self):
        import cv2
        from cn_council import CouncilLocator
        image=cv2.imread(str(ROOT / "log/screenshots/info/info_pather_got_stuck_20261128_113428.png"))
        match=CouncilLocator().locate(image,227)
        self.assertIsNotNone(match,"Near outside architecture requires its own calibrated reference")
        self.assertAlmostEqual(match.point[0],672,delta=10)
        self.assertAlmostEqual(match.point[1],374,delta=10)

    def test_three_registering_views_must_not_bypass_conflict_rejection(self):
        import cv2
        from cn_council import CouncilLocator
        locator=CouncilLocator()
        name,keys,descriptors,nodes=locator._references[0]
        locator._references=[("a",keys,descriptors,nodes),
                             ("b",keys,descriptors,nodes.copy()),
                             ("c",keys,descriptors,nodes+100)]
        image=cv2.imread(str(ROOT / "assets/cn_council/outside.png"))
        self.assertIsNone(locator.locate(image,227))

    def test_other_nodes_keep_the_existing_template_path(self):
        import pather
        path=pather.Pather()
        with patch.object(pather.template_finder,"search",return_value=SimpleNamespace(valid=False)) as search:
            self.assertIsNone(path.find_abs_node_pos(229,object(),threshold=.90))
            search.assert_called_once()

    def test_building_assets_follow_the_installed_application_root(self):
        import tempfile
        import cn_runtime
        from cn_council import CouncilLocator
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(cn_runtime,"application_root",return_value=Path(directory)):
            with self.assertRaisesRegex(RuntimeError,"cn_council_reference_invalid"):
                CouncilLocator()

if __name__ == "__main__":
    unittest.main()
