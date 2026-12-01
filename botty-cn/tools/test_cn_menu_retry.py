"""Every real Play click, including nested retry, must verify identity."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]


class MenuIdentityRetry(unittest.TestCase):
    def fixture(self):
        source=ROOT/"src/ui/main_menu.py"
        tree=ast.parse(source.read_text(encoding="utf-8"))
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="start_game")
        objects=SimpleNamespace(PlayBtn="play",Loading="load",ServerError="server")
        def visible(kind):return False if kind=="load" else True
        identity=Mock(side_effect=[True,RuntimeError("identity changed")])
        click=Mock()
        ns={"time":SimpleNamespace(time=lambda:0),"Config":lambda:SimpleNamespace(general={"difficulty":"hell"},cn={"enabled":True}),
            "Logger":Mock(),"_play_active":lambda m:True,"detect_screen_object":Mock(return_value=SimpleNamespace(valid=True)),
            "ScreenObjects":objects,"select_screen_object_match":click,"keyboard":Mock(),"wait":Mock(),
            "is_visible":visible,"loading":SimpleNamespace(check_for_black_screen=lambda:False),"error_screens":Mock(),
            "character_select":SimpleNamespace(verify_cn_character=identity)}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),"exec"),ns)
        return ns["start_game"],identity,click

    def test_retry_never_clicks_for_changed_identity(self):
        fn,identity,click=self.fixture()
        with self.assertRaisesRegex(RuntimeError,"identity changed"):
            fn()
        self.assertEqual(identity.call_count,2)
        self.assertEqual(click.call_count,1)

    def test_initial_unproven_identity_never_clicks(self):
        fn,identity,click=self.fixture()
        identity.side_effect=RuntimeError("identity unknown")
        with self.assertRaisesRegex(RuntimeError,"identity unknown"):
            fn()
        click.assert_not_called()

if __name__=="__main__":unittest.main()
