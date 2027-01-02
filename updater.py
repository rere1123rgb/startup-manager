"""시작 관리자 - 업데이트 확인·받기·설치 시작.

창 프로세스에서만 쓴다. 판 번호(BUILD)와 확인 주소(UPDATE_URL)는 build.py 가 빌드할 때 만드는
_build_info.py 에서 읽는다. 없으면(소스 실행, 개발용 빌드) 확인하지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import childenv

try:  # 빌드할 때만 생긴다
    from _build_info import BUILD, UPDATE_URL  # type: ignore
except Exception:  # noqa: BLE001
    BUILD, UPDATE_URL = 0, ''

EXE_NAME = 'StartupManager.exe'
NOTES = ('버그를 수정했습니다', '비정상 동작을 수정했습니다', '새로운 기능을 추가했습니다')
# 설치 폴더에 있어도 덮어쓰기·백업·되돌리기에서 빼는 것(포터블 모드의 설정·기록)
DATA_FILES = ('config.json', 'last_run.json', 'launcher.log', 'settings.json', 'settings.bak', '*.tmp')
DATA_DIRS = ('deleted',)
USER_AGENT = 'StartupManager-updater'


def version_text(build: int = BUILD) -> str:
    """202612021530 → '2026.12.02 15:30' (같은 날 여러 판도 구분되게 빌드 시각까지). 0 이면 개발용."""
    s = str(build)
    if build <= 0 or len(s) < 8:
        return '개발용(소스 실행)'
    text = f'{s[:4]}.{s[4:6]}.{s[6:8]}'
    if len(s) >= 12:
        text += f' {s[8:10]}:{s[10:12]}'
    return text


def _ssl_contexts() -> list[ssl.SSLContext]:
    """차례로 시도할 인증서 확인 방식.
    1) truststore: Windows 가 직접 확인. 빠진 최상위 인증서를 그때그때 받아 오고, 회사 보안 프로그램이
       넣은 인증서도 믿는다. (파이썬 기본 방식은 저장소에 이미 있는 것만 봐서 새 PC 에서 막힌다.)
    2) 파이썬 기본 + certifi 묶음: Windows 가 인증서를 못 받아 오는 PC(자동 업데이트를 정책으로 끈
       회사 PC, 막힌 망 등)용. 앱에 들어 있는 목록이라 Windows 상태와 상관없다."""
    out: list[ssl.SSLContext] = []
    try:
        import truststore
        out.append(truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    except Exception:  # noqa: BLE001
        pass
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        pass
    out.append(ctx)
    return out


def _is_cert_error(e: BaseException) -> bool:
    return isinstance(e, ssl.SSLCertVerificationError) or isinstance(
        getattr(e, 'reason', None), ssl.SSLCertVerificationError)


# ───────────────────────── 판 정보 ─────────────────────────

@dataclass
class Package:
    url: str
    size: int
    sha256: str

    @staticmethod
    def parse(j) -> 'Package | None':
        if not isinstance(j, dict):
            return None
        url, size, sha = j.get('url'), j.get('size'), j.get('sha256')
        if not isinstance(url, str) or not url or not isinstance(size, int) or size <= 0:
            return None
        if not isinstance(sha, str) or len(sha) != 64:
            return None
        return Package(url, size, sha.lower())


@dataclass
class Manifest:
    version: int
    date: str
    note: str
    app: Package

    @staticmethod
    def parse(text: str) -> 'Manifest | None':
        try:
            j = json.loads(text)
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(j, dict):
            return None
        v = j.get('version')
        try:
            version = int(v)
        except Exception:  # noqa: BLE001
            return None
        app = Package.parse(j.get('app'))
        if version <= 0 or app is None:
            return None
        note = j.get('note')
        return Manifest(version, str(j.get('date') or ''), note if note in NOTES else NOTES[0], app)

    def newer_than(self, build: int) -> bool:
        return build > 0 and self.version > build


NONE, AVAILABLE, FAILED, DISABLED = 'none', 'available', 'failed', 'disabled'


# ───────────────────────── 설정 ─────────────────────────

SETTING_DEFAULTS = {
    'update_no_popup': False,      # 켤 때 업데이트 알림 띄우지 않기
    'update_auto': False,          # 자동으로 업데이트하기
    'update_check_off': False,     # 새 판 확인하지 않기(인터넷 접속 안 함)
    'update_trying': 0,            # 설치를 시작한 판 번호(설치가 실제로 됐는지 다음에 켤 때 본다)
    'easy_mode': True,             # 쉬운 사용 모드(안내 문구·쉬운 말 기록·명령 열 숨김). 처음 받으면 켜짐
    'col_widths': [],              # 사용자가 직접 바꾼 메인 목록 열 폭(비면 내용에 맞춰 자동)
    'col_widths_easy': [],         # 같은 것, 쉬운 사용 모드용(명령 열이 없어 폭 배분이 다름)
    'ui_scale': 100,               # 화면 배율(%)
    'notify_new': True,            # 새로 생긴 자동 실행 알리기
    'log_height': 0,               # 사용자가 끌어 바꾼 실행 기록 칸 높이(0이면 창 크기에 맞춰 자동)
}


SETTINGS_TRIES = (0, 0.05, 0.1, 0.2, 0.4)  # 백신·백업 프로그램이 파일을 잠깐 잡고 있을 때 다시 해 보는 간격(초)


def _settings_log(data_dir: Path, text: str) -> None:
    try:
        with open(data_dir / 'launcher.log', 'a', encoding='utf-8') as f:
            f.write(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {text}\n')
    except OSError:
        pass


def _read_settings(p: Path) -> dict:
    """파일이 없으면 FileNotFoundError, 잠겨서 끝내 못 읽으면 OSError, 내용이 깨졌으면 ValueError."""
    for i, wait in enumerate(SETTINGS_TRIES):
        time.sleep(wait)
        try:
            j = json.loads(p.read_text(encoding='utf-8'))
            if not isinstance(j, dict):
                raise ValueError('형식이 다름')
            return j
        except FileNotFoundError:
            raise
        except OSError:
            if i == len(SETTINGS_TRIES) - 1:
                raise
    raise OSError


def load_settings(data_dir: Path) -> dict:
    s = dict(SETTING_DEFAULTS)
    p = data_dir / 'settings.json'
    j: dict = {}
    for f in (p, p.with_suffix('.bak')):
        try:
            j = _read_settings(f)
            break
        except FileNotFoundError:
            continue
        except Exception as e:  # noqa: BLE001
            _settings_log(data_dir, f'화면 설정을 읽지 못함 ({f.name}): {e}')
    for k, v in j.items():
        if k in s and type(v) is type(s[k]):
            s[k] = v
    return s


def save_settings(data_dir: Path, s: dict) -> None:
    """저장한다. 파일이 잠깐 잠겨 있으면 다시 해 보고, 끝내 안 되면 기록에 남기고 예외를 낸다."""
    p = data_dir / 'settings.json'
    text = json.dumps(s, ensure_ascii=False, indent=2)
    tmp = p.with_suffix('.tmp')
    err: OSError | None = None
    for wait in SETTINGS_TRIES:
        time.sleep(wait)
        try:
            tmp.write_text(text, encoding='utf-8')
            tmp.replace(p)
            err = None
            break
        except OSError as e:
            err = e
    try:  # settings.json 이 잠기거나 깨졌을 때 읽을 여벌
        p.with_suffix('.bak').write_text(text, encoding='utf-8')
    except OSError:
        pass
    if err is not None:
        _settings_log(data_dir, f'화면 설정을 저장하지 못함: {err}')
        raise err


# ───────────────────────── 확인·받기·설치 ─────────────────────────

class UpdateError(Exception):
    pass


class Cancelled(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class Updater:
    def __init__(self, url: str = UPDATE_URL, build: int = BUILD,
                 work_dir: Path | None = None, install_dir: Path | None = None):
        self.url = url
        self.build = int(build or 0)
        local = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        self.work_dir = work_dir or Path(local) / 'StartupManager' / 'update'
        self.install_dir = install_dir or Path(sys.executable).resolve().parent
        self.last_error = ''

    @property
    def enabled(self) -> bool:
        return bool(self.url) and self.build > 0

    def note(self, line: str) -> None:
        """작업 폴더의 update.log 에 한 줄."""
        try:
            import datetime as _dt
            self.work_dir.mkdir(parents=True, exist_ok=True)
            with open(self.work_dir / 'update.log', 'a', encoding='utf-8') as f:
                f.write(f'{_dt.datetime.now():%Y-%m-%d %H:%M:%S} {line}\n')
        except Exception:  # noqa: BLE001
            pass

    def _open(self, url: str, timeout: float):
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Cache-Control': 'no-cache'})
        ctxs = _ssl_contexts()
        for i, ctx in enumerate(ctxs):
            try:
                return urllib.request.urlopen(req, timeout=timeout, context=ctx)
            except Exception as e:  # noqa: BLE001
                if i == len(ctxs) - 1 or not _is_cert_error(e):
                    raise
                self.note(f'인증서 확인 실패, 앱에 든 인증서 목록으로 다시 시도: {e}')

    def check(self) -> tuple[str, Manifest | None]:
        """(결과, 판 정보). 인터넷이 안 되면 FAILED. 주소·판 번호가 없으면 DISABLED."""
        self.last_error = ''
        if not self.enabled:
            return DISABLED, None
        try:
            with self._open(self.url, 20) as res:
                if res.status != 200:
                    self.last_error = f'HTTP {res.status}'
                    return FAILED, None
                text = res.read(1 << 20).decode('utf-8', errors='replace')
        except Exception as e:  # noqa: BLE001
            self.last_error = repr(e)[:200]
            self.note(f'확인 실패: {self.last_error}')
            return FAILED, None
        m = Manifest.parse(text)
        if m is None:
            self.last_error = '버전 정보 형식이 맞지 않음'
            self.note(f'확인 실패: {self.last_error}')
            return FAILED, None
        return (AVAILABLE if m.newer_than(self.build) else NONE), m

    def download(self, pkg: Package, name: str, progress=None, cancelled=None) -> Path:
        """pkg 를 받아 크기·SHA-256 을 확인한다. 다르면 지우고 UpdateError. 같은 파일이 있으면 다시 받지 않는다."""
        self.work_dir.mkdir(parents=True, exist_ok=True)
        dest = self.work_dir / name
        if dest.exists() and dest.stat().st_size == pkg.size and sha256_file(dest) == pkg.sha256:
            if progress:
                progress(pkg.size, pkg.size)
            return dest
        part = dest.with_name(dest.name + '.part')
        try:
            try:
                res = self._open(pkg.url, 30)
            except Exception as e:  # noqa: BLE001
                raise UpdateError(f'다운로드 실패 ({e})') from None
            got = 0
            with res, open(part, 'wb') as f:
                if res.status != 200:
                    raise UpdateError(f'다운로드 실패 ({res.status})')
                while True:
                    if cancelled and cancelled():
                        raise Cancelled()
                    chunk = res.read(1 << 16)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > pkg.size:
                        raise UpdateError('파일 크기가 맞지 않습니다')
                    f.write(chunk)
                    if progress:
                        progress(got, pkg.size)
            if got != pkg.size:
                raise UpdateError('파일 크기가 맞지 않습니다')
            if sha256_file(part) != pkg.sha256:
                raise UpdateError('다운로드한 파일이 손상되었습니다')
            part.replace(dest)
            return dest
        finally:
            if part.exists():
                try:
                    part.unlink()
                except Exception:  # noqa: BLE001
                    pass

    def install_dir_writable(self) -> bool:
        probe = self.install_dir / '.sm_write_test'
        try:
            probe.write_text('x')
            probe.unlink()
            return True
        except Exception:  # noqa: BLE001
            return False

    def launch_installer(self, zip_path: Path, tray: bool, wait_pid: int | None = None,
                         exe: Path | None = None) -> subprocess.Popen:
        """도우미를 띄운다. 부른 쪽은 곧바로 프로그램을 닫아야 한다.

        도우미는 이 프로세스가 끝나길 기다렸다가 설치 폴더의 다른 StartupManager.exe(감시)를 끄고,
        zip 을 덮어쓴 뒤 창과(돌고 있었으면) 감시를 다시 켠다.
        """
        self.work_dir.mkdir(parents=True, exist_ok=True)
        exe = exe or (self.install_dir / EXE_NAME)
        params = self.work_dir / 'install.json'
        params.write_text(json.dumps({
            'pid': wait_pid if wait_pid is not None else os.getpid(),
            'zip': str(zip_path),
            'dest': str(self.install_dir),
            'exe': str(exe),
            'exeName': exe.name,
            'tray': bool(tray),
            'dataFiles': list(DATA_FILES),
            'dataDirs': list(DATA_DIRS),
            'log': str(self.work_dir / 'install.log'),
        }, ensure_ascii=False), encoding='utf-8')
        helper = self.work_dir / 'install.ps1'
        helper.write_text(INSTALL_PS1, encoding='ascii')
        launcher = self.work_dir / 'launch.ps1'
        launcher.write_text(LAUNCH_PS1, encoding='ascii')
        args = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
                '-File', str(launcher), str(helper), str(params), '0' if self.install_dir_writable() else '1']
        # DETACHED_PROCESS(콘솔 없음)로 띄우면 PowerShell 도우미가 안 도는 경우가 있어 창 없는 콘솔로 띄운다.
        return subprocess.Popen(args, creationflags=0x08000000,  # CREATE_NO_WINDOW
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, cwd=str(self.work_dir), env=childenv.child_env())


# ───────────────────────── 도우미 스크립트 (ASCII 만 — PowerShell 5.1 인코딩) ─────────────────────────

# 일반 권한으로 돈다. 설치(필요하면 관리자 권한)를 부르고, 새 판은 반드시 여기서(일반 권한) 켠다.
LAUNCH_PS1 = r'''
param([string]$Helper, [string]$Params, [string]$Elevate)
$p = Get-Content -LiteralPath $Params -Raw -Encoding UTF8 | ConvertFrom-Json
$work = Split-Path -Parent $Params
$result = Join-Path $work 'install.result'
function Log($m) { Add-Content -LiteralPath $p.log -Value ((Get-Date -Format s) + ' [launch] ' + $m) -Encoding UTF8 }
$exeFull = [IO.Path]::GetFullPath($p.exe)
function Get-AppProcs {
  @(Get-CimInstance Win32_Process -Filter ("Name='" + $p.exeName + "'") -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and ([IO.Path]::GetFullPath($_.ExecutablePath) -ieq $exeFull) })
}
# Stop every process of this install folder. Returns $true when none is left.
function Stop-AppProcs {
  foreach ($x in (Get-AppProcs)) {
    Log ("stop pid " + $x.ProcessId + " " + $x.CommandLine)
    Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue
  }
  for ($i = 0; $i -lt 20; $i++) {
    if ((Get-AppProcs).Count -eq 0) { return $true }
    Start-Sleep -Milliseconds 500
  }
  return $false
}
function Run-Helper([string]$Mode) {
  Remove-Item -LiteralPath $result -Force -ErrorAction SilentlyContinue
  $a = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Helper`" `"$Params`" $Mode"
  try {
    if ($Elevate -eq '1') {
      $proc = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList $a -PassThru -ErrorAction Stop
    } else {
      $proc = Start-Process powershell.exe -WindowStyle Hidden -ArgumentList $a -PassThru -ErrorAction Stop
    }
    $proc.WaitForExit()
  } catch {
    Log ("helper not started: " + $_)
    Start-Sleep -Seconds 1
  }
  if (-not (Test-Path -LiteralPath $result)) { return 'none' }
  return (Get-Content -LiteralPath $result -Raw).Trim()
}
function Start-App([string]$Flag, [bool]$Watch) {
  $guiArgs = @($Flag)
  if ($p.tray) { $guiArgs = @('--tray', $Flag) }
  $g = Start-Process -FilePath $exeFull -ArgumentList $guiArgs -PassThru
  $w = $null
  if ($Watch) { $w = Start-Process -FilePath $exeFull -ArgumentList '--watch' -PassThru }
  return @($g, $w)
}

Log "start pid=$($p.pid) dest=$($p.dest)"
# 1) wait for the window process that started us
for ($i = 0; $i -lt 120; $i++) {
  if (-not (Get-Process -Id $p.pid -ErrorAction SilentlyContinue)) { break }
  Start-Sleep -Milliseconds 500
}
# 2) the watcher (and any other copy from this folder) must be closed too, or files stay locked
$watchWasRunning = @(Get-AppProcs | Where-Object { $_.CommandLine -match '--launch|--watch' }).Count -gt 0
if (-not (Stop-AppProcs)) {
  Log 'some processes did not exit; not installing'
  [void](Start-App '--update-failed' $watchWasRunning)
  return
}
Start-Sleep -Milliseconds 800
# 3) install
$r = Run-Helper 'install'
Log "install result: $r"
if ($r -ne 'ok') {
  [void](Start-App '--update-failed' $watchWasRunning)
  return
}
# 4) start the new version (not elevated); roll back if it dies right away
$procs = Start-App '--updated' $watchWasRunning
$deadline = (Get-Date).AddSeconds(20)
$crashed = $false
foreach ($x in $procs) {
  if ($x -eq $null) { continue }
  $left = [int]([Math]::Max(0, ($deadline - (Get-Date)).TotalMilliseconds))
  if ($x.WaitForExit($left) -and $x.ExitCode -ne 0) { $crashed = $true; Log ("new version exited with " + $x.ExitCode) }
}
if ($crashed) {
  [void](Stop-AppProcs)
  $r2 = Run-Helper 'restore'
  Log "restore result: $r2"
  [void](Start-App '--update-failed' $watchWasRunning)
}
'''

# 실제 덮어쓰기. install: 풀기 -> 지금 판 백업(데이터 제외) -> 덮어쓰기(실패하면 되돌리기).
# 내용이 같은 파일은 건드리지 않고, 다른 프로그램이 쓰고 있는 파일은 이름을 바꿔 비켜 두고 새 파일을 놓는다.
# restore: 백업과 똑같이 맞춤(데이터 제외 — 새 판에만 있던 파일도 지움). 결과는 install.result.
INSTALL_PS1 = r'''
param([string]$Params, [string]$Mode = 'install')
$ErrorActionPreference = 'Stop'
$p = Get-Content -LiteralPath $Params -Raw -Encoding UTF8 | ConvertFrom-Json
$work = Split-Path -Parent $Params
$result = Join-Path $work 'install.result'
$backup = Join-Path $work 'backup'
$xf = @($p.dataFiles)
$xd = @($p.dataDirs)
function Log($m) { Add-Content -LiteralPath $p.log -Value ((Get-Date -Format s) + ' [install] ' + $m) -Encoding UTF8 }
# Files a running program still uses cannot be overwritten, but they can be renamed. They get this ending and are removed later.
$aside = '.sm-old'
function Robo([string]$src, [string]$dst, [string[]]$opts) {
  $a = @($src, $dst) + $opts + @('/XF') + $xf + @('*' + $aside) + @('/XD') + $xd + @('/R:10', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NP')
  & robocopy @a | Out-Null
  return $LASTEXITCODE
}
function Clear-Aside {
  Get-ChildItem -LiteralPath $p.dest -Recurse -Force -File -Filter ('*' + $aside) -ErrorAction SilentlyContinue |
    Where-Object { $_.Name.EndsWith($aside) } | ForEach-Object { try { [IO.File]::Delete($_.FullName) } catch { } }
}
function Is-Data([string]$name) {
  foreach ($x in $xf) { if ($name -like $x) { return $true } }
  return $name.EndsWith($aside)
}
# Which programs have a DLL of this name loaded (a hint for the log only).
function Holders([string]$file) {
  $n = @()
  try {
    $n = @(& tasklist.exe /m ([IO.Path]::GetFileName($file)) /fo csv /nh 2>$null |
      ForEach-Object { if ($_ -match '^"([^"]+)","(\d+)"') { $Matches[1] + '(' + $Matches[2] + ')' } })
  } catch { }
  if ($n.Count) { return ($n -join ', ') }
  return 'unknown'
}
function Move-Aside([string]$file) {
  $old = $file + '.' + [Guid]::NewGuid().ToString('N').Substring(0, 8) + $aside
  $who = Holders $file
  [IO.File]::Move($file, $old)
  Log ('in use, moved aside: ' + $file + ' used by ' + $who)
}
# Put every file of $src into $dst. Same content: left alone. In use: the old one is renamed out of the way.
function Sync-Files([string]$src, [string]$dst) {
  $root = (Get-Item -LiteralPath $src).FullName.TrimEnd('\')
  foreach ($f in @(Get-ChildItem -LiteralPath $root -Recurse -Force -File)) {
    $rel = $f.FullName.Substring($root.Length + 1)
    if (Is-Data $f.Name) { continue }
    $to = Join-Path $dst $rel
    if (Test-Path -LiteralPath $to) {
      if ((Get-Item -LiteralPath $to -Force).Length -eq $f.Length) {
        $same = $false
        try { $same = (Get-FileHash -LiteralPath $to -ErrorAction Stop).Hash -eq (Get-FileHash -LiteralPath $f.FullName -ErrorAction Stop).Hash } catch { }
        if ($same) { continue }
      }
    } else {
      [void][IO.Directory]::CreateDirectory((Split-Path -Parent $to))
    }
    for ($i = 1; ; $i++) {
      try {
        if (Test-Path -LiteralPath $to) { (Get-Item -LiteralPath $to -Force).Attributes = 'Normal' }
        [IO.File]::Copy($f.FullName, $to, $true)
        break
      } catch {
        $err = $_
        if ($i -ge 3 -and (Test-Path -LiteralPath $to)) { try { Move-Aside $to; continue } catch { $err = $_ } }
        if ($i -ge 12) { throw ('cannot replace ' + $to + ' used by ' + (Holders $to) + ': ' + $err.Exception.Message) }
        Start-Sleep -Milliseconds 700
      }
    }
  }
}
function Restore {
  Sync-Files $backup $p.dest
  # files only the new version had
  $root = (Get-Item -LiteralPath $p.dest).FullName.TrimEnd('\')
  foreach ($f in @(Get-ChildItem -LiteralPath $root -Recurse -Force -File)) {
    $rel = $f.FullName.Substring($root.Length + 1)
    if ((Is-Data $f.Name) -or ($xd -contains $rel.Split('\')[0])) { continue }
    if (-not (Test-Path -LiteralPath (Join-Path $backup $rel))) {
      try { [IO.File]::Delete($f.FullName) } catch { Move-Aside $f.FullName }
    }
  }
  Clear-Aside
  Log 'restored previous version'
}
try {
  if ($Mode -eq 'restore') {
    Restore
    Set-Content -LiteralPath $result -Value 'restored'
    return
  }
  $copied = $false
  try {
    $stage = Join-Path $work 'stage'
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    Expand-Archive -LiteralPath $p.zip -DestinationPath $stage -Force
    $found = Get-ChildItem -LiteralPath $stage -Recurse -Filter $p.exeName | Select-Object -First 1
    if (-not $found) { throw 'exe missing in package' }
    $src = $found.DirectoryName
    if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    $c = Robo $p.dest $backup @('/MIR')
    if ($c -ge 8) { throw "backup failed $c" }
    $copied = $true
    Clear-Aside
    Sync-Files $src $p.dest
    Clear-Aside
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    Log 'done'
    Set-Content -LiteralPath $result -Value 'ok'
  } catch {
    Log ("failed: " + $_)
    if ($copied) { try { Restore } catch { Log ("restore failed: " + $_) } }
    Set-Content -LiteralPath $result -Value 'failed'
  }
} catch {
  Log ("error: " + $_)
  Set-Content -LiteralPath $result -Value 'failed'
}
'''
