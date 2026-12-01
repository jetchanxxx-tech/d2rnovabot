"""Exercise actual state-machine methods without importing desktop modules."""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from cn_runs import RunCycle


def fixture(routes):
    tree=ast.parse((ROOT/"src/bot.py").read_text(encoding="utf-8"))
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="Bot")
    names={"_cn_record_route","_cn_finish_game","on_run_pindle","on_run_trav","on_end_game","on_maintenance","on_end_run","_ending_run_helper","is_last_run"}
    cls.body=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in names]
    cfg=SimpleNamespace(cn={"enabled":True},char={"pre_buff_every_run":False},general={"info_screenshots":False,"max_runtime_before_break_m":0,"break_length_m":0,"randomize_runs":False})
    view=SimpleNamespace(save_and_exit=Mock(return_value=True))
    maintenance=Mock()
    loc=SimpleNamespace(A5_WP="a5_wp",A5_TOWN_START="a5_town_start")
    ns={"Config":lambda:cfg,"RunCycle":RunCycle,"Logger":Mock(),"set_pause_state":Mock(),
        "Location":loc,"CNMaintenance":maintenance,"view":view,"copy":lambda x:x.copy()}
    exec(compile(ast.Module(body=[cls],type_ignores=[]),"bot.py","exec"),ns)
    bot=ns["Bot"]()
    bot._cn_cycle=RunCycle(routes)
    bot._cn_route_complete=False
    bot._cn_game_started=True
    bot._cn_game_accounted=False
    bot._do_runs={r:True for r in bot._cn_cycle.routes}
    bot._do_runs_reset=bot._do_runs.copy()
    bot._curr_loc="a5_town_start"
    bot._pre_buffed=False
    bot._char=SimpleNamespace(_cn_in_town=True, tp_town=Mock(return_value=True))
    bot._pindle=SimpleNamespace(approach=Mock(return_value="pindle_entry"),battle=Mock(return_value=("pindle_end",False)))
    bot._trav=SimpleNamespace(approach=Mock(return_value="trav_start"),battle=Mock(return_value=("trav_stairs",False)),return_to_a5=Mock(return_value="a5_wp"),verify_a5=Mock(return_value=True))
    bot._town_manager=SimpleNamespace(get_act_from_location=lambda loc:"a5_town_start" if str(loc).startswith("a5_") else "a3_town_start",wait_for_tp=Mock(return_value="a5_town_start"))
    bot._cn_state=Mock()
    bot._cn_state.finished_games=0
    bot._cn_state.last_finished_maintenance=0
    bot._cn_state.completed_routes=0
    bot._game_stats=Mock()
    bot._game_stats._run_counter=0
    bot._ending_run_helper=Mock()
    bot.trigger_or_stop=Mock()
    return bot,view,maintenance


class CycleWiring(unittest.TestCase):
    def test_combined_kp_alone_does_not_set_complete(self):
        bot,_,_=fixture(["run_pindle","run_trav"])
        bot.on_run_pindle()
        self.assertFalse(bot._cn_route_complete)
        self.assertEqual(bot._cn_cycle.results,{"run_pindle":True})

    def test_combined_success_marks_completion_only_after_return(self):
        bot,_,_=fixture(["run_pindle","run_trav"])
        bot.on_run_trav()
        self.assertFalse(bot._cn_route_complete)
        self.assertEqual(bot._ending_run_helper.call_args.args[0],("a5_wp",False))
        bot.on_run_pindle()
        self.assertTrue(bot._cn_route_complete)
        bot._trav.return_to_a5.assert_called_once()

    def test_combined_starts_with_trav_then_a5_handoff_without_tp(self):
        bot,_,_=fixture(["run_pindle","run_trav"])
        self.assertEqual(list(bot._do_runs), ["run_trav","run_pindle"])
        del bot._ending_run_helper
        bot.on_maintenance()
        bot.trigger_or_stop.assert_called_with("run_trav")
        bot.on_run_trav()
        bot.trigger_or_stop.assert_called_with("end_run")
        bot.on_end_run()
        bot._char.tp_town.assert_not_called()
        bot._town_manager.wait_for_tp.assert_not_called()
        bot.trigger_or_stop.assert_called_with("maintenance")
        bot.on_maintenance()
        bot.trigger_or_stop.assert_called_with("run_pindle")
        bot.on_run_pindle()
        bot._pindle.approach.assert_called_once_with("a5_wp")
        bot.trigger_or_stop.assert_called_with("end_game", failed=False)

    def test_combined_exit_after_kp_does_not_recheck_a5_town_in_red_portal_field(self):
        bot,view,_=fixture(["run_trav","run_pindle"])
        bot.on_run_trav()
        bot.on_run_pindle()
        bot._trav.verify_a5.return_value=False
        bot.on_end_game()
        view.save_and_exit.assert_called_once()
        bot._cn_state.finish.assert_called_once_with(route_completed=True,failed=False,exited=True,kill_confirmed=False)

    def test_trav_only_exit_still_requires_current_a5_proof(self):
        bot,view,_=fixture(["run_trav"])
        bot.on_run_trav()
        bot._trav.verify_a5.return_value=False
        with self.assertRaisesRegex(RuntimeError,"cn_normal_exit_requires_verified_a5"):
            bot.on_end_game()
        view.save_and_exit.assert_not_called()

    def test_unverified_k3c_handoff_never_falls_back_to_town_portal(self):
        bot,_,_=fixture(["run_trav","run_pindle"])
        bot._curr_loc="trav_stairs"
        with self.assertRaisesRegex(RuntimeError,"cn_k3c_handoff_requires_verified_a5"):
            bot.on_end_run()
        bot._char.tp_town.assert_not_called()
        bot._town_manager.wait_for_tp.assert_not_called()

    def test_return_failure_never_completes_or_stays_in_town_mode(self):
        bot,_,_=fixture(["run_trav"])
        bot._trav.return_to_a5.return_value=False
        bot.on_run_trav()
        self.assertFalse(bot._cn_route_complete)
        self.assertFalse(bot._char._cn_in_town)
        self.assertIs(bot._ending_run_helper.call_args.args[0],False)

    def test_partial_cycle_cannot_normal_save_exit(self):
        bot,view,_=fixture(["run_pindle","run_trav"])
        bot.on_run_pindle()
        with self.assertRaisesRegex(RuntimeError,"cn_cycle_incomplete"):
            bot.on_end_game()
        view.save_and_exit.assert_not_called()

    def test_maintenance_outside_a5_has_no_npc_side_effects(self):
        bot,_,maintenance=fixture(["run_trav"])
        bot._curr_loc="a3_town_start"
        with self.assertRaisesRegex(RuntimeError,"cn_maintenance_requires_a5"):
            bot.on_maintenance()
        maintenance.assert_not_called()

if __name__=="__main__":
    unittest.main()
