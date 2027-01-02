"""업데이트 판 정보 만들기·올리기.

    python tool/pack_update.py --zip build_out/StartupManager.zip --tag v2026.12.02 [--change fix|behavior|feature]
                               [--notes-file notes.md] [--publish]

- build.py 로 만든 zip 과 그 옆의 build-stamp.txt(판 번호)를 쓴다. 사람이 처음 받는 zip 이 곧 업데이트 묶음이다.
- version.json 을 zip 옆에 만든다. --publish 면 GitHub 릴리즈에 zip 먼저, version.json 나중에 올린다.
- 릴리즈를 '시험판(pre-release)'으로 만들면 releases/latest 가 그 판을 가리키지 않아 업데이트가 안 된다 → 만들지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = 'rere1123rgb/startup-manager'
NOTES = {'fix': '버그를 수정했습니다', 'behavior': '비정상 동작을 수정했습니다', 'feature': '새로운 기능을 추가했습니다'}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def check_zip(z: Path, stamp: int) -> None:
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
        exes = [n for n in names if n.endswith('/StartupManager.exe')]
        if not exes:
            sys.exit('zip 안에 StartupManager.exe 가 없습니다.')
        data = {'config.json', 'last_run.json', 'launcher.log', 'settings.json'}
        bad = [n for n in names if n.rsplit('/', 1)[-1] in data]
        if bad:
            sys.exit(f'zip 안에 설정·기록 파일이 들어 있습니다: {bad}')
        # 빌드한 사람의 사용자 폴더 경로가 실행 파일에 남았는지(공개 사본에서 빌드했는지)
        home = os.environ.get('USERPROFILE', '')
        pats = [home.encode('utf-8'), home.encode('utf-16-le')] if home else []
        exe = zf.read(exes[0])
        for p in pats:
            if p and p in exe:
                sys.exit('실행 파일에 사용자 폴더 경로가 들어 있습니다. 공개 사본에서 빌드하세요.')
        if str(stamp).encode() not in exe:
            print('  (참고) 실행 파일에서 판 번호 글자를 찾지 못했습니다(압축돼 있을 수 있음). --update-selftest 로 확인하세요.')


def keep_times(z: Path, work: Path) -> None:
    """바로 앞 릴리즈와 내용이 같은 파일은 그때의 시각으로 zip 을 다시 쓴다.

    v2027.01.02 까지의 설치 도우미는 시각이 다르면 같은 파일도 덮어쓰려다, 다른 프로그램이 쓰고 있으면 실패한다.
    시각까지 같으면 건너뛰므로 그 버전들에서도 업데이트가 된다.
    """
    prev = work / 'prev'
    shutil.rmtree(prev, ignore_errors=True)
    prev.mkdir(parents=True)
    subprocess.run(['gh', 'release', 'download', '--repo', REPO, '--pattern', 'StartupManager-*.zip', '--dir', str(prev)],
                   check=True)
    with zipfile.ZipFile(next(prev.glob('*.zip'))) as old:
        times = {i.filename: (i.CRC, i.file_size, i.date_time) for i in old.infolist() if not i.is_dir()}
    tmp, n = z.with_suffix('.tmp'), 0
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as out:
        for i in src.infolist():
            data = src.read(i)
            was = times.get(i.filename)
            if was and was[:2] == (i.CRC, i.file_size):
                i.date_time = was[2]
                n += 1
            out.writestr(i, data)
    tmp.replace(z)
    print(f'  앞 버전과 같은 파일 {n}개는 시각을 그대로 둠')


def defender_scan(z: Path) -> None:
    """Windows Defender 가 이 zip 을 악성으로 보면 멈춘다(지우지 않고 검사만). 검사를 못 해도 멈춘다."""
    base = Path(os.environ.get('ProgramData', r'C:\ProgramData')) / 'Microsoft/Windows Defender/Platform'
    found = sorted(base.glob('*/MpCmdRun.exe'), key=lambda p: p.stat().st_mtime)
    exe = found[-1] if found else Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Windows Defender/MpCmdRun.exe'
    if not exe.exists():
        sys.exit('MpCmdRun.exe 가 없어 백신 검사를 못 했습니다.')
    r = subprocess.run([str(exe), '-Scan', '-ScanType', '3', '-File', str(z), '-DisableRemediation'],
                       capture_output=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        sys.exit(f'백신 검사를 통과하지 못했습니다(코드 {r.returncode}). 올리지 않습니다.\n{r.stdout}{r.stderr}')
    print('  Windows Defender 검사 통과')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--zip', required=True)
    ap.add_argument('--tag', required=True)
    ap.add_argument('--change', choices=list(NOTES), default='fix')
    ap.add_argument('--notes-file', default='')
    ap.add_argument('--publish', action='store_true')
    a = ap.parse_args()
    if not re.fullmatch(r'v\d{4}\.\d{2}\.\d{2}(\.\d+)?', a.tag):
        sys.exit('태그는 v2026.12.02 또는 v2026.12.02.2 꼴로.')
    src = Path(a.zip).resolve()
    stamp_file = src.parent / 'dist' / 'build-stamp.txt'
    if not stamp_file.exists():
        stamp_file = src.parent / 'build-stamp.txt'
    if not stamp_file.exists():
        sys.exit('build-stamp.txt 가 없습니다. build.py 로 다시 빌드하세요.')
    stamp = int(stamp_file.read_text(encoding='utf-8').strip())
    check_zip(src, stamp)
    keep_times(src, src.parent)
    check_zip(src, stamp)
    defender_scan(src)

    out = src.parent / 'release'
    out.mkdir(exist_ok=True)
    asset = out / f'StartupManager-{a.tag}.zip'
    shutil.copy2(src, asset)
    s = str(stamp)
    manifest = {
        'version': stamp,
        'date': f'{s[:4]}.{s[4:6]}.{s[6:8]}',
        'note': NOTES[a.change],
        'app': {'url': f'https://github.com/{REPO}/releases/download/{a.tag}/{asset.name}',
                'size': asset.stat().st_size, 'sha256': sha256(asset)},
    }
    vj = out / 'version.json'
    vj.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'판 {stamp} ({manifest["date"]}, {manifest["note"]})')
    print(f'  {asset.name}  {asset.stat().st_size / 1048576:.1f} MB  sha256 {manifest["app"]["sha256"]}')
    print(f'  -> {out}')
    if not a.publish:
        return

    exists = subprocess.run(['gh', 'release', 'view', a.tag, '--repo', REPO], capture_output=True).returncode == 0
    if exists:
        subprocess.run(['gh', 'release', 'upload', a.tag, str(asset), '--repo', REPO, '--clobber'], check=True)
    else:
        cmd = ['gh', 'release', 'create', a.tag, str(asset), '--repo', REPO, '--title', f'시작 관리자 {a.tag}']
        cmd += ['--notes-file', a.notes_file] if a.notes_file else ['--notes', f'{NOTES[a.change]}.']
        subprocess.run(cmd, check=True)
    # zip 먼저, 판 정보 나중
    subprocess.run(['gh', 'release', 'upload', a.tag, str(vj), '--repo', REPO, '--clobber'], check=True)
    pre = subprocess.run(['gh', 'release', 'view', a.tag, '--repo', REPO, '--json', 'isPrerelease,isDraft', '-q',
                          '.isPrerelease or .isDraft'], capture_output=True, text=True).stdout.strip()
    if pre == 'true':
        print('경고: 시험판/초안으로 되어 있어 받는 쪽이 이 판을 못 봅니다.')
    print(f'  {a.tag} 에 올림.')


if __name__ == '__main__':
    main()
