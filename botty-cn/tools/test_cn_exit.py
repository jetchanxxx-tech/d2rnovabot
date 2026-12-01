import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
p=Path('src/utils/restart.py')
fn=next(n for n in ast.parse(p.read_text(encoding="utf-8")).body if isinstance(n,ast.FunctionDef) and n.name=='safe_exit')
kill=Mock(); exit=Mock()
ns={'Config':lambda:SimpleNamespace(cn={'enabled':True}), 'kill_game':kill, 'os':SimpleNamespace(_exit=exit)}
exec(compile(ast.Module(body=[fn],type_ignores=[]),str(p),'exec'),ns)
ns['safe_exit'](1)
assert not kill.called, 'CN fail limit must not kill the user game'

source=Path('src/bot.py')
cls=next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n,ast.ClassDef) and n.name=='Bot')
fn=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='on_end_game')
paused=[]
def save_exit():
    assert paused == [True], 'Health monitor must pause before save/exit hides merc portrait'
    raise StopIteration('exit boundary verified')
ns={'Config':lambda:SimpleNamespace(cn={'enabled':True},general={'info_screenshots':False}), 'set_pause_state':lambda state:paused.append(state), 'view':SimpleNamespace(save_and_exit=save_exit)}
exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),'exec'),ns)
try:
    ns['on_end_game'](SimpleNamespace(_cn_cycle=SimpleNamespace(completed=True,routes=('run_pindle',))))
except StopIteration:
    pass

# The software cursor previously covered the Chinese Save/Exit label after loot.
source=Path('src/ui/view.py')
fn=next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n,ast.FunctionDef) and n.name=='save_and_exit')
moved=[]
def detect_exit(obj):
    assert moved == [(1050,650)], 'Move cursor off the menu before matching Chinese text'
    return SimpleNamespace(valid=True)
ns={'Config':lambda:SimpleNamespace(cn={'enabled':True}),
    'mouse':SimpleNamespace(move=lambda *p:moved.append(p),click=Mock()),
    'convert_screen_to_monitor':lambda p:p,'wait':Mock(),
    'detect_screen_object':detect_exit,
    'ScreenObjects':SimpleNamespace(SaveAndExit='exit',InGame='game'),
    'select_screen_object_match':Mock(),'wait_until_hidden':Mock(return_value=True)}
exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),'exec'),ns)
assert ns['save_and_exit']() is True
print('CN exit safety and cursor regression passed')

# Emergency F12 can interrupt a material Ctrl-click; never leave Ctrl held.
import sys
source=Path("src/main.py")
fn=next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n,ast.FunctionDef) and n.name=="on_exit")
kb=Mock(); mouse=Mock(); exited=Mock()
original=sys.modules.get("utils.custom_mouse")
sys.modules["utils.custom_mouse"]=SimpleNamespace(mouse=mouse)
ns={"Config":lambda:SimpleNamespace(char={"show_items":"alt","stand_still":"shift"}),
    "Logger":Mock(),"screen":Mock(),"keyboard":kb,"restore_d2r_window_visibility":Mock(),"os":SimpleNamespace(_exit=exited)}
try:
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),"exec"),ns)
    ns["on_exit"]()
finally:
    if original is None:
        del sys.modules["utils.custom_mouse"]
    else:
        sys.modules["utils.custom_mouse"]=original
assert "ctrl" in [call.args[0] for call in kb.release.call_args_list], "Emergency stop left Ctrl held"
print("CN emergency stop releases Ctrl")
