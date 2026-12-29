"""화면 설정 저장·읽기 시험: 다른 프로그램이 파일을 잡고 있거나 파일이 깨져도 설정을 잃지 않는지."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import win32con
import win32file

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import updater as U  # noqa: E402


class SettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.p = self.d / 'settings.json'

    def save(self, scale):
        U.save_settings(self.d, {**U.SETTING_DEFAULTS, 'ui_scale': scale})

    def lock(self, seconds, path=None):
        """백신처럼 파일을 혼자 잡고 있는다."""
        h = win32file.CreateFile(str(path or self.p), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
        t = threading.Timer(seconds, h.Close)
        t.start()
        self.addCleanup(t.join)

    def log(self):
        f = self.d / 'launcher.log'
        return f.read_text(encoding='utf-8') if f.exists() else ''

    def test_first_run(self):
        self.assertEqual(U.load_settings(self.d), U.SETTING_DEFAULTS)
        self.assertEqual(self.log(), '')

    def test_short_lock(self):
        self.save(100)
        self.lock(0.25)
        self.save(70)
        self.lock(0.25)
        self.assertEqual(U.load_settings(self.d)['ui_scale'], 70)
        self.assertEqual(self.log(), '')

    def test_long_lock(self):
        self.save(100)
        self.lock(3)
        with self.assertRaises(OSError):
            self.save(70)
        self.assertEqual(U.load_settings(self.d)['ui_scale'], 70)  # 여벌에서 읽음
        self.assertIn('저장하지 못함', self.log())
        self.assertIn('읽지 못함', self.log())

    def test_broken_file(self):
        self.save(70)
        for bad in ('', '{"ui_sc', '[]'):
            self.p.write_text(bad, encoding='utf-8')
            self.assertEqual(U.load_settings(self.d)['ui_scale'], 70, bad)

    def test_old_version_file(self):
        self.p.write_text(json.dumps({'ui_scale': 70}), encoding='utf-8')
        self.assertEqual(U.load_settings(self.d)['ui_scale'], 70)


if __name__ == '__main__':
    unittest.main()
