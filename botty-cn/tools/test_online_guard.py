"""Exercise the actual upstream function AST without importing Windows/input code."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src/ui/character_select.py'


class OnlineOnly(unittest.TestCase):
    def call(self, valid, name):
        tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'save_char_online_status')
        match = SimpleNamespace(valid=valid, name=name)
        log = SimpleNamespace(debug=lambda *a: None, error=lambda *a: None)
        ns = {'detect_screen_object': lambda *a: match, 'ScreenObjects': SimpleNamespace(OnlineStatus=None),
              'online_active': lambda m: m.name == 'CHARACTER_STATE_ONLINE', 'Logger': log,
              'online_character': None}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(SOURCE), 'exec'), ns)
        ns['save_char_online_status']()
        return ns['online_character']

    def test_online_accepted(self):
        self.assertIs(self.call(True, 'CHARACTER_STATE_ONLINE'), True)

    def test_offline_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'online_character_required'):
            self.call(True, 'CHARACTER_STATE_OFFLINE')

    def test_unknown_refused(self):
        with self.assertRaisesRegex(RuntimeError, 'online_status_unproven'):
            self.call(False, None)


if __name__ == '__main__':
    unittest.main()
