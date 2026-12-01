import ast
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"botty-cn/src"))
ROOT=Path(__file__).resolve().parents[1]


def function(relative, cls_name, name, namespace):
    tree=ast.parse((ROOT/relative).read_text(encoding="utf-8"))
    parent=tree if cls_name is None else next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==cls_name)
    fn=next(n for n in parent.body if isinstance(n,ast.FunctionDef) and n.name==name)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(relative),"exec"),namespace)
    return namespace[name]


@pytest.mark.parametrize("location",[None,"town","a3_town_start","a4_town_start","a1_stash"])
def test_maintenance_outside_a5_refuses_before_any_input(location):
    from d2rbot.model import Unsafe
    common=SimpleNamespace(close=Mock())
    ns={"Unsafe":Unsafe,"common":common}
    require=function("botty-cn/src/cn_maintenance.py","CNMaintenance","_require_a5",ns)
    run=function("botty-cn/src/cn_maintenance.py","CNMaintenance","run",ns)
    service=SimpleNamespace(bot=SimpleNamespace(_curr_loc=location))
    service._require_a5=lambda:require(service)
    with pytest.raises(Unsafe,match="requires_a5"):
        run(service)
    common.close.assert_not_called()


def create_fixture():
    character=SimpleNamespace(verify_cn_character=Mock(return_value=True))
    menu=SimpleNamespace(start_game=Mock(return_value=True))
    view=SimpleNamespace(move_to_corpse=Mock())
    stop=Mock(side_effect=RuntimeError("stopped"))
    ns={"Config":lambda:SimpleNamespace(cn={"enabled":True}),"character_select":character,
        "main_menu":menu,"view":view,"Logger":Mock(),"safe_exit":stop,
        "wait_until_visible":Mock(return_value=SimpleNamespace(valid=True,name="MAIN_MENU_TOP_LEFT")),
        "ScreenObjects":SimpleNamespace(MainMenu="menu")}
    fn=function("botty-cn/src/bot.py","Bot","on_create_game",ns)
    bot=SimpleNamespace(trigger_or_stop=Mock(),restart_or_exit=Mock())
    return fn,bot,character,menu,view,stop


def test_identity_failure_never_clicks_play():
    fn,bot,character,menu,view,stop=create_fixture()
    character.verify_cn_character.side_effect=RuntimeError("changed")
    with pytest.raises(RuntimeError,match="stopped"):
        fn(bot)
    stop.assert_called_once_with(1)
    menu.start_game.assert_not_called()
    bot.trigger_or_stop.assert_not_called()


def test_failed_game_creation_never_enters_town_workflow():
    fn,bot,character,menu,view,stop=create_fixture()
    menu.start_game.return_value=False
    with pytest.raises(RuntimeError,match="cn_create_game_failed"):
        fn(bot)
    view.move_to_corpse.assert_not_called()
    bot.trigger_or_stop.assert_not_called()


def test_console_trav_preflight_precedes_controllers_and_hooks(monkeypatch):
    import cn_trav
    cfg=SimpleNamespace(cn={"enabled":True},routes_order=["run_trav"])
    controllers=Mock()
    ns={"Config":lambda:cfg,"Controllers":controllers,"os":SimpleNamespace(makedirs=Mock(side_effect=AssertionError("preflight must run first")))}
    fn=function("botty-cn/src/main.py",None,"main",ns)
    monkeypatch.setattr(cn_trav.WaypointCalibration,"load",Mock(side_effect=ValueError("missing calibration")))
    with pytest.raises(ValueError,match="missing calibration"):
        fn()
    controllers.assert_not_called()


def test_identity_failure_inside_game_creation_stops_worker():
    fn,bot,character,menu,view,stop=create_fixture()
    menu.start_game.side_effect=RuntimeError("identity changed on retry")
    with pytest.raises(RuntimeError,match="stopped"):
        fn(bot)
    stop.assert_called_once_with(1)
    view.move_to_corpse.assert_not_called()
    bot.trigger_or_stop.assert_not_called()
