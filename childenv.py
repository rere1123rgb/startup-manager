"""다른 프로그램을 켤 때 이 프로그램의 배포본(PyInstaller) 흔적을 물려주지 않는다.

배포본은 켜질 때 QT_PLUGIN_PATH·QML2_IMPORT_PATH·PATH 와 DLL 찾는 폴더를 자기 _internal 로 바꾼다. 그대로 물려주면
우리가 켠 프로그램(특히 Qt 로 만든 것)이 우리 DLL 을 불러와 오작동하거나, 그 파일을 붙들어 업데이트를 막는다.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from contextlib import contextmanager

_lock = threading.RLock()


def clean_env(env, base: str) -> dict:
    """env 에서 base(_internal) 를 가리키는 값과 PyInstaller 변수를 뺀 사본. PATH 는 그 폴더 항목만 뺀다."""
    root = os.path.normcase(os.path.normpath(base))

    def inside(p: str) -> bool:
        q = os.path.normcase(os.path.normpath(p.strip().strip('"'))) if p.strip() else ''
        return q == root or q.startswith(root + os.sep)

    out = {}
    for k, v in env.items():
        up = k.upper()
        if up.startswith(('_PYI_', '_MEIPASS')) or up == 'PYINSTALLER_RESET_ENVIRONMENT':
            continue
        if up == 'PATH':
            v = os.pathsep.join(p for p in v.split(os.pathsep) if not inside(p))
        elif inside(v.split(os.pathsep)[0]):
            continue
        out[k] = v
    return out


def child_env() -> dict:
    """subprocess 의 env= 에 줄 환경. 소스 실행이면 지금 환경 그대로."""
    base = getattr(sys, '_MEIPASS', None)
    return clean_env(os.environ, base) if base else dict(os.environ)


@contextmanager
def outside():
    """env 를 따로 줄 수 없는 실행(ShellExecute)을 감싼다. 그동안만 이 프로세스의 환경을 깨끗하게 한다."""
    base = getattr(sys, '_MEIPASS', None)
    if not base:
        yield
        return
    k32 = ctypes.windll.kernel32
    with _lock:
        before = dict(os.environ)
        after = clean_env(before, base)
        try:
            for k in before:
                if k not in after:
                    del os.environ[k]
                elif after[k] != before[k]:
                    os.environ[k] = after[k]
            k32.SetDllDirectoryW(None)
            yield
        finally:
            for k, v in before.items():
                if os.environ.get(k) != v:
                    os.environ[k] = v
            k32.SetDllDirectoryW(ctypes.c_wchar_p(base))
