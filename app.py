"""배포본(exe) 진입점.  StartupManager.exe            → 창
                     StartupManager.exe --tray     → 트레이로 시작
                     StartupManager.exe --launch   → 로그온 실행기 (창 없음): 항목을 켜고 계속 감시
                     StartupManager.exe --watch    → 감시만 (업데이트 뒤 다시 켤 때, 항목은 켜지 않음)
                     StartupManager.exe --update-selftest → 새 판 확인만 해 보고 결과를 기록·출력

처리 안 된 예외는 기록에 남기고 1 로 끝낸다(오류 창을 띄워 멈춰 있지 않게 — 업데이트 뒤 20초 안에
비정상 종료하면 도우미가 옛 판으로 되돌린다). 빌드에는 --disable-windowed-traceback 도 준다.
"""
import sys


def _main() -> int:
    if '--launch' in sys.argv or '--watch' in sys.argv:
        import core
        if '--watch' in sys.argv:
            core.watch_only()
        else:
            core.run_all()
        return 0
    if '--update-selftest' in sys.argv:
        import updater
        u = updater.Updater()
        kind, m = u.check()
        line = f'update-selftest build={u.build} url={u.url or "-"} result={kind} latest={m.version if m else "-"} error={u.last_error or "-"}'
        u.note(line)
        try:
            print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass
        return 0 if kind in (updater.AVAILABLE, updater.NONE) else 2
    import gui
    return gui.main()


if __name__ == '__main__':
    try:
        code = _main()
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        try:
            import traceback
            import core
            core.log('프로그램 오류로 끝남: ' + ''.join(traceback.format_exception(type(e), e, e.__traceback__))[-1500:])
        except Exception:  # noqa: BLE001
            pass
        code = 1
    sys.exit(code)
