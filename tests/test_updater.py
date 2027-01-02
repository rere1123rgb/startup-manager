"""업데이트 시험. 실행: python tests\\test_updater.py  (가짜 exe 로 실제 덮어쓰기·되돌리기까지 한다)

관리자 권한 경로(Program Files)는 사람이 [예]를 눌러야 해서 여기서 시험하지 않는다.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import updater as U  # noqa: E402

CSC = Path(r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe')
_FAKE_EXE: Path | None = None


def fake_exe() -> Path:
    global _FAKE_EXE
    if _FAKE_EXE is None:
        out = Path(tempfile.mkdtemp(prefix='sm_fake_')) / 'StartupManager.exe'
        subprocess.run([str(CSC), '/nologo', '/target:winexe', f'/out:{out}', str(HERE / 'fake_app.cs')], check=True)
        _FAKE_EXE = out
    return _FAKE_EXE


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class ManifestTest(unittest.TestCase):
    def test_parse(self):
        good = {'version': 202612021530, 'date': '2026.12.02', 'note': NOTE0,
                'app': {'url': 'https://x/a.zip', 'size': 10, 'sha256': 'a' * 64}}
        m = U.Manifest.parse(json.dumps(good))
        self.assertIsNotNone(m)
        self.assertTrue(m.newer_than(202612010000))
        self.assertFalse(m.newer_than(202612021530))
        self.assertFalse(m.newer_than(0))  # 개발용은 절대 새 판으로 보지 않음
        self.assertEqual(U.Manifest.parse(json.dumps({**good, 'note': '아무 글'})).note, U.NOTES[0])
        for bad in ('{', '[]', json.dumps({**good, 'version': 0}), json.dumps({**good, 'app': {'url': 'x'}}),
                    json.dumps({**good, 'app': {**good['app'], 'sha256': 'abc'}})):
            self.assertIsNone(U.Manifest.parse(bad), bad)

    def test_version_text(self):
        self.assertEqual(U.version_text(202612021530), '2026.12.02 15:30')
        self.assertIn('개발용', U.version_text(0))

    def test_settings_roundtrip(self):
        d = Path(tempfile.mkdtemp())
        s = U.load_settings(d)
        self.assertEqual(s, U.SETTING_DEFAULTS)
        s['update_auto'] = True
        U.save_settings(d, s)
        (d / 'settings.json').write_text(json.dumps({'update_auto': True, 'update_no_popup': 'yes', 'junk': 1}))
        s2 = U.load_settings(d)
        self.assertTrue(s2['update_auto'])
        self.assertFalse(s2['update_no_popup'])  # 형이 틀린 값은 무시


NOTE0 = U.NOTES[0]


class ServerTest(unittest.TestCase):
    """로컬 http 서버로 확인·받기."""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        (cls.root / 'pkg.zip').write_bytes(os.urandom(200_000))
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(cls.root), **k)  # noqa: E731
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        cls.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.srv.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def manifest(self, version, sha_override=None):
        z = self.root / 'pkg.zip'
        (self.root / 'version.json').write_text(json.dumps({
            'version': version, 'date': '2026.12.02', 'note': NOTE0,
            'app': {'url': f'{self.base}/pkg.zip', 'size': z.stat().st_size, 'sha256': sha_override or sha(z)}}))

    def upd(self, build=202612010000, url=None):
        return U.Updater(url=url or f'{self.base}/version.json', build=build,
                         work_dir=Path(tempfile.mkdtemp()), install_dir=Path(tempfile.mkdtemp()))

    def test_check_and_download(self):
        self.manifest(202612021530)
        u = self.upd()
        kind, m = u.check()
        self.assertEqual(kind, U.AVAILABLE)
        seen = []
        f = u.download(m.app, 'a.zip', progress=lambda g, t: seen.append(g))
        self.assertEqual(sha(f), m.app.sha256)
        self.assertEqual(seen[-1], m.app.size)
        self.assertFalse(list(u.work_dir.glob('*.part')))
        self.assertEqual(u.check()[0], U.AVAILABLE)
        self.assertEqual(self.upd(build=202612021530).check()[0], U.NONE)

    def test_bad_sha_is_discarded(self):
        self.manifest(202612021530, sha_override='0' * 64)
        u = self.upd()
        kind, m = u.check()
        with self.assertRaises(U.UpdateError):
            u.download(m.app, 'a.zip')
        self.assertFalse(list(u.work_dir.glob('a.zip*')))

    def test_cancel(self):
        self.manifest(202612021530)
        u = self.upd()
        _, m = u.check()
        with self.assertRaises(U.Cancelled):
            u.download(m.app, 'a.zip', cancelled=lambda: True)
        self.assertFalse(list(u.work_dir.glob('a.zip*')))

    def test_failed_and_disabled(self):
        self.assertEqual(self.upd(url='http://127.0.0.1:1/version.json').check()[0], U.FAILED)
        self.assertEqual(self.upd(build=0).check()[0], U.DISABLED)
        self.assertEqual(U.Updater(url='', build=1).check()[0], U.DISABLED)


class InstallTest(unittest.TestCase):
    """가짜 exe 로 실제 설치·되돌리기. 창(=이 시험이 띄운 가짜 창)과 감시를 둘 다 끄고 다시 켜는지 본다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='sm_upd_'))
        self.dest = self.tmp / 'My StartupManager'          # 설치 폴더(이름이 zip 안 폴더와 다름)
        self.dest.mkdir()
        exe = fake_exe()
        shutil.copy(exe, self.dest / 'StartupManager.exe')
        (self.dest / 'ver.txt').write_text('old')
        (self.dest / 'mode.txt').write_text('run')
        (self.dest / 'old_only.dll').write_text('x')
        # 포터블 모드 데이터
        (self.dest / 'config.json').write_text('{"items": ["mine"]}')
        (self.dest / 'settings.json').write_text('{"update_auto": true}')
        (self.dest / 'deleted').mkdir()
        (self.dest / 'deleted' / 'b.json').write_text('backup')
        self.log = self.tmp / 'calls.log'
        os.environ['SM_TEST_LOG'] = str(self.log)
        self.procs = []

    def tearDown(self):
        subprocess.run(['powershell', '-NoProfile', '-Command',
                        f"Get-CimInstance Win32_Process -Filter \"Name='StartupManager.exe'\" | "
                        f"? {{ $_.ExecutablePath -like '{self.tmp}*' }} | % {{ Stop-Process -Id $_.ProcessId -Force }}"],
                       capture_output=True)
        for p in self.procs:
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass

    def make_zip(self, mode='run', broken=False) -> Path:
        stage = self.tmp / 'zipsrc' / 'StartupManager'
        stage.mkdir(parents=True)
        shutil.copy(fake_exe(), stage / 'StartupManager.exe')
        (stage / 'ver.txt').write_text('new')
        (stage / 'mode.txt').write_text(mode)
        (stage / 'new_only.dll').write_text('n')
        (stage / '사용법.txt').write_text('한글 이름 파일', encoding='utf-8-sig')
        z = self.tmp / 'pkg.zip'
        if broken:
            z.write_bytes(b'PK\x03\x04 not a zip')
        else:
            shutil.make_archive(str(z.with_suffix('')), 'zip', root_dir=stage.parent, base_dir=stage.name)
        return z

    def start_fake(self, *args):
        p = subprocess.Popen([str(self.dest / 'StartupManager.exe'), *args])
        self.procs.append(p)
        return p

    def run_install(self, z: Path, with_watch=True, timeout=90):
        gui = self.start_fake('--tray')          # 업데이트를 시작한 창 흉내
        watch = self.start_fake('--launch') if with_watch else None
        other = self.tmp / 'other'               # 다른 폴더 복사본은 끄면 안 됨
        other.mkdir()
        shutil.copy(fake_exe(), other / 'StartupManager.exe')
        other_p = subprocess.Popen([str(other / 'StartupManager.exe'), '--other'])
        self.procs.append(other_p)
        time.sleep(1.0)
        u = U.Updater(url='x', build=1, work_dir=self.tmp / 'work', install_dir=self.dest)
        helper = u.launch_installer(z, tray=True, wait_pid=gui.pid)
        time.sleep(1.5)
        gui.kill()                                # 창이 스스로 닫히는 것 흉내
        helper.wait(timeout=timeout)              # launch.ps1 이 끝날 때까지(정상이면 새 판을 20초 지켜본 뒤)
        time.sleep(1.0)
        self.assertIsNone(other_p.poll(), '다른 폴더 복사본이 꺼짐')
        result = self.tmp / 'work' / 'install.result'
        return (result.read_text().strip() if result.exists() else ''), self._calls()

    def _calls(self):
        return self.log.read_text(encoding='utf-8', errors='replace') if self.log.exists() else ''

    def assert_data_kept(self):
        self.assertEqual((self.dest / 'config.json').read_text(), '{"items": ["mine"]}')
        self.assertEqual((self.dest / 'settings.json').read_text(), '{"update_auto": true}')
        self.assertEqual((self.dest / 'deleted' / 'b.json').read_text(), 'backup')

    def test_ok(self):
        r, calls = self.run_install(self.make_zip('run'))
        self.assertEqual(r, 'ok', self.tmp)
        self.assertEqual((self.dest / 'ver.txt').read_text(), 'new')
        self.assertTrue((self.dest / 'new_only.dll').exists())
        self.assertTrue((self.dest / '사용법.txt').exists())
        self.assertIn('new --tray --updated', calls)
        self.assertIn('new --watch', calls)
        self.assert_data_kept()

    def test_ok_without_watcher(self):
        r, calls = self.run_install(self.make_zip('run'), with_watch=False)
        self.assertEqual(r, 'ok')
        self.assertIn('new --tray --updated', calls)
        self.assertNotIn('--watch', calls)

    def test_crash_rolls_back(self):
        r, calls = self.run_install(self.make_zip('crash'))
        self.assertEqual(r, 'restored', self.tmp)
        self.assertEqual((self.dest / 'ver.txt').read_text(), 'old')
        self.assertFalse((self.dest / 'new_only.dll').exists(), '새 판에만 있던 파일이 남음')
        self.assertTrue((self.dest / 'old_only.dll').exists())
        self.assertIn('old --tray --update-failed', calls)
        self.assertIn('old --watch', calls)
        self.assert_data_kept()

    def hold(self, name):
        """다른 프로그램이 설치 폴더의 DLL 을 불러 쓰고 있는 상태를 만든다(덮어쓰기·지우기가 막힌다)."""
        shutil.copy(r'C:\Windows\System32\version.dll', self.dest / name)
        p = subprocess.Popen([sys.executable, '-c', 'import ctypes,sys,time; ctypes.WinDLL(sys.argv[1]); print(1,flush=True); time.sleep(300)',
                              str(self.dest / name)], stdout=subprocess.PIPE)
        self.procs.append(p)
        p.stdout.readline()
        with self.assertRaises(OSError):
            open(self.dest / name, 'r+b')
        return p

    def zip_with(self, files, mode='run'):
        z = self.make_zip(mode)
        with zipfile.ZipFile(z, 'a') as f:
            for name, data in files.items():
                f.writestr('StartupManager/' + name, data)
        return z

    def test_dll_in_use_by_another_program(self):
        """똑같은 DLL 은 그대로 두고, 바뀐 DLL 은 비켜 두고 바꾼다. 쓰고 있던 프로그램은 계속 돈다."""
        same, changed = self.hold('same.dll'), self.hold('changed.dll')
        z = self.zip_with({'same.dll': (self.dest / 'same.dll').read_bytes(), 'changed.dll': b'new dll'})
        r, calls = self.run_install(z)
        self.assertEqual(r, 'ok', self.tmp)
        self.assertEqual((self.dest / 'changed.dll').read_bytes(), b'new dll')
        self.assertEqual((self.dest / 'ver.txt').read_text(), 'new')
        self.assertIn('new --tray --updated', calls)
        self.assertEqual([same.poll(), changed.poll()], [None, None])
        self.assertEqual(len(list(self.dest.glob('same.dll*'))), 1)
        self.assertIn('used by python', (self.tmp / 'work' / 'install.log').read_text(encoding='utf-8-sig'))
        self.assert_data_kept()

    def test_dll_in_use_rolls_back(self):
        self.hold('changed.dll')
        was = (self.dest / 'changed.dll').read_bytes()
        r, calls = self.run_install(self.zip_with({'changed.dll': b'new dll'}, 'crash'))
        self.assertEqual(r, 'restored', self.tmp)
        self.assertEqual((self.dest / 'changed.dll').read_bytes(), was)
        self.assertEqual((self.dest / 'ver.txt').read_text(), 'old')
        self.assertFalse((self.dest / 'new_only.dll').exists())
        self.assertIn('old --tray --update-failed', calls)
        self.assert_data_kept()

    def test_broken_zip(self):
        r, calls = self.run_install(self.make_zip(broken=True))
        self.assertEqual(r, 'failed')
        self.assertEqual((self.dest / 'ver.txt').read_text(), 'old')
        self.assertIn('old --tray --update-failed', calls)
        self.assert_data_kept()


if __name__ == '__main__':
    unittest.main(verbosity=2)
