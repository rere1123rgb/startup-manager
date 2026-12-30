"""배포본 만들기: python build.py → build_out\dist\StartupManager\ 와 build_out\StartupManager.zip"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / 'build_out'
WORK.mkdir(parents=True, exist_ok=True)

# 아이콘(.ico) 만들기 - GUI 트레이 아이콘과 같은 그림
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtWidgets import QApplication  # noqa: E402
from PyQt6.QtGui import QPixmap, QPainter, QColor  # noqa: E402
from PyQt6.QtCore import Qt, QPoint  # noqa: E402

app = QApplication(sys.argv)
pm = QPixmap(256, 256)
pm.fill(Qt.GlobalColor.transparent)
p = QPainter(pm)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setBrush(QColor('#2f6fd6'))
p.setPen(Qt.PenStyle.NoPen)
p.drawRoundedRect(16, 16, 224, 224, 56, 56)
p.setBrush(QColor('#ffffff'))
p.drawPolygon(*[QPoint(x * 4, y * 4) for x, y in ((24, 17), (24, 47), (48, 32))])
p.end()
png = WORK / 'icon.png'
pm.save(str(png))
from PIL import Image  # noqa: E402
ico = WORK / 'icon.ico'
Image.open(png).save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])

# 판 번호(빌드 시각)와 새 판 확인 주소를 _build_info.py 로 만들어 함께 묶는다(빌드 뒤 지움).
import datetime as _dt  # noqa: E402
STAMP = int(_dt.datetime.now().strftime('%Y%m%d%H%M'))
UPDATE_URL = os.environ.get('SM_UPDATE_URL',
                            'https://github.com/rere1123rgb/startup-manager/releases/latest/download/version.json')
info = HERE / '_build_info.py'
info.write_text(f'BUILD = {STAMP}\nUPDATE_URL = {UPDATE_URL!r}\n', encoding='utf-8')

# 실행 파일 속성(버전·제품 이름). 비어 있으면 정체 모를 파일로 보여 백신 오진을 부르기 쉽다.
_v = (STAMP // 10**8, STAMP // 10**6 % 100, STAMP // 10**4 % 100, STAMP % 10**4)
_vs = '.'.join(map(str, _v))
_props = {'CompanyName': 'rere1123rgb', 'FileDescription': '시작 관리자', 'FileVersion': _vs,
          'InternalName': 'StartupManager', 'OriginalFilename': 'StartupManager.exe',
          'ProductName': '시작 관리자 (StartupManager)', 'ProductVersion': _vs}
ver = WORK / 'version_info.txt'
ver.write_text(
    f'VSVersionInfo(ffi=FixedFileInfo(filevers={_v}, prodvers={_v}, mask=0x3f, flags=0, OS=0x40004, fileType=1),\n'
    "  kids=[StringFileInfo([StringTable('041204B0', ["
    + ', '.join(f'StringStruct({k!r}, {v!r})' for k, v in _props.items())
    + "])]), VarFileInfo([VarStruct('Translation', [0x0412, 1200])])])\n", encoding='utf-8')

cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir',
       '--disable-windowed-traceback',  # 죽으면 오류 창 없이 바로 끝나야 업데이트 되돌리기가 동작한다
       '--name', 'StartupManager', '--icon', str(ico), '--version-file', str(ver),
       '--distpath', str(WORK / 'dist'), '--workpath', str(WORK / 'build'), '--specpath', str(WORK),
       '--hidden-import', 'win32com.shell.shell', '--hidden-import', 'win32timezone', '--hidden-import', 'truststore',
       '--exclude-module', 'torch', '--exclude-module', 'numpy', '--exclude-module', 'tkinter',
       '--exclude-module', 'matplotlib', '--exclude-module', 'pandas',
       str(HERE / 'app.py')]
print(' '.join(cmd), flush=True)
try:
    subprocess.run(cmd, check=True, cwd=HERE)
finally:
    info.unlink(missing_ok=True)

out = WORK / 'dist' / 'StartupManager'
# 사용법은 블로그 글로 안내한다(zip 에 넣지 않음)
zip_base = WORK / 'StartupManager'
(out.parent / 'build-stamp.txt').write_text(str(STAMP), encoding='utf-8')
shutil.make_archive(str(zip_base), 'zip', root_dir=out.parent, base_dir=out.name)
print('완료:', zip_base.with_suffix('.zip'), '판', STAMP, flush=True)
