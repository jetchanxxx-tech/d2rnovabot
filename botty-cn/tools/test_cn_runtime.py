"""CN configuration compatibility; no capture, hooks or game input."""
from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from config import Config
from logger import Logger


class PortableConfigTests(unittest.TestCase):
    def test_windows_environment_path_in_custom_ini(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            shutil.copytree(ROOT / 'config', target / 'config')
            shutil.copytree(ROOT / 'assets', target / 'assets')
            path = target / 'config/custom.ini'
            text = path.read_text(encoding='utf-8-sig')
            import re
            text = re.sub(r'(?m)^saved_games_folder=.*$', r'saved_games_folder=%USERPROFILE%\\Saved Games\\Diablo II Resurrected (CN)', text)
            path.write_text(text, encoding='utf-8')
            old = Path.cwd()
            old_log = Logger._current_log_file_path
            try:
                os.chdir(target)
                (target / 'log').mkdir(exist_ok=True)
                Logger._current_log_file_path = str(target / 'log/test.log')
                Config._instance = None
                Config.data_loaded = False
                with patch.dict(os.environ, USERPROFILE=r'C:\Users\PortableUser'):
                    config = Config()
                    self.assertEqual(config.general['saved_games_folder'], r'C:\Users\PortableUser\Saved Games\Diablo II Resurrected (CN)')
                    self.assertTrue(config.cn['enabled'])
                    self.assertEqual(config.char['type'], 'nova_sorc')
            finally:
                os.chdir(old)
                Logger._current_log_file_path = old_log
                for handler in list(Logger.logger.handlers if Logger.logger else []):
                    handler.close()
                    Logger.logger.removeHandler(handler)
                Logger.logger = None
                Config._instance = None
                Config.data_loaded = False


if __name__ == '__main__':
    unittest.main()
