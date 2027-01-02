"""켠 프로그램에 배포본 환경이 넘어가지 않는지. 실행: python tests\\test_childenv.py"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import childenv as C  # noqa: E402

BASE = r'C:\App\_internal'
ENV = {'QT_PLUGIN_PATH': BASE + r'\PyQt6\Qt6\plugins', 'QML2_IMPORT_PATH': BASE + r'\PyQt6\Qt6\qml', '_PYI_ARCHIVE_FILE': r'C:\App\a.exe',
       'PATH': ';'.join([BASE, BASE.upper() + r'\pywin32_system32', r'C:\App\_internal2', r'C:\Windows']), 'OTHER': r'C:\Windows', 'EMPTY_OK': ''}


class Test(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(C.clean_env(ENV, BASE), {'PATH': r'C:\App\_internal2;C:\Windows', 'OTHER': r'C:\Windows', 'EMPTY_OK': ''})

    def test_users_own_qt_path_stays(self):
        self.assertEqual(C.clean_env({'QT_PLUGIN_PATH': r'D:\qt'}, BASE), {'QT_PLUGIN_PATH': r'D:\qt'})

    def test_outside_puts_back(self):
        with mock.patch.dict(os.environ, {k: v for k, v in ENV.items() if v}), mock.patch.object(sys, '_MEIPASS', BASE, create=True):
            before = dict(os.environ)
            with self.assertRaises(ValueError), C.outside():
                self.assertNotIn('QT_PLUGIN_PATH', os.environ)
                self.assertNotIn(BASE, os.environ['PATH'].split(';'))
                raise ValueError
            self.assertEqual(dict(os.environ), before)
        C.ctypes.windll.kernel32.SetDllDirectoryW(None)

    def test_source_run_untouched(self):
        self.assertEqual(C.child_env(), dict(os.environ))


if __name__ == '__main__':
    unittest.main(verbosity=2)
