"""창 닫기(실제 창으로), 인터넷 연결 뒤 켜기, 새 자동 실행 찾기, 내보내기·가져오기 시험.
실제 설정·기록 파일은 건드리지 않는다(임시 폴더). 창 시험은 작은 창이 잠깐 떴다 닫힌다."""
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402

FAKE = '''
import sys, tkinter as tk
mode = sys.argv[1]
r = tk.Tk(); r.title("SM fake"); r.geometry("240x120+20+20")
def close():
    if mode == "quit": r.destroy()
    elif mode == "stay": pass
    else: r.withdraw()
r.protocol("WM_DELETE_WINDOW", close)
if mode == "splash":            # 로딩 화면(제목 줄 없음) 5초 뒤 진짜 창
    r.withdraw(); s = tk.Toplevel(r); s.geometry("200x80+20+20")
    s.overrideredirect(True)
    s.protocol("WM_DELETE_WINDOW", r.destroy)
    r.after(5000, lambda: (s.destroy(), r.deiconify()))
r.after(45000, r.destroy)
r.mainloop()
'''


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for name, f in (('CONFIG_PATH', 'config.json'), ('LASTRUN_PATH', 'last_run.json'), ('LOG_PATH', 'l.log'),
                        ('KNOWN_PATH', 'known.json')):
            p = mock.patch.object(core, name, self.d / f)
            p.start()
            self.addCleanup(p.stop)


class CloseTest(Base):
    def test_close(self):
        want = {'tray': 'closed', 'quit': 'quit', 'splash': 'closed', 'stay': 'failed'}
        got, alive, items = {}, {}, {}

        def one(mode):
            script = self.d / f'fake_{mode}.py'
            script.write_text(FAKE, encoding='utf-8')
            it = items[mode] = core.Item(name=mode, path=sys.executable, args=f'"{script}" {mode}', window='closed')
            proc = subprocess.Popen([sys.executable, str(script), mode])
            try:
                got[mode] = core.close_to_tray(it, mode, wait_seconds=25, hold_seconds=6)
                alive[mode] = proc.poll() is None and not core.visible_windows({proc.pid})
            finally:
                proc.kill()
                proc.wait()

        ts = [threading.Thread(target=one, args=(m,)) for m in want]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(got, want)
        self.assertEqual(alive, {'tray': True, 'quit': False, 'splash': True, 'stay': False})
        self.assertEqual(core._CLOSE_QUITS, {items['quit'].id})  # 꺼지는 프로그램은 다시 닫지 않음


class NetTest(Base):
    def test_state_real(self):
        self.assertIn(core.net_state(), (0, 1, 2))

    def test_logon_waits(self):
        """인터넷이 없으면 다른 항목을 먼저 켜고, 연결되면 켠다. 회사망(1)은 5분 뒤 켠다."""
        I = core.Item
        core.save_items([I(name='메신저', path='m.exe', wait_net=True), I(name='다른', path='o.exe')])
        got, net, handed = [], [0], []
        with mock.patch.object(core, 'net_state', lambda: net[0]), \
                mock.patch.object(core, 'LAUNCHER_MUTEX', 'Local\\StartupManagerNetTest'), \
                mock.patch.object(core, 'find_pids', lambda it: []), \
                mock.patch.object(core, 'launch_item', lambda it, w=None: got.append(it.name) or '켬'), \
                mock.patch.object(core, 'watch_loop', lambda r, p=None, s=None: handed.extend(p)), \
                mock.patch.object(core.time, 'sleep', lambda s: None):
            core.run_all()
            self.assertEqual(got, ['다른'])
            w, rec, t0 = core.WakeWatcher(), {'items': {}}, time.time()
            for state, later, want in ((0, 9999, 1), (1, 100, 1), (2, 100, 2)):
                net[0] = state
                with mock.patch.object(core.time, 'time', lambda: t0 + later):
                    core._pending_step(w, handed, rec)
                self.assertEqual(len(got), want, (state, later))
            self.assertEqual(handed, [])
            self.assertTrue(core.net_ready(0))
            net[0] = 1
            self.assertFalse(core.net_ready(10))
            self.assertTrue(core.net_ready(301))


class NewsTest(Base):
    def test_new(self):
        def E(name, src='run_hkcu', on=True, **k):
            return core.Entry(key=f'{src}:{name}', source=src, name=name, command='', enabled=on, running=None, **k)
        base = [E('옛것'), E('꺼짐', on=False), E('x', 'managed')]
        self.assertEqual(core.new_autostarts(base), [])  # 처음엔 모두 본 것으로
        now = base + [E('새것'), E('새꺼짐', on=False), E('작업', 'task', opts='로그인할 때'), E('매일작업', 'task', opts='매일'),
                      E(core.LAUNCHER_TASK, 'task', opts='로그인할 때'), E('옮김', adopted_by='z')]
        self.assertEqual([e.name for e in core.new_autostarts(now)], ['새것', '작업'])
        self.assertEqual(len(core.new_autostarts(now)), 2)  # 답하기 전에는 계속
        core.add_known(e.key for e in core.new_autostarts(now))
        self.assertEqual(core.new_autostarts(now), [])
        now[4] = E('새꺼짐')  # 사용자가 직접 켠 것은 알리지 않음
        self.assertEqual(core.new_autostarts(now), [])


class ExportTest(Base):
    def test_roundtrip(self):
        home = str(Path.home())
        I = core.Item
        src = [I(name=core.SELF_ITEM_NAME, path='a.exe'),
               I(name='메신저', path=home + '\\App\\m.exe', args=f'"{home}\\x.ini"', days=[5, 6], hours='09:00-18:00', wake=True, window='closed',
                 wait_net=True, origin={'source': 'run_hkcu', 'name': '이 PC 에 없는 항목'}),
               I(name='게임', type='steam', appid=10), I(name='이웃', path=home + 'x\\n.exe')]
        core.save_items(src)
        f = self.d / '내보내기.json'
        self.assertEqual(core.export_items(f), 3)
        text = f.read_text(encoding='utf-8')
        self.assertIn('%USERPROFILE%\\\\App', text)
        self.assertEqual(text.count('%USERPROFILE%'), 2)
        self.assertEqual(core.split_import(core.read_export(f))[0], [])  # 이미 다 있음
        core.save_items([src[0], src[2]])
        new, skip = core.split_import(core.read_export(f))
        self.assertEqual(([i.name for i in new], [i.name for i in skip]), (['메신저', '이웃'], ['게임']))
        core.import_items(new)
        got = core.load_items()
        self.assertEqual([i.name for i in got], [core.SELF_ITEM_NAME, '게임', '메신저', '이웃'])
        m = dict(got[2].__dict__)
        self.assertIsNone(m.pop('origin'))
        want = dict(src[1].__dict__)
        want.pop('origin')
        self.assertEqual(m, want)

    def test_bad(self):
        f = self.d / 'b.json'
        for t in ('x', '[]', '{"items":[]}', json.dumps({'app': 'StartupManager', 'items': [{'name': 3}]})):
            f.write_text(t, encoding='utf-8')
            with self.assertRaises(ValueError):
                core.read_export(f)
        f.write_text(json.dumps({'app': 'StartupManager', 'items': [
            {'name': 'a', 'delay': 'x', 'days': [9], 'origin': 'q', '모름': 1}, {'name': 'b', 'type': '이상'}]}), encoding='utf-8')
        items = core.read_export(f)
        self.assertEqual([(i.name, i.delay, i.days, i.origin) for i in items], [('a', 0, [], None)])


if __name__ == '__main__':
    unittest.main()
