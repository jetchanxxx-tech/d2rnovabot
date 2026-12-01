"""Startup regression tests without importing input hooks or game modules."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

SOURCE = Path(__file__).resolve().parents[1] / 'src/main.py'


def load_function(name, namespace):
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(SOURCE), 'exec'), namespace)
    return namespace[name]


class Startup(unittest.TestCase):
    def test_waits_for_client_origin_before_start(self):
        screen = MagicMock()
        screen.get_offset_state.side_effect = [False, True]
        controllers = SimpleNamespace(game=MagicMock(is_running=False), debugger=MagicMock())
        controllers.game.start.side_effect = lambda: self.assertEqual(screen.get_offset_state.call_count, 2)
        fn = load_function('start_or_pause_bot', {'Controllers': object, 'screen': screen, 'time': SimpleNamespace(monotonic=lambda: 0, sleep=lambda _: None)})
        fn(controllers)
        controllers.game.start.assert_called_once()

    def test_missing_window_never_starts_controller(self):
        screen = MagicMock()
        screen.get_offset_state.return_value = False
        clock = SimpleNamespace(monotonic=MagicMock(side_effect=[0, 11]), sleep=MagicMock())
        controllers = SimpleNamespace(game=MagicMock(is_running=False), debugger=MagicMock())
        fn = load_function('start_or_pause_bot', {'Controllers': object, 'screen': screen, 'time': clock})
        with self.assertRaisesRegex(RuntimeError, 'window_not_ready'):
            fn(controllers)
        controllers.game.start.assert_not_called()

    def test_explicit_start_does_not_wait_for_hotkey(self):
        config = MagicMock()
        config.cn = {'enabled': True}
        config.advanced_options = {key: key for key in ('auto_settings_key','graphic_debugger_key','restore_settings_from_backup_key','settings_backup_key','resume_key','exit_key')}
        config.advanced_options['logg_lvl'] = 'debug'
        keyboard = MagicMock()
        start = MagicMock()
        ns = {name: MagicMock() for name in ('Controllers', 'GameController', 'GraphicDebuggerController', 'Logger', 'logging', 'startup_checks', 'BeautifulTable', 'os', 'adjust_settings', 'start_or_stop_graphic_debugger', 'restore_settings_from_backup', 'backup_settings', 'on_exit')}
        ns.update(Config=lambda: config, keyboard=keyboard, start_or_pause_bot=start, __version__='test')
        fn = load_function('main', ns)
        fn(auto_start=True)
        start.assert_called_once()
        keyboard.wait.assert_called_once()


if __name__ == '__main__':
    unittest.main()

