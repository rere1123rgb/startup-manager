"""켜는 요일 시험. 실제 설정·기록 파일은 건드리지 않는다(임시 폴더)."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402


def fake_now(day):  # 2026-12-28 은 월요일
    class D(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 28 + day, 9, 0) if day < 4 else cls(2027, 1, day - 3, 9, 0)
    return mock.patch.object(core.dt, 'datetime', D)


class Stop(BaseException):
    pass


class DaysTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        for name, f in (('CONFIG_PATH', 'config.json'), ('LASTRUN_PATH', 'last_run.json'), ('LOG_PATH', 'l.log')):
            p = mock.patch.object(core, name, d / f)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(core, 'LAUNCHER_MUTEX', 'Local\\StartupManagerDaysTest')
        p.start()
        self.addCleanup(p.stop)

    def logon(self, day):
        """그 요일에 로그온했을 때 켠 항목 이름들."""
        got, slept = [], []
        with fake_now(day), mock.patch.object(core, 'launch_item', lambda it, w=None: got.append(it.name) or '켬'), \
                mock.patch.object(core, 'watch_loop', lambda r, p=None, s=None: None), \
                mock.patch.object(core.time, 'sleep', slept.append):
            core.run_all()
        return got, slept

    def test_logon(self):
        I = core.Item
        core.save_items([I(name=core.SELF_ITEM_NAME, days=[5]), I(name='매일'), I(name='주말', days=[5, 6], delay=99),
                         I(name='평일', days=[0, 1, 2, 3, 4]), I(name='꺼둠', days=[0], enabled=False)])
        me = core.SELF_ITEM_NAME
        for day in range(7):
            got, slept = self.logon(day)
            self.assertEqual(got, [me, '매일', '주말' if day >= 5 else '평일'], day)
            self.assertEqual(99 in slept, day >= 5)  # 안 켜는 날은 지연도 기다리지 않음

    def test_old_config(self):
        core.CONFIG_PATH.write_text(json.dumps({'items': [{'name': 'x', 'id': 'a'}]}), encoding='utf-8')
        self.assertTrue(all(core.load_items()[0].runs_on(d) for d in range(7)))

    def test_watch(self):
        core.save_items([core.Item(name='주말', path='x.exe', days=[5, 6], restart=True)])
        for day, want in ((4, 0), (5, 1)):
            calls = []
            with fake_now(day), mock.patch.object(core, '_watch_one', lambda it, st: calls.append(1) or ''), \
                    mock.patch.object(core.time, 'sleep', side_effect=Stop):
                with self.assertRaises(Stop):
                    core.watch_loop({'items': {}})
            self.assertEqual(len(calls), want, day)

    def wake(self, day, items, running=(), secs=200):
        """그 요일에 절전에서 깨어났을 때 켠 (항목, 깨어난 뒤 초)."""
        core.save_items(items)
        got, clock, w, q = [], [0], core.WakeWatcher(), []
        self.assertTrue(w.ok)
        w._on_event(None, w.RESUME_AUTO, None)
        w._on_event(None, w.RESUME_USER, None)
        with fake_now(day), mock.patch.object(core.time, 'time', lambda: clock[0]), \
                mock.patch.object(core, 'find_pids', lambda it: [1] if it.name in running else []), \
                mock.patch.object(core, 'launch_item', lambda it, w=None: got.append((it.name, clock[0])) or '켬'):
            rec = {'items': {}}
            for clock[0] in range(0, secs, 5):
                core._pending_step(w, q, rec)
        return got, rec

    def test_wake(self):
        def I(name, **k):
            return core.Item(name=name, path=name + '.exe', **k)
        items = [I(core.SELF_ITEM_NAME, wake=True), I('기본'), I('주말', wake=True, days=[5, 6]),
                 I('매일', wake=True, delay=30), I('꺼둠', wake=True, enabled=False),
                 I('모름', wake=True, process='-'), I('켜짐', wake=True)]
        self.assertEqual(self.wake(5, items, ['켜짐'])[0], [('주말', 0), ('매일', 30)])
        got, rec = self.wake(2, items, ['켜짐'])
        self.assertEqual(got, [('매일', 30)])
        self.assertEqual(core.result_text(rec['items'][items[3].id]['result']), '절전에서 깨어나 실행됨')

    def test_wake_waits_for_user(self):
        w = core.WakeWatcher()
        self.assertFalse(w.woke())
        with mock.patch.object(w, '_input_since', lambda t: False):
            w._on_event(None, w.RESUME_AUTO, None)
            self.assertFalse(w.woke())      # 저절로 깨어남: 기다림
            w._on_event(None, w.RESUME_USER, None)
            self.assertTrue(w.woke())
            self.assertFalse(w.woke())      # 한 번만
        w._on_event(None, w.RESUME_AUTO, None)
        with mock.patch.object(w, '_input_since', lambda t: True):
            self.assertTrue(w.woke())

    def test_hours(self):
        D = dt.datetime
        def at(hours, days, *when):
            return core.Item(name='x', path='x.exe', hours=hours, days=days).runs_at(D(2027, 1, *when))
        # 2027-01-01 은 금요일
        for h, days, when, want in (
                ('09:00-18:00', [], (1, 9, 0), 1), ('09:00-18:00', [], (1, 8, 59), 0), ('09:00-18:00', [], (1, 18, 0), 0),
                ('09:00-18:00', [4], (2, 10, 0), 0), ('', [4], (1, 0, 0), 1), ('', [4], (1, 23, 59), 1), ('', [4], (2, 0, 0), 0),
                ('22:00-02:00', [4], (1, 23, 0), 1), ('22:00-02:00', [4], (2, 1, 0), 1),   # 토요일 새벽은 금요일 몫
                ('22:00-02:00', [4], (1, 1, 0), 0), ('22:00-02:00', [4], (2, 23, 0), 0), ('22:00-00:00', [], (1, 23, 59), 1),
                ('이상', [], (1, 3, 0), 1), ('09:00-09:00', [], (1, 3, 0), 1)):
            self.assertEqual(at(h, days, *when), bool(want), (h, days, when))
        self.assertTrue(core.Item(name=core.SELF_ITEM_NAME, hours='09:00-10:00').runs_at(D(2027, 1, 1, 20)))
        self.assertEqual(core.when_opts_text(core.Item(name='x', days=[0, 1, 2, 3, 4], hours='09:00-18:00')), '평일만 09:00~18:00')

    def test_hours_start(self):
        """미리 로그온해 두면 시작 시간에 한 번 켠다. 며칠 켜 두면 날마다, 설정을 막 바꾼 때는 켜지 않는다."""
        D = dt.datetime
        it = core.Item(name='x', path='x.exe', hours='09:00-18:00')
        def run(*times):
            got, seen, q = [], {}, []
            for when in times:
                core.save_items([it])
                core._hours_step(seen, q, when)
                if q:
                    got.append(when)
                    q.clear()
            return got
        a = [D(2027, 1, 1, 8), D(2027, 1, 1, 9), D(2027, 1, 1, 12), D(2027, 1, 1, 20), D(2027, 1, 2, 8), D(2027, 1, 2, 10)]
        self.assertEqual(run(*a), [a[1], a[5]])
        self.assertEqual(run(D(2027, 1, 1, 10), D(2027, 1, 1, 17), D(2027, 1, 2, 10)), [D(2027, 1, 2, 10)])  # 밤새 절전
        seen, q = {}, []
        core.save_items([it]); core._hours_step(seen, q, D(2027, 1, 1, 8))
        it.hours = '07:00-18:00'
        core.save_items([it]); core._hours_step(seen, q, D(2027, 1, 1, 8, 1))
        self.assertEqual(q, [])

    def test_text(self):
        for d, t in (([], ''), (range(7), ''), ([4, 3, 2, 1, 0], '평일만'), ([6, 5], '주말만'), ([0, 2], '월·수만')):
            self.assertEqual(core.days_text(d), t)


if __name__ == '__main__':
    unittest.main()
