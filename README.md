# 시작 관리자 (StartupManager)

> **화면은 한국어만 지원합니다. / This program is available in Korean only.** [English summary](#english)

컴퓨터를 켤 때 저절로 뜨는 프로그램을 끄거나, 원하는 프로그램이 로그인할 때 자동으로 켜지게 하는 무료 윈도우 프로그램입니다. 윈도우 10/11(64비트)에서 쓸 수 있습니다.

![시작 관리자 사용 예](docs/demo.gif)

## 이럴 때 쓰세요

- 컴퓨터를 켤 때마다 저절로 뜨는 프로그램을 끄고 싶을 때
- 자동 실행 기능이 없는 프로그램을 로그인할 때 켜지게 하고 싶을 때
- 켜는 순서, 기다릴 시간, 최소화 여부까지 정하고 싶을 때
- 꺼진 프로그램이 다시 켜지게 하고 싶을 때

## 다운로드

1. [최신 버전](https://github.com/rere1123rgb/startup-manager/releases/latest)에서 `StartupManager-v날짜.zip`을 받아 압축을 풉니다.
2. `StartupManager` 폴더를 지우지 않을 곳에 둡니다. (예: 내 문서, `C:\Tools`)
3. `StartupManager.exe`를 실행하고 **[로그온 때 자동 실행 켜기]**를 누릅니다. 이걸 켜야 로그인할 때마다 동작합니다.

코드 서명(유료 인증서)이 없는 개인 프로그램이라 처음 실행할 때 "Windows의 PC 보호" 창이 뜰 수 있습니다. **추가 정보 → 실행**을 누르면 됩니다.

사용 방법과 화면 사진: [티스토리](https://you-jam.tistory.com/2) · [네이버 블로그](https://blog.naver.com/rererek1/224495154856)

## 자주 묻는 질문

**컴퓨터 켤 때마다 뜨는 프로그램은 어떻게 끄나요?**
목록에서 그 프로그램을 누르고 [자동 실행 끄기]를 누릅니다.

**프로그램을 최소화된 상태로 켜지게 할 수 있나요?**
네. [설정 바꾸기]에서 창 상태를 '최소화'로 고릅니다. 켜기 전에 기다릴 시간도 정할 수 있습니다.

**꺼진 프로그램이 저절로 다시 켜지게 할 수 있나요?**
네. 항목 설정에서 [꺼지면 다시 켜기]를 켭니다.

**작업 관리자의 '시작 앱'과 무엇이 다른가요?**
작업 스케줄러, 레지스트리, 시작프로그램 폴더의 항목을 한 화면에 모아 보여 줍니다. 켜고 끄는 것 말고도 새 항목을 추가하고 켜는 순서와 방식을 정할 수 있습니다. 켜기/끄기는 작업 관리자와 같은 방식이라 서로 충돌하지 않습니다.

**끈 프로그램을 되돌릴 수 있나요?**
네. 끄기만 하고 지우지 않으므로 다시 켤 수 있습니다.

**스팀 게임이나 파이썬 스크립트도 켤 수 있나요?**
네. 스팀 게임은 게임 창을 고르면 번호가 저절로 들어가고, 스크립트는 고급 설정에서 인수와 작업 폴더를 넣습니다.

**그만 쓰고 싶어요.**
[로그온 때 자동 실행 끄기]를 누르고 [Windows에 돌려놓기]를 고른 뒤, 트레이에서 종료하고 폴더를 지우면 됩니다.

**인터넷 연결이 필요한가요?**
기본적으로 필요 없습니다. 새 버전을 확인하고 받을 때만 접속하고(끌 수 있음), PC에서 보내는 정보는 없습니다.

설정과 기록은 `%APPDATA%\StartupManager`에 저장됩니다. exe 옆에 `config.json`이 있으면 그 폴더를 씁니다(포터블 모드).

## English

**Korean only.** A free Windows 10/11 (64-bit) tray app for managing startup programs. It lists items from Task Scheduler, the registry Run keys and the Startup folder in one window, turns them on or off without deleting them, and launches your own programs at logon with a set order, delay and window state. It can also restart a program if it closes. Download the zip from [Releases](https://github.com/rere1123rgb/startup-manager/releases/latest), unzip it and run `StartupManager.exe`.

## 소스로 실행 / 빌드

Python 3.10 이상.

```
pip install -r requirements.txt
python gui.py              # 창
python gui.py --tray       # 트레이로 시작
python launcher.py         # 로그온 때 실행되는 부분 (창 없음)
python build.py            # build_out\ 에 exe 폴더와 zip 생성 (PyInstaller, 버전 번호 = 빌드 시각)
python tests\test_updater.py   # 업데이트 시험
```

## 파일

| 파일 | 내용 |
|---|---|
| `core.py` | 항목 읽기·켜기/끄기·삭제, 관리 항목 실행(중복 확인·지연·최소화·다시 켜기), 로그온 작업 등록 |
| `gui.py` | PyQt6 트레이 GUI |
| `launcher.py` | 소스 실행용 로그온 실행 진입점 |
| `app.py` | exe 진입점 (`--tray`, `--launch`, `--watch`, `--update-selftest`) |
| `updater.py` | 새 버전 확인·받기(크기·SHA-256 확인)·설치 도우미(PowerShell, 백업·되돌리기) |
| `tool/pack_update.py` | 릴리즈에 zip 과 `version.json` 올리기 |
| `tests/test_updater.py` | 업데이트 시험(가짜 exe 로 실제 덮어쓰기·되돌리기) |
| `build.py` | PyInstaller 빌드 |
