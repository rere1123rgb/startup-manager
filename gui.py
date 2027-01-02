"""시작 관리자 - PyQt6 GUI.  실행: pythonw gui.py   (자체 점검: python gui.py --selftest)"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QThread, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QBrush, QColor, QFont, QIcon, QKeySequence, QPainter, QPalette, QPixmap, QShortcut
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLayout, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QSystemTrayIcon,
    QTabWidget, QTimeEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import childenv
import core
import updater

APP_TITLE = '시작 관리자'
SERVER_NAME = 'StartupManagerGuiSingleInstance'
ROLE_ENTRY = Qt.ItemDataRole.UserRole
ROLE_GROUP = Qt.ItemDataRole.UserRole + 1   # 묶음 머리 줄의 출처 키(예: folder_user)
ADOPTABLE_PREFIX = ('run_', 'folder_')


# ───────────────────────── 화면 배율 ─────────────────────────
# 글꼴 크기와 스타일시트·여백의 px 를 함께 키운다. 코드에는 100% 기준 값을 적고, scale_tree 가 지금 배율로 바꾼다.

SCALE_MIN, SCALE_MAX, SCALE_STEP = 50, 200, 10
_scale = 1.0


def px(n: float) -> int:
    return round(n * _scale)


def css(text: str) -> str:
    """스타일시트의 px·pt 를 배율대로. 1px 테두리는 그대로 둔다."""
    def one(m):
        n = float(m.group(1))
        return m.group(0) if n <= 1 else f'{round(n * _scale, 1):g}{m.group(2)}' if m.group(2) == 'pt' else f'{px(n)}px'
    return re.sub(r'(\d+(?:\.\d+)?)(px|pt)', one, text)


def scale_tree(root: QWidget) -> None:
    """root 와 그 안의 스타일시트·여백을 지금 배율로 맞춘다. 100% 기준 값을 기억해 두므로 여러 번 불러도 된다."""
    for w in [root, *root.findChildren(QWidget)]:
        cur = w.styleSheet()
        if not cur or w.property('sm_noscale'):
            continue
        base = w.property('sm_css') if cur == w.property('sm_css_set') else cur  # 그사이 코드가 바꿨으면 새 값이 기준
        new = css(base)
        w.setProperty('sm_css', base)
        w.setProperty('sm_css_set', new)
        if new != cur:
            w.setStyleSheet(new)
    for lay in root.findChildren(QLayout):
        base = lay.property('sm_space')
        if isinstance(lay, FlowLayout):
            lay._space = px(lay._base_space)
        elif base:
            margins, spacing = base
            if margins:
                lay.setContentsMargins(*(px(v) for v in margins))
            if spacing is not None:
                lay.setSpacing(px(spacing))


def set_gap(lay: QLayout, margins: tuple | None = None, spacing: int | None = None) -> None:
    """배율을 따라갈 여백·간격(100% 기준). 정하지 않은 기본 간격은 Qt 가 글꼴에 맞춰 알아서 키운다."""
    lay.setProperty('sm_space', (margins, spacing))
    if margins:
        lay.setContentsMargins(*(px(v) for v in margins))
    if spacing is not None:
        lay.setSpacing(px(spacing))


class _ScaleEdit(QLineEdit):
    """배율 숫자 칸. 누르면 전체가 골라져 바로 새 숫자를 칠 수 있고, Esc 면 되돌린다."""
    cancelled = pyqtSignal()

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        QTimer.singleShot(0, self.selectAll)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(ev)


class ScaleBox(QFrame):
    """[ − 100% + ] 화면 배율."""
    changed = pyqtSignal(int)

    def __init__(self, value: int):
        super().__init__()
        self.value = value
        self.setObjectName('scaleBox')
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setStyleSheet('#scaleBox { border:1px solid #c5cad3; border-radius:5px; background:#ffffff; }'
                           '#scaleBox QPushButton { border:none; border-radius:4px; padding:0; background:transparent; font-weight:600; }'
                           '#scaleBox QPushButton:hover { background:#dce7f8; }'
                           '#scaleBox QPushButton:disabled { color:#b0b4bb; }'
                           '#scaleBox QLineEdit { border:none; padding:0; background:transparent; }')
        self.minus, self.plus, self.edit = QPushButton('−'), QPushButton('+'), _ScaleEdit()
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setMaxLength(6)
        self.minus.setToolTip('화면을 작게 (Ctrl + −)')
        self.plus.setToolTip('화면을 크게 (Ctrl + +)')
        self.edit.setToolTip(f'화면 배율. 숫자를 직접 적고 Enter ({SCALE_MIN}~{SCALE_MAX})\nCtrl + 0 을 누르면 100%')
        lay = QHBoxLayout(self)
        set_gap(lay, (2, 2, 2, 2), 0)
        for w in (self.minus, self.edit, self.plus):
            lay.addWidget(w)
        for b in (self.minus, self.plus):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setAutoRepeat(False)
        self.minus.clicked.connect(lambda: self.step(-1))
        self.plus.clicked.connect(lambda: self.step(1))
        self.edit.editingFinished.connect(self._commit)
        self.edit.cancelled.connect(lambda: (self.show_value(), self.edit.clearFocus()))
        self.show_value()

    def show_value(self):
        self.edit.setText(f'{self.value}%')
        self.minus.setEnabled(self.value > SCALE_MIN)
        self.plus.setEnabled(self.value < SCALE_MAX)

    def refit(self):
        fm = self.fontMetrics()
        side = fm.height() + px(6)
        for b in (self.minus, self.plus):
            b.setFixedSize(side, side)
        self.edit.setFixedSize(fm.horizontalAdvance('200%') + px(14), side)

    def step(self, d: int):
        """다음 10% 눈금으로 (105 → 110 / 100)."""
        n = SCALE_STEP
        self.set(((self.value // n) + 1) * n if d > 0 else ((self.value - 1) // n) * n)

    def set(self, value: int):
        value = max(SCALE_MIN, min(SCALE_MAX, value))
        if value != self.value:
            self.value = value
            self.changed.emit(value)
        self.show_value()

    def _commit(self):
        m = re.match(r'\s*(\d+(?:\.\d+)?)\s*%?\s*$', self.edit.text())
        if m:
            self.set(round(float(m.group(1))))
        else:
            self.show_value()  # 숫자가 아니면 그대로
        self.edit.clearFocus()


# ───────────────────────── 백그라운드 작업 ─────────────────────────

class Worker(QThread):
    """함수를 다른 스레드에서 실행하고 (결과, 오류 메시지)를 돌려준다."""
    finished_with = pyqtSignal(object, str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
            self.finished_with.emit(result, '')
        except Exception as e:  # noqa: BLE001 - 사용자에게 메시지로 보여줌
            msg = str(e) or e.__class__.__name__
            self.finished_with.emit(None, msg)


class DownloadWorker(QThread):
    """새 판 zip 을 받는다. 진행(받은 바이트, 전체)과 끝(파일 경로, 오류 글 — 취소면 'cancel')을 알린다."""
    progress = pyqtSignal(int, int)
    done = pyqtSignal(object, str)

    def __init__(self, upd, manifest, parent=None):
        super().__init__(parent)
        self._upd, self._m = upd, manifest
        self.cancel = False

    def run(self):
        try:
            f = self._upd.download(self._m.app, f'StartupManager-{self._m.version}.zip',
                                   progress=lambda g, t: self.progress.emit(g, t), cancelled=lambda: self.cancel)
            self.done.emit(f, '')
        except updater.Cancelled:
            self.done.emit(None, 'cancel')
        except Exception as e:  # noqa: BLE001
            self.done.emit(None, str(e) or e.__class__.__name__)


_GEAR_ICON = None


def gear_icon() -> QIcon:
    """작고 반투명한 톱니바퀴(설정 표시). 64px 로 그려 두고 Qt 가 줄여 쓴다."""
    global _GEAR_ICON
    if _GEAR_ICON is not None:
        return _GEAR_ICON
    from PyQt6.QtGui import QPainterPath, QTransform
    from PyQt6.QtCore import QPointF, QRectF
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = size / 64
        c = QPointF(32 * k, 32 * k)
        body = QPainterPath()
        body.addEllipse(c, 21 * k, 21 * k)
        tooth = QPainterPath()
        tooth.addRoundedRect(QRectF(-7.5 * k, -30 * k, 15 * k, 14 * k), 3.5 * k, 3.5 * k)
        for i in range(6):  # 작게 줄여도 톱니로 보이게 이빨은 6개, 굵게
            t = QTransform()
            t.translate(c.x(), c.y())
            t.rotate(60 * i)
            body = body.united(t.map(tooth))
        hole = QPainterPath()
        hole.addEllipse(c, 9 * k, 9 * k)
        body = body.subtracted(hole)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(96, 112, 136, 95))  # 회청색, 연한 반투명
        p.drawPath(body)
        p.end()
        icon.addPixmap(pm)
    _GEAR_ICON = icon
    return icon


_EASY_ICON = None


def easy_icon() -> QIcon:
    """쉬운 사용 모드 표시: 파란 동그라미 웃는 얼굴."""
    global _EASY_ICON
    if _EASY_ICON is not None:
        return _EASY_ICON
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QPen
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = size / 64
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#2f6fd6'))
        p.drawEllipse(QRectF(2 * k, 2 * k, 60 * k, 60 * k))
        p.setBrush(QColor('#ffffff'))
        p.drawEllipse(QRectF(19 * k, 20 * k, 8 * k, 10 * k))
        p.drawEllipse(QRectF(37 * k, 20 * k, 8 * k, 10 * k))
        pen = QPen(QColor('#ffffff'))
        pen.setWidthF(max(1.2, 5 * k))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(17 * k, 22 * k, 30 * k, 26 * k), 200 * 16, 140 * 16)
        p.end()
        icon.addPixmap(pm)
    _EASY_ICON = icon
    return icon


# 묶음 이름: 쉬운 사용 모드에서는 무엇인지 괄호로 덧붙인다. 마우스를 올리면 자세한 설명(두 모드 모두)
EASY_GROUP_NOTE = {
    'managed': '순서·대기 시간·최소화를 정해서 켬',
    'task': 'Windows 가 정해진 때 켜는 작업',
    'run_hkcu': 'Windows 설정의 "시작 앱" 목록, 내 계정',
    'run_hklm': 'Windows 설정의 "시작 앱" 목록, 모든 계정',
    'run_hklm32': 'Windows 설정의 "시작 앱" 목록, 모든 계정',
    'folder_user': '이 폴더에 넣어 둔 바로 가기, 내 계정',
    'folder_common': '이 폴더에 넣어 둔 바로 가기, 모든 계정',
}
GROUP_HELP = {
    'managed': '시작 관리자가 로그인할 때 직접 켜는 항목입니다.\n'
               '정한 순서대로, 대기 시간·최소화·꺼지면 다시 켜기 설정을 지켜서 켭니다.\n'
               '끌어다 놓아 순서를 바꿀 수 있습니다.',
    'task': 'Windows "작업 스케줄러"에 등록된 작업입니다.\n'
            '로그인할 때, 매일, 부팅할 때처럼 정해진 때에 Windows 가 켭니다.\n'
            '프로그램을 설치할 때 함께 등록되는 경우가 많습니다(업데이트 확인 등).',
    'run_hkcu': 'Windows 레지스트리의 "Run" 목록(내 계정)입니다.\n'
                'Windows 설정 → 앱 → 시작 프로그램, 작업 관리자의 "시작 앱" 탭에 보이는 것들이 대부분 여기에 있습니다.\n'
                '로그인할 때 Windows 가 켭니다.',
    'run_hklm': 'Windows 레지스트리의 "Run" 목록(이 PC 의 모든 계정)입니다.\n'
                'Windows 설정의 "시작 앱"에 보이는 것들이며, 바꾸려면 관리자 권한이 필요할 수 있습니다.',
    'run_hklm32': 'Windows 레지스트리의 "Run" 목록(모든 계정, 32비트 프로그램용)입니다.\n'
                  'Windows 설정의 "시작 앱"에 보이는 것들이며, 바꾸려면 관리자 권한이 필요할 수 있습니다.',
    'folder_user': '"시작프로그램" 폴더(내 계정)에 넣어 둔 바로 가기입니다.\n'
                   '이 폴더에 바로 가기를 넣으면 로그인할 때 Windows 가 켭니다.',
    'folder_common': '"시작프로그램" 폴더(모든 계정)에 넣어 둔 바로 가기입니다.\n'
                     '이 폴더에 바로 가기를 넣으면 누가 로그인하든 Windows 가 켭니다.',
}

EASY_GUIDE = ('아래 표는 이 컴퓨터에 로그인할 때 자동으로 켜지는 프로그램 전부입니다 '
              '(Windows 가 켜는 것과 시작 관리자가 켜는 것).\n'
              '· 로그인할 때 새 프로그램이 켜지게 하려면 → 표 아래 [+ 새 관리 항목…]\n'
              '· 로그인할 때 켜질 필요 없는 프로그램이 있으면 → 그 줄을 누르고 [자동 실행 끄기]\n'
              '· 켜질 때 창이 떠서 거슬리거나, 한꺼번에 켜져서 느리면 → 그 줄을 누르고 [설정 바꾸기]에서 '
              '최소화로 켜기·실행 전 대기 시간을 정하세요')

_LOG_LINE = re.compile(r'^\[(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d\] (.*)$')


def _easy_log_msg(msg: str) -> str | None:
    """실행 기록 한 줄을 일반 사용자용 말로. None 이면 쉬운 사용 모드에서 숨긴다."""
    if msg.startswith(('── 로그인 자동 실행 시작', '── 로그온 실행 시작')):
        return '── 로그인: 프로그램을 켜기 시작합니다 ──'
    if msg.startswith(('── 로그인 자동 실행 끝', '── 로그온 실행 끝')) or msg == '── 끝 ──':
        return '── 다 켰습니다 (꺼지면 다시 켜기로 정한 항목은 계속 감시합니다) ──'
    if msg.startswith(('── 감시만 다시 시작', '감시가 이미 돌고', '자동 실행이 이미 진행 중', '실행기가 이미 돌고')):
        return None
    if msg.startswith('Steam 이 안 켜져 있어'):
        return 'Steam 을 먼저 켰습니다'
    if msg.startswith('Steam 준비 완료'):
        return 'Steam 로그인이 끝나 게임을 켭니다'
    if msg.startswith('Steam 로그인을'):
        return 'Steam 로그인이 오래 걸려 기다리지 않고 게임을 켭니다'
    if msg.startswith(('자동 실행 항목 삭제:', '목록에서 삭제:')):
        m = re.search(r'"([^"]+)"', msg)
        return f'"{m.group(1)}" 을(를) 삭제했습니다' if m else '자동 실행 항목을 삭제했습니다'
    if msg.startswith(('프로그램 오류', '실행기 오류', '감시: 설정을 못 읽음')):
        return '⚠ 시작 관리자에 문제가 생겼습니다 (쉬운 사용 모드를 끄면 자세한 내용이 보입니다)'
    name, sep, rest = msg.partition(': ')
    if not sep:
        return msg
    if name in core.OLD_SELF_ITEM_NAMES:
        name = core.SELF_ITEM_NAME
    if rest.startswith('실행 요청') or ('가 안 보임 (다음 확인 때도' in rest) or rest.startswith('다시 켰는데'):
        return None
    if rest in ('실행됨', '켬', '켜짐') or (rest.startswith('작업 "') and rest.endswith('실행')):
        return f'{name} — 켰습니다'
    if rest.startswith('최소화함'):
        return f'{name} — 최소화했습니다'
    if '최소화 못 함' in rest or ('중단' in rest or '그만둠' in rest) and '최소화' in rest:
        return f'{name} — 최소화하지 못했습니다'
    if rest.startswith('이미 실행 중'):
        return f'{name} — 이미 켜져 있어서 그대로 둠'
    if rest.startswith('실행 파일이 없음'):
        return f'⚠ {name} — 실행 파일을 찾지 못해 켜지 못했습니다'
    if '감시를 멈춤' in rest:
        return (f'⚠ {name} — 다시 켜도 찾지 못해 감시를 멈췄습니다. '
                '[설정 바꾸기] → [실행 중인 프로그램에서 고르기…]로 다시 정해 주세요')
    if '실패' in rest or '안 켜짐' in rest or rest.startswith(('예외', '확인 중 예외', '감시 중 예외')):
        return f'⚠ {name} — 켜지 못했습니다 (쉬운 사용 모드를 끄면 자세한 내용이 보입니다)'
    if '감시를 다시 시작' in rest:
        return f'{name} — 감시를 다시 시작합니다'
    if '끄고 다시 켬' in rest:
        return f'{name} — 드라이브가 사라져 껐다가 다시 켰습니다'
    if rest.endswith('→ 다시 켬'):
        return f'{name} — 꺼져 있어서 다시 켰습니다'
    if '번 넘게 다시 켜서' in rest:
        return f'{name} — 자꾸 꺼져서 30분 동안 다시 켜기를 일시 중지합니다'
    if rest.startswith('끄지 못함'):
        return f'⚠ {name} — 끄지 못했습니다 (권한이 부족할 수 있음)'
    return msg


def easy_log(text: str) -> str:
    out = []
    for line in text.splitlines():
        m = _LOG_LINE.match(line)
        if not m:
            continue  # 여러 줄 오류의 나머지 줄 등은 숨긴다
        msg = _easy_log_msg(m.group(2))
        if msg is not None:
            out.append(f'{core.when_text(m.group(1))}   {msg}')
    return '\n'.join(out)


class EntryTree(QTreeWidget):
    """메인 목록. '시작 관리자가 켜는 항목'은 끌어다 놓아 순서를 바꿀 수 있다(다른 묶음은 끌 수 없음).
    표 자체는 옮기지 않고 moved(항목 id, 새 위치) 만 알린다 — 설정을 고친 뒤 목록을 다시 그린다."""
    moved = pyqtSignal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    @staticmethod
    def _managed(it) -> bool:
        e = it.data(0, ROLE_ENTRY) if it else None
        return bool(e and e.source == 'managed')

    def _managed_head(self):
        for i in range(self.topLevelItemCount()):
            h = self.topLevelItem(i)
            if h.childCount() and self._managed(h.child(0)):
                return h
        return None

    def startDrag(self, actions):
        if self._managed(self.currentItem()):
            super().startDrag(actions)

    def _target_index(self, pos) -> int | None:
        head = self._managed_head()
        it = self.itemAt(pos)
        if head is None or it is None:
            return None
        if it is head:
            return 0
        if not self._managed(it):
            return None
        idx = head.indexOfChild(it)
        rect = self.visualItemRect(it)
        return idx + (1 if pos.y() > rect.center().y() else 0)

    def dragMoveEvent(self, ev):
        if self._managed(self.currentItem()) and self._target_index(ev.position().toPoint()) is not None:
            super().dragMoveEvent(ev)
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dropEvent(self, ev):
        cur = self.currentItem()
        target = self._target_index(ev.position().toPoint())
        ev.ignore()  # 표는 직접 옮기지 않는다
        if not self._managed(cur) or target is None:
            return
        head = self._managed_head()
        src = head.indexOfChild(cur)
        new = target - 1 if target > src else target
        if new != src:
            self.moved.emit(cur.data(0, ROLE_ENTRY).managed_id, new - src)


# ───────────────────────── 화면 크기에 맞추기 ─────────────────────────

def current_screen_geometry():
    """마우스가 있는 모니터(없으면 주 모니터)의 작업 영역(작업 표시줄 제외)."""
    from PyQt6.QtGui import QCursor, QGuiApplication
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    return screen.availableGeometry()


def fit_to_screen(widget, w_ratio: float, h_ratio: float, min_w: int, min_h: int,
                  want_w: int | None = None, want_h: int | None = None) -> None:
    """창 크기를 모니터 작업 영역 비율로 정하고 가운데에 놓는다. 화면보다 커지지 않게 한다."""
    geo = current_screen_geometry()
    max_w, max_h = int(geo.width() * 0.95), int(geo.height() * 0.95)
    w = want_w if want_w is not None else int(geo.width() * w_ratio)
    h = want_h if want_h is not None else int(geo.height() * h_ratio)
    w = min(max(w, min(min_w, max_w)), max_w)
    h = min(max(h, min(min_h, max_h)), max_h)
    widget.resize(w, h)
    widget.move(geo.x() + (geo.width() - w) // 2, geo.y() + (geo.height() - h) // 2)
    # 제목 표시줄 높이와 최소 크기는 창이 뜬 뒤에야 정확히 알 수 있으므로, 뜬 직후 한 번 더 가운데로 맞춘다.
    QTimer.singleShot(0, lambda: recenter(widget, geo))


def recenter(widget, geo) -> None:
    f = widget.frameGeometry()
    x = geo.x() + max(0, (geo.width() - f.width()) // 2)
    y = geo.y() + max(0, (geo.height() - f.height()) // 2)
    widget.move(x, y)


def on_some_screen(widget) -> bool:
    from PyQt6.QtGui import QGuiApplication
    frame = widget.frameGeometry()
    return any(s.availableGeometry().intersects(frame) for s in QGuiApplication.screens())


class FlowLayout(QLayout):
    """폭이 모자라면 다음 줄로 넘기는 배치 (버튼 줄이 좁은 화면에서 창 밖으로 나가지 않게)."""

    def __init__(self, parent=None, spacing: int = 8, align_right: bool = False):
        super().__init__(parent)
        self._items = []
        self._base_space = spacing
        self._space = px(spacing)
        self._right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def addWidgets(self, *widgets):
        for w in widgets:
            self.addWidget(w)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    def sizeHint(self):
        # 바라는 크기 = 한 줄에 다 놓았을 때
        w, h, n = 0, 0, 0
        for it in self._items:
            if it.widget() and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            sh = it.sizeHint()
            w += sh.width() + (self._space if n else 0)
            h = max(h, sh.height())
            n += 1
        m = self.contentsMargins()
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            if it.widget() and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, apply: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        rows, row, row_w = [], [], 0
        for it in self._items:
            w = it.widget()
            if w is not None and not w.isVisibleTo(w.parentWidget()):
                continue
            sh = it.sizeHint()
            add = sh.width() + (self._space if row else 0)
            if row and row_w + add > r.width():
                rows.append((row, row_w))
                row, row_w = [], 0
                add = sh.width()
            row.append((it, sh))
            row_w += add
        if row:
            rows.append((row, row_w))
        y = r.y()
        for row, row_w in rows:
            h = max(sh.height() for _, sh in row)
            x = r.x() + (max(0, r.width() - row_w) if self._right else 0)
            for it, sh in row:
                if apply:
                    it.setGeometry(QRect(QPoint(x, y), sh))
                x += sh.width() + self._space
            y += h + self._space
        return y - r.y() - (self._space if rows else 0) + m.top() + m.bottom()


class ElideLabel(QLabel):
    """긴 경로를 가운데를 줄여(…) 한 줄로 보여 준다. 전체는 툴팁으로."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ''
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(80)

    def setFullText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, max(20, self.width())))


def make_box(parent, icon, text: str, yes_no: bool = False) -> QMessageBox:
    """한국어 버튼의 메시지 창. 긴 줄(경로 등)이 중간에서 끊기지 않게 글자 칸 최소 폭을 잡는다."""
    std = QMessageBox.StandardButton
    box = QMessageBox(icon, APP_TITLE, text, (std.Yes | std.No) if yes_no else std.Ok, parent)
    if yes_no:
        box.button(std.Yes).setText('예')
        box.button(std.No).setText('아니요')
        box.setDefaultButton(std.No)
    else:
        box.button(std.Ok).setText('확인')
    # QMessageBox 는 스스로 폭을 좁게 잡아 긴 줄을 아무 데서나 끊으므로, 맨 아래에 폭만 차지하는 빈칸을 넣어 넓힌다
    from PyQt6.QtWidgets import QSpacerItem
    fm = box.fontMetrics()
    longest = max((fm.horizontalAdvance(line) for line in text.splitlines()), default=0)
    limit = int(current_screen_geometry().width() * 0.8)
    want = min(longest + px(140), limit)  # 140 = 아이콘·여백
    grid = box.layout()
    grid.addItem(QSpacerItem(want, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding),
                 grid.rowCount(), 0, 1, grid.columnCount())
    return box


def show_warning(parent, text: str) -> None:
    make_box(parent, QMessageBox.Icon.Warning, text).exec()


# ───────────────────────── 실행 중인 프로그램에서 고르기 ─────────────────────────

class FindProcessDialog(QDialog):
    """실행 중인 프로그램에서 고르기. 지금 떠 있는 프로그램 목록을 먼저 보여 주고, [실행 파일 실행해보기]를 누르면
    이 항목을 켜서 새로 뜬 것을 맨 위에 '방금 켜짐'으로 붙인다. 고르면 (프로그램 이름, 창 제목)을 돌려준다."""

    def __init__(self, parent, item: core.Item, can_launch: bool):
        super().__init__(parent)
        self.item = item
        self.result_pair: tuple[str, str] | None = None
        self.picked: dict | None = None
        self.result_cmd = ''
        self.setWindowTitle('실행 중인 프로그램에서 고르기')
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(['프로그램', '창 제목', '위치'])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.itemDoubleClicked.connect(lambda *_: self._choose())
        self.tree.itemSelectionChanged.connect(self._sync)
        self._run_label = {'steam': '게임 실행해보기', 'task': '작업 실행해보기'}.get(item.type, '실행 파일 실행해보기')
        self.btn_run = QPushButton(self._run_label)
        self.btn_run.setEnabled(can_launch)
        self.btn_run.setToolTip('이 항목을 한 번 켜서, 새로 뜬 프로그램을 목록 맨 위에 보여 줍니다 (실제로 켜집니다)'
                                if can_launch else '실행 파일(또는 Steam AppId·작업 이름)을 먼저 정하면 쓸 수 있습니다')
        self.btn_ok = QPushButton('선택')
        self.btn_cancel = QPushButton('취소')
        self.btn_reload = QPushButton('새로 고침')
        self.btn_reload.setToolTip('지금 실행 중인 프로그램 목록을 다시 읽습니다')
        self.btn_reload.clicked.connect(lambda: (self._load_base(), self._refresh()))
        self.btn_run.clicked.connect(self._start_launch)
        self.btn_ok.clicked.connect(self._choose)
        self.btn_cancel.clicked.connect(self.reject)
        btns = QWidget()
        bf = FlowLayout(btns, align_right=True)
        bf.addWidgets(self.btn_reload, self.btn_run, self.btn_ok, self.btn_cancel)
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addWidget(self.tree, 1)
        lay.addWidget(btns)
        fit_to_screen(self, 0.5, 0.5, 640, 420)
        self._before: set[int] = set()
        self._new: dict[int, dict] = {}
        self._base: list[dict] = []
        self._timer = QTimer(self)
        self._timer.setInterval(700)
        self._timer.timeout.connect(self._poll)
        self._t0 = 0.0
        self._launched = False
        self._worker = None
        self._load_base()
        self.info.setText('지금 실행 중인 프로그램입니다. 이 항목으로 켜지는 프로그램을 고르세요.'
                          + (f'\n아직 안 켜져 있으면 [{self._run_label}]를 누르세요. 새로 뜬 것이 맨 위에 붙습니다.' if can_launch else ''))
        self._refresh()

    def _load_base(self):
        home = core.item_home_dir(self.item).lower().rstrip('\\')
        if home.startswith(os.environ.get('WINDIR', r'C:\Windows').lower()):
            home = ''  # Windows 폴더 안이면 '같은 폴더' 기준이 의미 없다(시스템 프로그램이 잔뜩 걸림)
        titles = core.window_titles()
        me = os.getpid()
        rows = []
        for p in core.process_list():
            pid = p['pid']
            if pid == me:
                continue
            path = core.process_path(pid)
            in_home = bool(home) and path.lower().startswith(home)
            if p['name'].lower() in core.NOISE_EXES:
                continue
            if pid in titles or in_home:
                rows.append({'pid': pid, 'name': p['name'], 'path': path, 'title': (titles.get(pid) or [''])[0],
                             'home': in_home, 'alive': True})
        rows.sort(key=lambda r: (not r['home'], not r['title'], r['title'].lower(), r['name'].lower()))
        self._base = rows

    def _refresh(self):
        new = sorted(self._new.values(),
                     key=lambda r: (not r.get('likely'), not r['alive'], not r.get('title'), r['name'].lower()))
        new_pids = {r['pid'] for r in new}
        rows = new + [r for r in self._base if r['pid'] not in new_pids]
        sel = self._selected_pid()
        self.tree.clear()
        grey = QBrush(QColor('#9a9a9a'))
        hi = QBrush(QColor('#fff6d6'))
        for r in rows:
            name = r['name'] + ('   (실제 프로그램인 것 같음)' if r.get('likely') else
                                '   (방금 켜짐)' if r.get('new') and r['alive'] else
                                '   (켜졌다 꺼짐)' if r.get('new') else '')
            it = QTreeWidgetItem([name, r.get('title', ''), r.get('path', '')])
            it.setData(0, ROLE_ENTRY, r)
            it.setToolTip(2, r.get('path', ''))
            if r.get('new') and r['alive']:
                f = it.font(0)
                f.setBold(True)
                for c in range(3):
                    it.setBackground(c, hi)
                it.setFont(0, f)
            if not r.get('alive', True):
                for c in range(3):
                    it.setForeground(c, grey)
            self.tree.addTopLevelItem(it)
            if sel == r['pid']:
                self.tree.setCurrentItem(it)
        w = max(200, self.tree.viewport().width())
        self.tree.setColumnWidth(0, int(w * 0.30))
        self.tree.setColumnWidth(1, int(w * 0.38))
        self._sync()

    def _selected_pid(self):
        it = self.tree.currentItem()
        r = it.data(0, ROLE_ENTRY) if it else None
        return r['pid'] if r else None

    def _sync(self):
        it = self.tree.currentItem()
        r = it.data(0, ROLE_ENTRY) if it else None
        self.btn_ok.setEnabled(bool(r and r.get('alive', True)))

    def _start_launch(self):
        import time
        self.btn_run.setEnabled(False)
        self._before = {p['pid'] for p in core.process_list()}
        self._t0 = time.time()
        tmp = core.Item(name=self.item.name, type=self.item.type, path=self.item.path, args=self.item.args,
                        workdir=self.item.workdir, appid=self.item.appid, task=self.item.task, process='-')
        self.info.setText(f'"{self.item.name}"을(를) 켜는 중입니다… 새로 뜬 프로그램이 맨 위에 "방금 켜짐"으로 붙습니다.')
        self._worker = Worker(lambda: core.launch_item(tmp), self)
        self._worker.finished_with.connect(lambda r, e: setattr(self, '_launched', True))
        self._worker.start()
        self._timer.start()

    def _poll(self):
        import time
        procs = core.process_list()
        alive = {p['pid'] for p in procs}
        me = os.getpid()
        titles = core.window_titles()
        for p in procs:
            pid = p['pid']
            if pid in self._before or pid == me or pid in self._new:
                continue
            if p['name'].lower() in core.NOISE_EXES and pid not in titles:
                continue
            self._new[pid] = {'pid': pid, 'name': p['name'], 'path': core.process_path(pid), 'new': True}
        for pid, r in self._new.items():
            r['alive'] = pid in alive
            if r['alive'] and titles.get(pid):
                r['title'] = titles[pid][0]
        # 켠 파일은 곧 꺼지고 다른 것(특히 powershell·python 같은 실행기)만 남아 있으면 그게 실제 프로그램일 가능성이 높다
        launched = Path(self.item.path).name.lower() if self.item.type == 'exe' and self.item.path else ''
        live_new = [r for r in self._new.values() if r['alive']]
        launched_alive = any(r['name'].lower() == launched for r in live_new)
        for r in self._new.values():
            r['likely'] = False
        if launched and not launched_alive and live_new:
            generic = [r for r in live_new if r['name'].lower() in core.GENERIC_EXES]
            pick = generic or (live_new if len(live_new) == 1 else [])
            for r in pick:
                r['likely'] = True
        self._refresh()
        elapsed = time.time() - self._t0
        live = [r for r in self._new.values() if r['alive']]
        if self._launched and elapsed > 8 and not live:
            self._timer.stop()
            self.info.setText('새로 뜬 프로그램이 없습니다. 이미 켜져 있는 것 같습니다. 아래 목록에서 고르세요.'
                              ' (이 프로그램 폴더에 있는 것을 맨 위에 두었습니다)')
        elif any(r.get('likely') for r in live) and elapsed > 3:
            self.info.setText('실행 파일은 곧 꺼지고 다른 프로그램이 대신 실행 중입니다. 맨 위 "실제 프로그램인 것 같음"을 고르세요.\n'
                              '(고르면 확인할 프로그램과 구분 키워드가 자동으로 채워집니다)')
        elif live and elapsed > 3:
            self.info.setText('맨 위 "방금 켜짐"이 새로 뜬 프로그램입니다. 켜고 싶던 것을 고르세요(창 제목이 보이는 게 보통 맞습니다).')
        if elapsed > 60:
            self._timer.stop()

    def _choose(self):
        it = self.tree.currentItem()
        r = it.data(0, ROLE_ENTRY) if it else None
        if not r or not r.get('alive', True):
            return
        same = sum(1 for p in core.process_list() if p['name'].lower() == r['name'].lower())
        # 같은 이름이 여럿이거나 여럿이 같이 쓰는 이름(python 등)이면 창 제목으로 구분(창 제목이 있을 때)
        generic = r['name'].lower() in core.GENERIC_EXES
        need = same > 1 or generic
        cmd = core.suggest_match(r['pid'], r['name'], same) if generic else ''
        title = r.get('title', '') if need and not cmd else ''
        if need and not cmd and not title:
            cmd = core.suggest_match(r['pid'], r['name'], same)
        self.result_pair = (r['name'], title)
        self.result_cmd = cmd
        self.picked = r
        self.accept()

    def done(self, code):
        self._timer.stop()
        super().done(code)


# ───────────────────────── 항목 편집 대화상자 ─────────────────────────

class ItemDialog(QDialog):
    TYPES = [('exe', '실행 파일'), ('steam', 'Steam 게임'), ('task', '작업 스케줄러 작업')]

    def __init__(self, parent=None, item: core.Item | None = None):
        super().__init__(parent)
        self.setWindowTitle('관리 항목 설정' if item else '새 관리 항목')
        self._src = item
        self._result: core.Item | None = None

        self.name_edit = QLineEdit()
        self.type_combo = QComboBox()
        for key, label in self.TYPES:
            # 작업 스케줄러 작업은 새로 만들 수 없다(Windows 작업 스케줄러에서 직접 등록). 예전에 만든 작업 항목은 그대로 고칠 수 있게 둔다
            if key == 'task' and not (item and item.type == 'task'):
                continue
            self.type_combo.addItem(label, key)

        # 종류별 입력 칸
        self.stack = QStackedWidget()
        # exe
        exe_page = QWidget()
        ef = QFormLayout(exe_page)
        ef.setContentsMargins(0, 0, 0, 0)
        self.path_edit = QLineEdit()
        browse = QPushButton('찾아보기…')
        browse.clicked.connect(self._browse_path)
        row = QHBoxLayout()
        row.addWidget(self.path_edit, 1)
        row.addWidget(browse)
        ef.addRow('실행 파일', row)
        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText('보통 비워 둠')
        self.workdir_edit = QLineEdit()
        self.workdir_edit.setPlaceholderText('비우면 실행 파일이 있는 폴더')
        wb = QPushButton('찾아보기…')
        wb.clicked.connect(self._browse_dir)
        self.stack.addWidget(exe_page)
        # steam
        steam_page = QWidget()
        sf = QFormLayout(steam_page)
        sf.setContentsMargins(0, 0, 0, 0)
        self.appid_spin = QSpinBox()
        self.appid_spin.setRange(0, 2_147_483_647)
        self.appid_spin.setGroupSeparatorShown(False)
        sf.addRow('Steam AppId', self.appid_spin)
        self.stack.addWidget(steam_page)
        # task
        task_page = QWidget()
        tf = QFormLayout(task_page)
        tf.setContentsMargins(0, 0, 0, 0)
        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText('작업 스케줄러 루트 폴더에 있는 작업 이름')
        tf.addRow('작업 이름', self.task_edit)
        self.stack.addWidget(task_page)

        self.process_edit = QLineEdit()
        self.process_edit.setToolTip('켜진 뒤 작업 관리자 "세부 정보" 탭에 보이는 이름.\n'
                                     '이미 켜져 있는지 확인, 꺼졌는지 감시, 최소화할 창 찾기에 씁니다.\n'
                                     '실행 파일과 확인할 프로그램이 다를 때 적습니다 (예: Update.exe 로 켜면 Discord.exe).\n'
                                     '- 를 적으면 확인하지 않습니다.')
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 600)
        self.delay_spin.setSuffix(' 초')
        delay_row = QHBoxLayout()
        delay_row.addWidget(self.delay_spin)
        delay_row.addWidget(QLabel('기다린 뒤 켜기'))
        delay_row.addStretch(1)
        # 켜는 요일: 흔한 셋은 목록에서, 나머지는 '직접 고르기'로 요일 단추를 펼친다
        self.days_combo = QComboBox()
        for label, days in (('매일', ()), ('평일만 (월~금)', core.WEEKDAYS), ('주말만 (토·일)', core.WEEKEND),
                            ('요일 직접 고르기', None)):
            self.days_combo.addItem(label, days)
        days_row = QHBoxLayout()
        days_row.addWidget(self.days_combo)
        # 켜는 시간: 요일 옆에 둬 줄을 늘리지 않는다
        self.hours_check = QCheckBox('이 시간에만')
        self.hours_check.setToolTip('켜면, 이 시간 안에 로그인했을 때와 이 시간이 됐을 때만 켭니다')
        self.from_edit, self.to_edit = QTimeEdit(QTime(9, 0)), QTimeEdit(QTime(18, 0))
        days_row.addSpacing(px(8))
        days_row.addWidget(self.hours_check)
        for x in (self.from_edit, self.to_edit):
            x.setDisplayFormat('HH:mm')
            x.setButtonSymbols(QTimeEdit.ButtonSymbols.NoButtons)
            x.setAlignment(Qt.AlignmentFlag.AlignCenter)
            x.setEnabled(False)
            self.hours_check.toggled.connect(x.setEnabled)
        days_row.addWidget(self.from_edit)
        days_row.addWidget(QLabel('~'))
        days_row.addWidget(self.to_edit)
        days_row.addWidget(self._help_btn('켜는 요일·시간', (
            '로그인한 때가 고른 요일·시간일 때만 켭니다. (이 PC 의 시계 기준)\n'
            '  예) 메신저를 "주말만"으로 두면, 월~금에 로그인할 때는 켜지 않습니다.\n\n'
            '  · 이미 켜져 있는 프로그램을 끄지는 않습니다.\n'
            '  · 로그인할 때만 켭니다. 절전에서 깨어날 때도 켜려면 아래 "절전에서 깨어날 때도 켜기"를 켜세요.\n'
            '  · "꺼지면 다시 켜기"도 고른 요일·시간에만 동작합니다.\n'
            '     PC 를 켜 둔 채 고른 요일·시간이 되면, 그때 꺼져 있는 것으로 보고 켭니다.\n'
            '  · 공휴일은 따로 구분하지 않습니다.\n\n'
            '[이 시간에만]을 켜면\n'
            '  · 미리 로그인해 뒀어도 시작 시간이 되면 켭니다.\n'
            '  · 시간이 지나도 켜져 있는 프로그램을 끄지는 않습니다.\n'
            '  · 22:00 ~ 02:00 처럼 적으면 다음 날 새벽까지입니다. 요일은 시작한 날로 봅니다.')))
        days_row.addStretch(1)
        self._day_boxes = [QCheckBox(n) for n in core.DAY_NAMES]
        self._day_picker = QWidget()
        dl = QHBoxLayout(self._day_picker)
        dl.setContentsMargins(0, 0, 0, 0)
        for b in self._day_boxes:
            dl.addWidget(b)
        dl.addStretch(1)
        self.days_combo.currentIndexChanged.connect(self._days_changed)
        self.wake_check = QCheckBox('절전에서 깨어날 때도 켜기')
        self.wake_check.setToolTip('PC 가 절전·최대 절전에서 깨어났을 때, 켜는 요일이고 꺼져 있으면 켭니다.\n'
                                   '직접 꺼 둔 프로그램도 깨어날 때마다 다시 켜집니다.')
        self.window_combo = QComboBox()
        self.window_combo.addItem('보통', 'normal')
        self.window_combo.addItem('최소화', 'minimized')
        self.window_combo.addItem('창 닫기 (트레이로 보내기)', 'closed')
        window_row = QHBoxLayout()
        window_row.addWidget(self.window_combo)
        window_row.addWidget(self._help_btn('창 상태', (
            '켠 뒤 창을 어떻게 할지 정합니다.\n\n'
            '  · 보통: 그대로 둡니다.\n'
            '  · 최소화: 작업 표시줄로 내립니다.\n'
            '  · 창 닫기: 창이 뜨면 X 를 누른 것처럼 닫습니다.\n'
            '     닫아도 꺼지지 않고 트레이(시계 옆)에 남는 프로그램에 쓰세요. (예: 메신저)\n\n'
            '닫으면 아예 꺼지는 프로그램에는 "창 닫기"를 쓰지 마세요.\n'
            '그런 프로그램으로 확인되면 실행 기록에 남기고, 다음 로그인 전까지는 다시 닫지 않습니다.')))
        window_row.addStretch(1)
        self.net_check = QCheckBox('인터넷이 연결된 뒤 켜기')
        self.net_check.setToolTip('인터넷이 아직 안 되면 다른 항목을 먼저 켜고, 연결되면 이 항목을 켭니다.\n'
                                  '연결되지 않으면 켜지 않습니다.')
        # 이 항목 전체의 켬/끔: 가장 중요하므로 창 맨 위에 색 있는 띠로 둔다
        self.enabled_check = QCheckBox('로그인할 때 자동 실행')
        self.enabled_check.setToolTip('끄면 설정은 남겨 두고 로그인해도 켜지 않습니다. 목록의 [자동 실행 켜기/끄기]와 같습니다')
        self.enabled_hint = QLabel()
        self.enabled_bar = QFrame()
        self.enabled_bar.setObjectName('enabledBar')
        eb = QHBoxLayout(self.enabled_bar)
        set_gap(eb, (10, 7, 10, 7), 10)
        eb.addWidget(self.enabled_check)
        eb.addWidget(self.enabled_hint)
        eb.addStretch(1)
        self.enabled_check.toggled.connect(self._paint_enabled)
        self.enabled_check.setChecked(True)
        self.cmd_edit = QLineEdit()  # 구분 글자 (Item.match, 명령줄) — 고급 설정
        self.cmd_edit.setPlaceholderText('예: my_script.py   (여러 개는 쉼표로: server.js, --port 3000)')
        # 줄바꿈은 직접 넣는다(자동 줄바꿈 라벨은 폼에서 높이를 크게 잡아 아래로 빈칸이 생김)
        self.cmd_help = ('대부분 비워 두면 됩니다.\n\n'
                         '이럴 때 쓰세요:\n'
                         '  · 같은 이름의 프로그램이 여러 개 돌 때, 그중 이 항목만 골라내려고\n'
                         '      예) pythonw.exe 로 스크립트를 여러 개 켜 두는 경우\n\n'
                         '실행 명령줄(경로·인수)에 이 글자가 든 것만 이 항목으로 봅니다.\n'
                         '  · pythonw.exe C:\\Tools\\backup.py  →  backup.py\n'
                         '  · node.exe server.js --port 3000  →  server.js\n'
                         '  · chrome.exe --profile-directory="Profile 2"  →  Profile 2\n'
                         '일부만 적어도 되고 대소문자는 가리지 않습니다. python 항목은 비우면 스크립트 이름을 씁니다.\n\n'
                         '쉼표로 여러 개 적으면 아래에 체크가 나타납니다.\n'
                         '켜 두면 적은 글자가 모두 들어 있어야 하고, 끄면 하나라도 들어 있으면 같은 프로그램으로 봅니다.')
        self.cmd_edit.setToolTip('같은 이름(예: pythonw.exe)으로 여러 개가 돌 때 이 항목을 골라내는 글자.\n'
                                 '실행 명령줄(파일 경로·인수)에 들어 있는 글자입니다. 일부만 적어도 되고 대소문자는 가리지 않습니다.')
        self.match_edit = QLineEdit()  # 창 제목 칸 (Item.title)

        self.match_edit.setToolTip('이 글자가 제목에 든 창이 떠 있으면, 이 항목이 켜져 있는 것으로 봅니다.\n'
                                   '그러면 중복으로 켜지 않고, "꺼지면 다시 켜기"도 켜지 않습니다.\n'
                                   '일부만 적어도 되고 대소문자는 가리지 않습니다. 비우면 창 제목은 보지 않습니다.\n'
                                   '예: 카카오톡 / - Discord / 제목 없음 - 메모장')
        self.restart_check = QCheckBox('꺼지면 다시 켜기')
        self.every_spin = QSpinBox()
        self.every_unit = QComboBox()  # 분 / 초 로 바꿔 보기
        self.every_unit.addItem('분', 60)
        self.every_unit.addItem('초', 1)
        self._every_shown = 60  # 지금 칸에 보이는 단위(초로 몇)
        self._set_every(core.WATCH_INTERVAL)
        self.every_unit.currentIndexChanged.connect(lambda *_: self._set_every(self._every_sec(), self.every_unit.currentData()))
        every_row = QHBoxLayout()
        every_row.addWidget(self.every_spin)
        every_row.addWidget(self.every_unit)
        every_row.addWidget(QLabel('마다 확인'))
        every_row.addStretch(1)
        every_hint = QLabel('일부러 잠깐 끄는 프로그램이면 길게 두세요.\n'
                            '10분 안에 5번 넘게 꺼지면 30분 동안 일시 중지한 뒤 다시 확인합니다.')
        every_hint.setStyleSheet('color:#777;')
        for x in (self.every_spin, self.every_unit):
            self.restart_check.toggled.connect(x.setEnabled)
            x.setEnabled(False)
        self.check_path_edit = QLineEdit()
        self.check_path_edit.setPlaceholderText('보통 비워 둠   (필요 시 작성 예시: Z:\\)')
        # 확인할 경로도 '꺼지면 다시 켜기'를 켰을 때만 쓰이므로 확인 주기처럼 함께 막는다
        self.restart_check.toggled.connect(self.check_path_edit.setEnabled)
        self.check_path_edit.setEnabled(False)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.addRow('이름', self.name_edit)
        self._type_row = QHBoxLayout()
        self._type_row.addWidget(self.type_combo)
        self._type_row.addStretch(1)
        form.addRow('종류', self._type_row)

        note = QLabel('이미 실행 중인 프로그램은 자동으로 건너뜁니다 (중복 실행 방지).')
        note.setStyleSheet('color:#888; font-size:9pt;')
        note.setWordWrap(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('확인')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        form2 = QFormLayout()
        form2.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.btn_find = QPushButton('실행 중인 프로그램에서 고르기…')
        self.btn_find.setToolTip('지금 실행 중인 프로그램 중에서 고릅니다. 아직 안 켜져 있으면 그 창에서 실행해 볼 수 있습니다')
        self.btn_find.clicked.connect(self._find)
        self._type_row.addWidget(self.btn_find)  # 종류 옆에 둔다
        self.find_status = QLabel()
        form.addRow('', self.find_status)        # 고른 결과(✓ 지금 실행 중)는 그 버튼 바로 아래에
        form.setRowVisible(self.find_status, False)
        self._form1 = form
        # 창 제목: 보통은 안 채워도 되므로 기본은 꺼 둔다(체크하면 입력 가능)
        self.title_check = QCheckBox('창 제목')
        self.title_check.setToolTip('켜면, 이 글자가 제목에 든 창이 떠 있을 때 켜져 있는 것으로 봅니다.\n'
                                    '보통은 켜지 않아도 됩니다.')
        self.title_check.toggled.connect(self.match_edit.setEnabled)
        self.title_check.toggled.connect(lambda *_: self._set_adv_label())
        self.match_edit.setEnabled(False)
        title_row = QHBoxLayout()
        title_row.addWidget(self.match_edit, 1)
        title_row.addWidget(self._help_btn('창 제목', (
            '대부분 쓰지 않아도 됩니다. (기본은 꺼져 있음)\n\n'
            '이럴 때 쓰세요:\n'
            '  · 확인할 프로그램 이름만으로는 이 항목인지 구분이 안 될 때\n'
            '      예) 같은 프로그램으로 창을 여러 개 띄우는데 그중 하나만 관리하고 싶을 때\n\n'
            '이 글자가 제목에 든 창이 떠 있으면, 이 항목이 켜져 있는 것으로 봅니다.\n'
            '그러면 중복으로 켜지 않고, "꺼지면 다시 켜기"도 켜지 않습니다.\n'
            '  · 카카오톡 이라고 적으면\n'
            '      제목에 "카카오톡"이라는 단어가 들어간 창이 떠 있을 때 켜져 있는 것으로 봅니다.\n'
            '  · - Discord 라고 적으면\n'
            '      제목이 "일반 - 내 서버 - Discord" 처럼 "- Discord"가 들어간 창을 찾습니다.\n'
            '일부만 적어도 되고 대소문자는 가리지 않습니다.')))
        self._form2 = form2
        form2.addRow('', self.restart_check)

        # 고급 설정(기본 접힘). 목적별로 묶는다: [켜는 방법] 인수·작업 폴더 / [켜져 있는지 확인하는 방법] 확인할 프로그램·구분 글자·창 제목.
        # 확인할 경로는 '꺼지면 다시 켜기' 묶음 안에 두되, 고급 설정을 펼쳤을 때만 보인다
        adv = QFormLayout()
        adv.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.adv_toggle = QPushButton()
        self.adv_toggle.setFlat(True)
        self.adv_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adv_toggle.setStyleSheet('QPushButton { color:#2f6fd6; border:none; padding:4px 0; text-align:left;'
                                      ' background:transparent; }'
                                      'QPushButton:hover { color:#1a4fa8; text-decoration:underline; }')
        self.adv_toggle.clicked.connect(lambda: self._set_adv_open(not self._adv_open))

        def section(text):
            lbl = QLabel(text)
            lbl.setStyleSheet('color:#4b5563; font-weight:600; padding-top:6px;')
            return lbl

        hdr_run = section('켜는 방법')
        adv.addRow(hdr_run)
        args_row = QHBoxLayout()
        args_row.addWidget(self.args_edit, 1)
        args_row.addWidget(self._help_btn('인수', (
            '대부분 비워 두면 됩니다.\n\n'
            '이럴 때 쓰세요:\n'
            '  · 프로그램에 "트레이로 켜기"·"조용히 켜기" 같은 옵션이 있을 때 (예: -silent, --minimized)\n'
            '  · 스크립트를 켤 때 (실행 파일이 pythonw.exe 면 여기에 스크립트 경로)\n'
            '  · 같은 프로그램을 다른 프로필로 켤 때\n\n'
            '실행 파일을 켤 때 뒤에 붙여 넘기는 값입니다.\n'
            '바로 가기 속성 "대상" 칸에서 실행 파일 경로 뒤에 붙은 부분과 같습니다.\n'
            '  · steam.exe -silent  →  -silent\n'
            '  · pythonw.exe C:\\Tools\\backup.py  →  C:\\Tools\\backup.py\n'
            '  · chrome.exe --profile-directory="Profile 2"  →  --profile-directory="Profile 2"\n'
            '어떤 옵션이 있는지는 프로그램마다 다릅니다.')))
        adv.addRow('인수', args_row)
        wd_row = QHBoxLayout()
        wd_row.addWidget(self.workdir_edit, 1)
        wd_row.addWidget(wb)
        wd_row.addWidget(self._help_btn('작업 폴더', (
            '대부분 비워 두면 됩니다. (비우면 실행 파일이 있는 폴더)\n\n'
            '이럴 때 쓰세요:\n'
            '  · 직접 더블클릭하면 잘 되는데, 자동 실행으로 켜면\n'
            '    설정이 초기화된 것처럼 나오거나 "파일을 찾을 수 없음" 오류가 날 때\n'
            '    → 그 프로그램의 파일들이 들어 있는 폴더를 적으세요.\n\n'
            '폴더 하나를 적는 칸입니다. 바로 가기 속성의 "시작 위치"와 같습니다.\n'
            '프로그램은 켜질 때 이 폴더에서 자기 설정 파일 등을 찾습니다.\n'
            '  예) 실행 파일 pythonw.exe, 인수 D:\\Tools\\bot\\main.py  →  작업 폴더 D:\\Tools\\bot\n'
            '바로 가기에서 옮겨 온 항목은 바로 가기의 "시작 위치"가 이미 들어 있습니다.')))
        adv.addRow('작업 폴더', wd_row)

        hdr_check = section('켜져 있는지 확인하는 방법')
        adv.addRow(hdr_check)
        proc_row = QHBoxLayout()
        proc_row.addWidget(self.process_edit, 1)
        proc_row.addWidget(self._help_btn('확인할 프로그램', (
            '대부분 비워 두면 됩니다. (비우면 실행 파일 이름으로, Steam 게임은 게임 폴더에서 자동으로 확인)\n\n'
            '이럴 때 쓰세요:\n'
            '  · 실행 파일이 다른 프로그램을 띄우고 바로 끝날 때\n'
            '      Update.exe 로 켜면  →  Discord.exe\n'
            '  · 스크립트를 powershell.exe·pythonw.exe 로 띄울 때\n'
            '      → 여기에 powershell.exe, 구분 키워드에 스크립트 이름(예: sync_job.ps1)\n'
            '  · 여러 개 켜져도 되는 프로그램  →  - (확인하지 않고 늘 켬)\n\n'
            '켜진 뒤 실제로 돌고 있는 프로그램 이름입니다(작업 관리자 "세부 정보" 탭에 보이는 이름).\n'
            '시작 관리자는 이 이름으로 이미 켜져 있는지 확인하고, 꺼졌는지 감시하고, 최소화할 창을 찾습니다.\n\n'
            '모르겠으면 위의 [실행 중인 프로그램에서 고르기…] → [실행 파일 실행해보기]로 고르세요.\n'
            '이 칸과 구분 키워드가 자동으로 채워집니다.')))
        adv.addRow('확인할 프로그램', proc_row)
        cmd_row = QHBoxLayout()
        cmd_row.addWidget(self.cmd_edit, 1)
        cmd_row.addWidget(self._help_btn('구분 키워드', self.cmd_help))
        adv.addRow('구분 키워드', cmd_row)
        self.cmd_all_check = QCheckBox('여러 개를 적었으면 모두 들어 있어야 같은 프로그램으로 봄')
        self.cmd_all_check.setToolTip('끄면, 적은 글자 중 하나라도 든 것을 같은 프로그램으로 봅니다')
        self.cmd_all_check.setChecked(True)
        adv.addRow('', self.cmd_all_check)
        adv.addRow(self.title_check, title_row)
        self._adv_form = adv

        cp_row = QHBoxLayout()
        cp_row.addWidget(self.check_path_edit, 1)
        cp_row.addWidget(self._help_btn('확인할 경로', (
            '대부분 비워 두면 됩니다.\n\n'
            '이럴 때 쓰세요:\n'
            '  · 드라이브를 만들어 주는 프로그램일 때 (예: 클라우드 드라이브, 네트워크 드라이브 연결 프로그램)\n\n'
            '이런 프로그램은 켜져 있는데도 연결이 끊겨 드라이브(예: Z:\\)만 사라지는 일이 있습니다.\n'
            '이때는 프로그램을 껐다 켜야 드라이브가 다시 생깁니다.\n'
            '여기에 Z:\\ 를 적어 두면, 프로그램이 켜져 있어도 Z:\\ 가 안 보일 때\n'
            '시작 관리자가 그 프로그램을 껐다가 다시 켜서 드라이브를 되살립니다.\n'
            '  · 잠깐 끊긴 걸로 오해하지 않게, 확인 주기마다 두 번 연속 안 보일 때만 다시 켭니다.\n'
            '  · "꺼지면 다시 켜기"를 켰을 때만 동작합니다.')))
        self._adv_rows = {'hdr_run': hdr_run, 'args': args_row, 'workdir': wd_row, 'hdr_check': hdr_check,
                          'proc': proc_row, 'cmd': cmd_row, 'all': self.cmd_all_check, 'title': title_row}
        self._cp_row = cp_row
        self._adv_open = False
        form2.addRow('확인 주기', every_row)
        form2.addRow('', every_hint)
        form2.addRow('확인할 경로', cp_row)  # 고급 설정을 펼쳤을 때만 보임
        other_sep = QFrame()
        other_sep.setFrameShape(QFrame.Shape.HLine)
        other_sep.setStyleSheet('color:#d3d7de;')
        form2.addRow(other_sep)
        form2.addRow('켜는 요일', days_row)
        form2.addRow('', self._day_picker)
        form2.setRowVisible(self._day_picker, False)
        form2.addRow('', self.wake_check)
        form2.addRow('대기 시간', delay_row)
        form2.addRow('', self.net_check)
        form2.addRow('창 상태', window_row)

        # 내용은 스크롤 영역 안에: 낮은 화면(예: 1920x1080 150% → 1280x672)에서도 확인 버튼이 화면 밖으로 안 나감
        # 고급 설정은 오른쪽에 옆으로 펼친다(아래로 늘리면 창이 너무 길어짐)
        body = QWidget()
        hl = QHBoxLayout(body)
        hl.setContentsMargins(0, 0, 0, 0)
        set_gap(hl, spacing=16)
        left = QWidget()
        bl = QVBoxLayout(left)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.enabled_bar)
        bl.addLayout(form)
        bl.addWidget(self.stack)
        bl.addWidget(self.adv_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        bl.addLayout(form2)
        bl.addWidget(note)
        bl.addStretch(1)
        hl.addWidget(left, 1, Qt.AlignmentFlag.AlignTop)  # 위로 붙인다(오른쪽이 길어도 왼쪽 줄 간격이 벌어지지 않게)
        self._adv_vline = QFrame()
        self._adv_vline.setFrameShape(QFrame.Shape.VLine)
        self._adv_vline.setStyleSheet('color:#d3d7de;')
        hl.addWidget(self._adv_vline)
        self._adv_panel = QWidget()
        al = QVBoxLayout(self._adv_panel)
        al.setContentsMargins(0, 0, 0, 0)
        al.addLayout(adv)
        al.addStretch(1)
        hl.addWidget(self._adv_panel, 1, Qt.AlignmentFlag.AlignTop)
        self._size_before_adv = None
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # 배율을 크게 하고 고급 설정까지 펼치면 넘칠 수 있다
        self._body = body
        lay = QVBoxLayout(self)
        lay.addWidget(scroll, 1)
        lay.addWidget(buttons)

        for e in (self.cmd_edit, self.args_edit, self.workdir_edit, self.process_edit, self.check_path_edit):
            e.textChanged.connect(lambda *_: self._set_adv_label())
        self.cmd_edit.textChanged.connect(lambda *_: self._update_all_row())
        # 긴 경로는 끝(파일 이름)이 보이게 두고, 전체는 마우스를 올리면 보이게
        for e in (self.path_edit, self.args_edit, self.workdir_edit):
            e.textChanged.connect(lambda t, e=e: e.setToolTip(t))
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.path_edit.textChanged.connect(lambda *_: self._update_proc_hint())
        if item:
            self._load(item)
        self._type_changed()
        self._set_adv_open(False)  # 고급 설정은 처음엔 접혀 있다
        scale_tree(self)
        self._align_labels((form, adv, form2, ef, sf, tf))
        # 너비는 화면 너비의 40% 정도(최소 560), 높이는 내용만큼 — 둘 다 화면 작업 영역의 95% 를 넘지 않게
        geo = current_screen_geometry()
        w = min(max(px(560), int(geo.width() * 0.40)), int(geo.width() * 0.95))
        body_h = body.heightForWidth(w - 40) if body.hasHeightForWidth() else body.sizeHint().height()
        h = max(body_h, body.sizeHint().height()) + buttons.sizeHint().height() + px(40)
        self.setMinimumWidth(min(px(560), int(geo.width() * 0.95)))
        fit_to_screen(self, 0, 0, 0, 0, want_w=w, want_h=h)

    def _temp_item(self, need_launch: bool = True) -> core.Item | None:
        """저장 전 지금 적힌 값으로 만든 항목(찾기용). need_launch=False 면 빈 칸이어도 된다(창에서 고르기)."""
        typ = self.type_combo.currentData()
        it = core.Item(name=self.name_edit.text().strip() or '이 항목', type=typ,
                       path=self.path_edit.text().strip().strip('"'), args=self.args_edit.text().strip(),
                       workdir=self.workdir_edit.text().strip(), appid=self.appid_spin.value(),
                       task=self.task_edit.text().strip(), process=self.process_edit.text().strip(),
                       match=self.cmd_edit.text().strip(), title=self._title_value(),
                       match_any=not self.cmd_all_check.isChecked())
        if not need_launch:
            return it
        if typ == 'exe' and not it.path:
            show_warning(self, '먼저 실행 파일을 정해 주세요.')
            return None
        if typ == 'steam' and it.appid <= 0:
            show_warning(self, '먼저 Steam AppId 를 적어 주세요.')
            return None
        if typ == 'task' and not it.task:
            show_warning(self, '먼저 작업 이름을 적어 주세요.')
            return None
        return it

    def _find(self):
        it = self._temp_item(need_launch=False)
        can_launch = bool((it.type == 'exe' and it.path) or (it.type == 'steam' and it.appid > 0)
                          or (it.type == 'task' and it.task))
        dlg = FindProcessDialog(self, it, can_launch)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_pair:
            return
        name, match = dlg.result_pair
        r = dlg.picked or {}
        # 창 제목을 물을지: 실행 파일이 이미 정해진 exe·작업 항목만. Steam 게임은 AppId 로 게임 폴더를 찾아 확인하므로 묻지 않는다
        typ = self.type_combo.currentData()
        had_exe = (typ == 'exe' and bool(self.path_edit.text().strip())) or typ == 'task'
        self.process_edit.setText(name)
        if dlg.result_cmd:
            self.cmd_edit.setText(dlg.result_cmd)
        win_title = r.get('title', '')
        if had_exe and win_title:
            # 실행 파일이 이미 있으면, 고른 창의 제목을 창 제목으로 쓸지 묻는다
            if self._confirm_title(win_title):
                self.match_edit.setText(win_title)
                self.title_check.setChecked(True)
        # Steam 게임이면 고른 게임의 실행 파일 위치로 AppId 를 찾아 넣는다(일반 사용자는 AppId 를 모름)
        if self.type_combo.currentData() == 'steam' and r.get('path'):
            appid, gname = core.steam_game_from_path(r['path'])
            if appid:
                cur = self.appid_spin.value()
                if cur <= 0 or cur == appid or self._confirm_appid(cur, appid, gname):
                    self.appid_spin.setValue(appid)
                if not self.name_edit.text().strip() and gname:
                    self.name_edit.setText(gname)
            else:
                show_warning(self, '고른 프로그램이 Steam 으로 설치한 게임이 아닌 것 같습니다.\n'
                                   'Steam 게임을 켜 둔 상태에서 그 게임 창을 골라 주세요.')
        # 비어 있는 칸은 고른 프로그램으로 채운다(새 항목을 고르기만으로 만들 수 있게). 이때 창 제목은 정하지 않는다
        if self.type_combo.currentData() == 'exe' and not self.path_edit.text().strip() and r.get('path'):
            self.path_edit.setText(r['path'])
            cmd = core.process_cmdline(r['pid']) or ''
            if cmd and not self.args_edit.text().strip():
                self.args_edit.setText(core.split_command(cmd)[1])
            if r.get('path') and Path(r['path']).name.lower() == name.lower() and not match:
                self.process_edit.clear()  # 켜는 파일과 같으면 비워 둬도 된다
        if not self.name_edit.text().strip():
            self.name_edit.setText(core.program_title(r.get('path', '')) or Path(name).stem)
        it = self._temp_item(need_launch=False)
        it.process = name
        n = len(core.find_pids(it))
        if n:
            self.find_status.setText(f'✓ 지금 실행 중 ({n}개)')
            self.find_status.setStyleSheet('color:#1a8a3a;')
        else:
            self.find_status.setText('⚠ 지금은 찾아지지 않음')
            self.find_status.setStyleSheet('color:#c62828;')
        self._form1.setRowVisible(self.find_status, True)
        # 고르기로 고급 칸(확인할 프로그램·구분 글자 등)이 채워졌으면 펼쳐서 보여 준다
        if self._adv_count() and not self._adv_open:
            self._set_adv_open(True)
        QTimer.singleShot(0, lambda: self._grow_to_fit(remember=False))  # 결과 줄만큼 창이 짧아 스크롤이 생기지 않게

    def _confirm_appid(self, cur: int, new: int, name: str) -> bool:
        box = make_box(self, QMessageBox.Icon.Question,
                       f'Steam AppId 를 바꿀까요?\n\n지금: {cur}\n고른 게임: {new}' + (f' ({name})' if name else ''),
                       yes_no=True)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _title_value(self) -> str:
        """체크를 켰을 때만 창 제목을 쓴다(꺼 두면 적어 둔 글은 저장하지 않음)."""
        return self.match_edit.text().strip() if self.title_check.isChecked() else ''

    def _confirm_title(self, title: str) -> bool:
        box = make_box(self, QMessageBox.Icon.Question,
                       f'창 제목을 이걸로 정할까요?\n\n"{title}"\n\n'
                       '이 글자가 든 창이 떠 있으면 켜져 있는 것으로 봅니다.', yes_no=True)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _set_adv_open(self, open_: bool):
        self._adv_open = open_
        is_exe = self.type_combo.currentData() == 'exe'
        f = self._adv_form
        r = self._adv_rows
        for k in ('hdr_run', 'args', 'workdir'):  # 인수·작업 폴더는 실행 파일 종류에만 있다
            f.setRowVisible(r[k], open_ and is_exe)
        for k in ('hdr_check', 'proc', 'cmd', 'title'):
            f.setRowVisible(r[k], open_)
        self._update_all_row()
        self._form2.setRowVisible(self._cp_row, open_)
        self._set_adv_label()
        if not hasattr(self, '_adv_panel'):
            return
        self._adv_panel.setVisible(open_)
        self._adv_vline.setVisible(open_)
        if open_ and self.isVisible():
            QTimer.singleShot(0, self._widen_for_adv)
        elif not open_ and self._size_before_adv is not None:
            s, self._size_before_adv = self._size_before_adv, None
            QTimer.singleShot(0, lambda: self.resize(s))  # 펼치기 전 크기로

    def _widen_for_adv(self):
        """고급 설정을 오른쪽에 펼친 만큼 창을 옆으로 늘린다. 화면을 넘으면 왼쪽으로 옮기고, 그래도 모자라면 화면 폭까지만."""
        geo = current_screen_geometry()
        if self._size_before_adv is None:
            self._size_before_adv = self.size()
        base = self._size_before_adv
        panel_w = max(self._adv_panel.sizeHint().width(), int(base.width() * 0.9))
        w = min(base.width() + panel_w + 16, int(geo.width() * 0.95))
        self.resize(w, self.height())
        self._grow_to_fit(remember=False)  # 오른쪽이 더 길면 그만큼만 세로로
        fr = self.frameGeometry()
        x = min(fr.x(), geo.right() - fr.width())
        self.move(max(geo.left(), x), fr.y())

    @staticmethod
    def _align_labels(forms):
        """여러 QFormLayout 의 이름 칸 폭을 가장 긴 것에 맞춘다."""
        labels = []
        for f in forms:
            for r in range(f.rowCount()):
                it = f.itemAt(r, QFormLayout.ItemRole.LabelRole)
                if it and it.widget():
                    labels.append(it.widget())
        if not labels:
            return
        w = max(l.sizeHint().width() for l in labels)
        for l in labels:
            l.setMinimumWidth(w)

    def _update_all_row(self):
        """'모두 들어 있어야' 체크는 구분 글자를 쉼표로 여러 개 적었을 때만 보인다."""
        if hasattr(self, '_adv_form'):
            self._adv_form.setRowVisible(self.cmd_all_check, self._adv_open and ',' in self.cmd_edit.text())

    def _set_adv_label(self):
        if not hasattr(self, 'adv_toggle'):
            return
        n = self._adv_count()
        what = '인수, 구분 키워드 등' if self.type_combo.currentData() == 'exe' else '확인할 프로그램, 구분 키워드 등'  # Steam·작업엔 인수가 없다
        self.adv_toggle.setText(('▾ ' if self._adv_open else '▸ ') + f'고급 설정 ({what})'
                                + (f' — {n}개 사용 중' if n and not self._adv_open else ''))

    def _adv_count(self) -> int:
        is_exe = self.type_combo.currentData() == 'exe'
        es = ((self.args_edit, self.workdir_edit) if is_exe else ()) + (self.process_edit, self.cmd_edit, self.check_path_edit)
        return sum(1 for e in es if e.text().strip()) + (1 if self.title_check.isChecked() else 0)

    def _help_btn(self, title: str, text: str) -> QPushButton:
        """칸 옆 작은 ? 버튼. 누르면 설명 창."""
        b = QPushButton('?')
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(f'{title} 설명 보기')
        side = max(20, self.fontMetrics().height() + 4)
        b.setFixedSize(side, side)
        b.setProperty('sm_noscale', True)  # 글꼴 높이로 이미 배율이 반영됨
        b.setStyleSheet(f'QPushButton {{ color:#6b7280; border:1px solid #c5cad3; border-radius:{side // 2}px;'
                        ' padding:0; background:#f5f6f8; font-weight:600; }'
                        'QPushButton:hover { color:#2f6fd6; border-color:#2f6fd6; }')
        b.clicked.connect(lambda: make_box(self, QMessageBox.Icon.Information, f'[{title}]\n\n{text}').exec())
        return b

    def _grow_to_fit(self, remember: bool = True):
        geo = current_screen_geometry()
        body = self._body
        need = (body.heightForWidth(self.width() - 60) if body.hasHeightForWidth() else body.sizeHint().height()) + px(90)
        h = min(max(self.height(), need), int(geo.height() * 0.95))
        if h > self.height():
            if remember and not getattr(self, '_h_before_adv', None):
                self._h_before_adv = self.height()
            self.resize(self.width(), h)

    def _update_proc_hint(self):
        typ = self.type_combo.currentData()
        if typ == 'exe':
            exe = Path(self.path_edit.text().strip().strip('"')).name
            self.process_edit.setPlaceholderText(f'비우면 실행 파일과 같음 ({exe})' if exe else '비우면 실행 파일과 같음')
        elif typ == 'steam':
            self.process_edit.setPlaceholderText('비우면 게임 폴더에서 도는 프로그램으로 확인 (자동)')
        else:
            self.process_edit.setPlaceholderText('작업이 켜는 프로그램 이름 (예: MyTool.exe)')

    def _every_sec(self) -> int:
        return self.every_spin.value() * self._every_shown

    def _set_every(self, sec: int, unit: int | None = None):
        """확인 주기를 보여 준다. unit 을 안 주면 나누어떨어질 때 분, 아니면 초. 분으로 바꾸면 가까운 분으로 맞춘다."""
        unit = unit or (60 if sec % 60 == 0 else 1)
        self._every_shown = unit
        self.every_spin.setRange(60 // unit, 3600 // unit)
        self.every_spin.setSingleStep(1 if unit == 60 else 60)
        self.every_spin.setValue(int(sec / unit + 0.5))
        self.every_unit.blockSignals(True)
        self.every_unit.setCurrentIndex(self.every_unit.findData(unit))
        self.every_unit.blockSignals(False)

    def _paint_enabled(self, on: bool):
        self.enabled_hint.setText('아래에서 정한 대로 켭니다' if on else '꺼짐 — 설정만 남겨 둡니다')
        bg, line, fg = ('#e8f5ec', '#b7dfc3', '#1a7a37') if on else ('#fff4e0', '#f0cf94', '#8a5200')
        style = (f'#enabledBar {{ background:{bg}; border:1px solid {line}; border-radius:6px; }}'
                 f'#enabledBar QCheckBox {{ font-weight:600; }} #enabledBar QLabel {{ color:{fg}; }}')
        self.enabled_bar.setStyleSheet(style)

    def _days_changed(self, *_):
        custom = self.days_combo.currentData() is None
        if custom and not any(b.isChecked() for b in self._day_boxes):
            for b in self._day_boxes:  # 매일에서 시작해 빼게 한다
                b.setChecked(True)
        self._form2.setRowVisible(self._day_picker, custom)
        if custom and self.isVisible():
            QTimer.singleShot(0, lambda: self._grow_to_fit(remember=False))

    def _days_value(self) -> list[int]:
        """고른 요일. 매일이면 빈 목록(직접 고르기에서 일곱 개를 다 골라도)."""
        days = self.days_combo.currentData()
        if days is None:
            days = [i for i, b in enumerate(self._day_boxes) if b.isChecked()]
        return [] if len(days) == 7 else list(days)

    def _load_days(self, days):
        d = tuple(sorted(set(days or ())))
        for i, b in enumerate(self._day_boxes):
            b.setChecked(i in d)
        idx = next((i for i in range(self.days_combo.count()) if self.days_combo.itemData(i) is not None
                    and tuple(self.days_combo.itemData(i)) == d), self.days_combo.count() - 1)
        self.days_combo.setCurrentIndex(idx)

    def _type_changed(self):
        self._update_proc_hint()
        if hasattr(self, '_adv_form'):
            self._set_adv_open(self._adv_open)
        idx = {'exe': 0, 'steam': 1, 'task': 2}.get(self.type_combo.currentData(), 0)  # 칸 묶음은 종류 이름으로 고른다
        self.stack.setCurrentIndex(idx)
        # 고른 종류의 칸 높이만 차지하게 (Steam·작업은 칸이 하나라 빈자리가 생기지 않게)
        for i in range(self.stack.count()):
            pol = QSizePolicy.Policy.Preferred if i == idx else QSizePolicy.Policy.Ignored
            self.stack.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, pol)
        self.stack.adjustSize()

    def _load(self, it: core.Item):
        self.name_edit.setText(it.name)
        idx = self.type_combo.findData(it.type)
        self.type_combo.setCurrentIndex(max(0, idx))
        self.path_edit.setText(it.path)
        self.args_edit.setText(it.args)
        self.name_edit.setCursorPosition(0)
        self.workdir_edit.setText(it.workdir)
        for e in (self.path_edit, self.args_edit, self.workdir_edit):
            e.end(False)  # 긴 경로는 끝(파일 이름·폴더 이름)이 보이게
        self.appid_spin.setValue(int(it.appid or 0))
        self.task_edit.setText(it.task)
        self.process_edit.setText(it.process)
        self.delay_spin.setValue(int(it.delay or 0))
        self._load_days(it.days)
        h = core.parse_hours(it.hours)
        self.hours_check.setChecked(bool(h))
        if h:
            self.from_edit.setTime(QTime(h[0].hour, h[0].minute))
            self.to_edit.setTime(QTime(h[1].hour, h[1].minute))
        self.wake_check.setChecked(bool(it.wake))
        self.net_check.setChecked(bool(it.wait_net))
        self.window_combo.setCurrentIndex(max(0, self.window_combo.findData(it.window)))
        self.enabled_check.setChecked(bool(it.enabled))
        self.match_edit.setText(it.title)
        self.title_check.setChecked(bool((it.title or '').strip()))
        self.cmd_edit.setText(it.match)
        self.cmd_all_check.setChecked(not it.match_any)
        self.restart_check.setChecked(bool(it.restart))
        self._set_every(it.watch_interval())
        self.check_path_edit.setText(it.check_path)

    def _browse_path(self):
        f, _ = QFileDialog.getOpenFileName(self, '실행 파일 선택', self.path_edit.text(),
                                           '실행 파일 (*.exe *.bat *.cmd *.lnk);;모든 파일 (*.*)')
        if f:
            self.path_edit.setText(str(Path(f)))

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, '작업 폴더 선택', self.workdir_edit.text())
        if d:
            self.workdir_edit.setText(str(Path(d)))

    def _accept(self):
        name = self.name_edit.text().strip()
        typ = self.type_combo.currentData()
        if not name:
            return self._warn('이름을 입력해 주세요.', self.name_edit)
        if typ == 'exe' and not self.path_edit.text().strip():
            return self._warn('실행 파일을 정해 주세요.', self.path_edit)
        if typ == 'steam' and self.appid_spin.value() <= 0:
            return self._warn('Steam AppId 를 입력해 주세요. (1 이상의 숫자)', self.appid_spin)
        if typ == 'task' and not self.task_edit.text().strip():
            return self._warn('작업 스케줄러 작업 이름을 입력해 주세요.', self.task_edit)
        if self.days_combo.currentData() is None and not any(b.isChecked() for b in self._day_boxes):
            return self._warn('켜는 요일을 하나 이상 골라 주세요.\n아예 켜지 않으려면 맨 위 "로그인할 때 자동 실행"을 끄면 됩니다.',
                              self._day_boxes[0])
        hours = ''
        if self.hours_check.isChecked():
            if self.from_edit.time() == self.to_edit.time():
                return self._warn('켜는 시간의 시작과 끝을 다르게 적어 주세요.\n언제나 켜려면 "이 시간에만"을 끄면 됩니다.', self.from_edit)
            hours = f'{self.from_edit.time().toString("HH:mm")}-{self.to_edit.time().toString("HH:mm")}'
        it = self._src or core.Item(name=name)
        it.hours = hours
        it.name = name
        it.type = typ
        it.path = self.path_edit.text().strip().strip('"') if typ == 'exe' else ''
        it.args = self.args_edit.text().strip() if typ == 'exe' else ''
        it.workdir = self.workdir_edit.text().strip() if typ == 'exe' else ''
        it.appid = self.appid_spin.value() if typ == 'steam' else 0
        it.task = self.task_edit.text().strip() if typ == 'task' else ''
        it.process = self.process_edit.text().strip()
        it.delay = self.delay_spin.value()
        it.days = self._days_value()
        it.wake = self.wake_check.isChecked()
        it.wait_net = self.net_check.isChecked()
        it.window = self.window_combo.currentData()
        it.enabled = self.enabled_check.isChecked()
        it.title = self._title_value()
        it.match = self.cmd_edit.text().strip()
        it.match_any = not self.cmd_all_check.isChecked()
        it.restart = self.restart_check.isChecked()
        every = self._every_sec()
        it.check_every = 0 if every == core.WATCH_INTERVAL else every
        it.check_path = self.check_path_edit.text().strip().strip('"')
        if it.restart and not it.can_check():
            if typ == 'steam' and it.appid > 0 and not it.process:
                return self._warn(f'AppId {it.appid} 게임을 이 PC 에서 찾지 못했습니다(설치되어 있지 않거나 AppId 가 틀림).\n'
                                  '게임을 켜 둔 채 [실행 중인 프로그램에서 고르기…]로 그 게임 창을 고르면 AppId 가 자동으로 들어갑니다.',
                                  self.appid_spin)
            return self._warn('꺼지면 다시 켜려면 살아 있는지 확인할 수 있어야 합니다.\n'
                              '"확인할 프로그램"이나 "창 제목"을 적어 주세요.', self.process_edit)
        if it.wake and not it.can_check():
            return self._warn('절전에서 깨어날 때도 켜려면 이미 켜져 있는지 확인할 수 있어야 합니다.\n'
                              '"확인할 프로그램"이나 "창 제목"을 적어 주세요.', self.process_edit)
        if it.hours and not it.can_check():
            return self._warn('"이 시간에만"을 쓰려면 이미 켜져 있는지 확인할 수 있어야 합니다.\n'
                              '"확인할 프로그램"이나 "창 제목"을 적어 주세요.', self.process_edit)
        if it.window == 'closed':
            if it.title:
                return self._warn('"창 닫기"와 "창 제목"은 함께 쓸 수 없습니다.\n'
                                  '창을 닫으면 창 제목으로는 켜져 있는지 알 수 없습니다. 고급 설정의 "창 제목"을 꺼 주세요.',
                                  self.window_combo)
            if not it.can_check():
                return self._warn('창을 닫으려면 어느 프로그램의 창인지 알 수 있어야 합니다.\n'
                                  '"확인할 프로그램"을 적어 주세요.', self.process_edit)
        self._result = it
        self.accept()

    def _warn(self, text, widget):
        show_warning(self, text)
        widget.setFocus()

    def item(self) -> core.Item | None:
        return self._result


# ───────────────────────── 새로 생긴 자동 실행 알림 ─────────────────────────

def can_interrupt() -> bool:
    """지금 알림 창을 띄워도 되는가. 전체 화면 게임·발표 중이거나 화면이 잠겨 있으면 False."""
    import ctypes
    s = ctypes.c_int(5)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(s))
    except Exception:  # noqa: BLE001
        return True
    return s.value not in (1, 2, 3, 4)


class NewAutostartPopup(QDialog):
    """화면 오른쪽 아래에 뜨는 알림: 새로 생긴 자동 실행 항목마다 [끄기]. 닫으면 그대로 두는 것으로 본다."""
    MAX_ROWS = 4

    def __init__(self, win: 'MainWindow', entries: list[core.Entry]):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # 치던 글자를 뺏지 않게
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(APP_TITLE)
        self.win, self.entries = win, entries
        self._left = len(entries)
        lay = QVBoxLayout(self)
        head = QLabel('로그인할 때 켜지는 프로그램이 새로 생겼습니다')
        head.setStyleSheet('font-weight:600;')
        lay.addWidget(head)
        for e in entries[:self.MAX_ROWS]:
            row = QHBoxLayout()
            name = Path(e.name).stem if e.source.startswith('folder') else e.name
            text = QVBoxLayout()
            text.setSpacing(0)
            for t, css in ((name, ''), (e.command, 'color:#777;')):
                lb = ElideLabel()
                lb.setFullText(t)
                lb.setStyleSheet(css)
                text.addWidget(lb)
            row.addLayout(text, 1)
            b = QPushButton('끄기')
            b.setToolTip('로그인할 때 켜지지 않게 합니다. 프로그램은 지워지지 않습니다'
                         + (' (관리자 권한 확인 창이 뜹니다)' if e.needs_admin else ''))
            b.clicked.connect(lambda _=False, e=e, b=b: self._turn_off(e, b))
            row.addWidget(b)
            lay.addLayout(row)
        if len(entries) > self.MAX_ROWS:
            lay.addWidget(QLabel(f'외 {len(entries) - self.MAX_ROWS}개'))
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        b_list = QPushButton('목록에서 보기')
        b_list.clicked.connect(lambda: (self.close(), win.bring_to_front(), win.refresh(keep_key=entries[0].key)))
        b_keep = QPushButton('그대로 두기')
        b_keep.clicked.connect(self.close)
        bottom.addWidget(b_list)
        bottom.addWidget(b_keep)
        lay.addLayout(bottom)
        scale_tree(self)
        geo = current_screen_geometry()
        self.setFixedWidth(min(px(420), int(geo.width() * 0.9)))
        self.adjustSize()

    def showEvent(self, ev):
        super().showEvent(ev)
        geo, fr = current_screen_geometry(), self.frameGeometry()
        self.move(geo.right() - fr.width() - 12, geo.bottom() - fr.height() - 12)

    def _turn_off(self, e: core.Entry, b: QPushButton):
        b.setEnabled(False)

        def work():
            try:
                core.set_enabled(e, False)
                return ''
            except Exception as err:  # noqa: BLE001
                return str(err) or err.__class__.__name__

        def after(err):
            if err:
                show_warning(self.win, f'"{e.name}" 을(를) 끄지 못했습니다.\n\n{err}')
            else:
                core.log(f'{e.name}: 새로 생긴 자동 실행을 끔')
            try:
                b.setEnabled(bool(err))
                b.setText('끄기' if err else '꺼짐')
                if not err:
                    self._left -= 1
                    if self._left <= 0:
                        QTimer.singleShot(1200, self._close_if_alive)
            except RuntimeError:  # 그사이 알림 창을 닫음
                pass

        self.win.run_task(work, after, f'"{e.name}" 끄는 중…', keep_key=e.key)

    def _close_if_alive(self):
        try:
            self.close()
        except RuntimeError:
            pass

    def closeEvent(self, ev):
        self.win.on_news_closed(self.entries)
        super().closeEvent(ev)


# ───────────────────────── 업데이트 창 ─────────────────────────

class UpdateDialog(QDialog):
    """새 판 있음 / 최신판 / 확인 못 함 + 체크 셋 + 받는 동안 진행 막대."""

    def __init__(self, win: 'MainWindow'):
        super().__init__(win)
        self.win = win
        self.setWindowTitle('업데이트')
        self.title = QLabel()
        self.title.setStyleSheet('font-weight:600;')
        self.title.setWordWrap(True)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        s = win._ups
        self.chk_no_popup = QCheckBox('켤 때 업데이트 알림 띄우지 않기')
        self.chk_auto = QCheckBox('자동으로 업데이트하기')
        self.chk_off = QCheckBox('새 버전 확인하지 않기 (인터넷에 접속하지 않음)')
        self.chk_no_popup.setChecked(s['update_no_popup'])
        self.chk_auto.setChecked(s['update_auto'])
        self.chk_off.setChecked(s['update_check_off'])
        hint = QLabel('확인하지 않기를 켜도 [업데이트] 버튼을 누르면 그때 한 번 확인합니다.')
        hint.setWordWrap(True)
        hint.setStyleSheet('color:#777;')
        for c, key in ((self.chk_no_popup, 'update_no_popup'), (self.chk_auto, 'update_auto'),
                       (self.chk_off, 'update_check_off')):
            c.toggled.connect(lambda v, k=key: self._save(k, v))
        self.btn_go = QPushButton('지금 업데이트')
        self.btn_later = QPushButton('다음에')
        self.btn_retry = QPushButton('다시 확인')
        self.btn_cancel = QPushButton('다운로드 취소')
        self.btn_close = QPushButton('닫기')
        self.btn_go.clicked.connect(lambda: self.win.start_update(self))
        self.btn_later.clicked.connect(self.reject)
        self.btn_close.clicked.connect(self.reject)
        self.btn_retry.clicked.connect(lambda: self.win.check_update(manual=True, dialog=self))
        self.btn_cancel.clicked.connect(self.win.cancel_update)
        btns = QWidget()
        bf = FlowLayout(btns, align_right=True)
        bf.addWidgets(self.btn_retry, self.btn_go, self.btn_later, self.btn_cancel, self.btn_close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.detail)
        lay.addWidget(self.bar)
        lay.addSpacing(8)
        for w in (self.chk_no_popup, self.chk_auto, self.chk_off, hint):
            lay.addWidget(w)
        lay.addSpacing(8)
        lay.addWidget(btns)
        self._sync_checks()
        self.set_state(win._upd_kind, win._upd_manifest)
        geo = current_screen_geometry()
        scale_tree(self)
        w = min(max(px(520), int(geo.width() * 0.32)), int(geo.width() * 0.95))
        fit_to_screen(self, 0, 0, 0, 0, want_w=w, want_h=self.layout().totalHeightForWidth(w) + 20)

    def _save(self, key, value):
        self.win._ups[key] = bool(value)
        try:
            updater.save_settings(core.DATA_DIR, self.win._ups)
        except Exception as e:  # noqa: BLE001
            show_warning(self, f'설정을 저장하지 못했습니다.\n\n{e}')
        self._sync_checks()

    def _sync_checks(self):
        # 자동이 켜지면 알림 체크는 흐리게(값은 그대로). 확인 끔이 켜지면 다른 둘도 흐리게.
        off = self.chk_off.isChecked()
        self.chk_auto.setEnabled(not off)
        self.chk_no_popup.setEnabled(not off and not self.chk_auto.isChecked())

    def set_state(self, kind, m, downloading=False):
        if downloading:
            self.title.setText('새 버전을 다운로드하는 중입니다…')
            self.detail.setText('다운로드가 끝나면 프로그램이 잠깐 꺼졌다가 새 버전으로 다시 켜집니다.')
        elif kind == updater.AVAILABLE and m:
            self.title.setText(f'새 버전이 있습니다: {updater.version_text(m.version)}')
            self.detail.setText(f'{m.note}.\n지금 버전: {updater.version_text(self.win._upd.build)}')
        elif kind == updater.NONE:
            self.title.setText('지금이 최신 버전입니다.')
            self.detail.setText(f'버전 {updater.version_text(self.win._upd.build)}')
        elif kind == updater.DISABLED:
            self.title.setText('이 버전은 업데이트를 확인하지 않습니다.')
            self.detail.setText('소스로 실행 중이거나 개발용으로 만든 버전입니다.')
        elif kind is None:
            self.title.setText('새 버전을 확인하는 중입니다…')
            self.detail.setText('')
        else:
            self.title.setText('새 버전을 확인하지 못했습니다.')
            why = self.win._upd.last_error
            self.detail.setText('인터넷 연결을 확인한 뒤 [다시 확인]을 눌러 주세요.'
                                + (f'\n(자세한 원인: {why})' if why else ''))
        self.bar.setVisible(downloading)
        avail = kind == updater.AVAILABLE and not downloading
        self.btn_go.setVisible(avail)
        self.btn_later.setVisible(avail)
        self.btn_retry.setVisible(kind == updater.FAILED and not downloading)
        self.btn_cancel.setVisible(downloading)
        self.btn_close.setVisible(not avail and not downloading)
        for c in (self.chk_no_popup, self.chk_auto, self.chk_off):
            c.setVisible(not downloading)
        if avail:
            self.btn_go.setDefault(True)

    def set_progress(self, got, total):
        self.bar.setValue(int(1000 * got / total) if total else 0)

    def reject(self):
        if self.win._dl is not None:  # 받는 중에 닫으면 받기를 취소
            self.win.cancel_update()
        super().reject()


# ───────────────────────── 메인 창 ─────────────────────────

class MainWindow(QMainWindow):
    refreshed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self._fitted = False     # 처음 보일 때 화면 크기에 맞춘다 (그 뒤엔 사용자가 바꾼 크기 유지)
        self._workers: set[Worker] = set()
        self._busy = 0           # 진행 중인 변경 작업 수
        self._refreshing = False
        self._entries: list[core.Entry] = []
        self._quitting = False
        self._balloon_shown = False
        self._init_update_state()
        self._build_ui()
        self._build_tray()
        self.refresh_launcher_status()
        self.refresh_log()
        self.refresh(initial=True)
        self.timer = QTimer(self)
        self.timer.setInterval(10000)  # 매번 작업 스케줄러·레지스트리·프로세스를 다 읽으므로 너무 잦지 않게
        self.timer.timeout.connect(self._auto_refresh)
        self.timer.start()
        self._start_update_flow()
        self._start_news_watch()

    # ── 트레이 ──
    @staticmethod
    def make_icon() -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor('#2f6fd6'))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(4, 4, 56, 56, 14, 14)
        p.setBrush(QColor('#ffffff'))
        p.drawPolygon(*[QPoint(x, y) for x, y in ((24, 17), (24, 47), (48, 32))])
        p.end()
        return QIcon(pm)

    def _build_tray(self):
        self.setWindowIcon(self.make_icon())
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.make_icon(), self)
        self.tray.setToolTip(APP_TITLE)
        menu = QMenu(self)
        a_open = menu.addAction('열기')
        a_open.triggered.connect(self.bring_to_front)
        a_ref = menu.addAction('새로 고침')
        a_ref.triggered.connect(self.on_refresh_clicked)
        if self._upd.enabled:
            a_upd = menu.addAction('업데이트 확인')
            a_upd.triggered.connect(lambda: (self.bring_to_front(), self.on_update_button()))
        menu.addSeparator()
        a_quit = menu.addAction('종료')
        a_quit.triggered.connect(self.quit_app)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.bring_to_front()

    def quit_app(self):
        self._quitting = True
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def showEvent(self, ev):
        # 처음 띄울 때, 또는 모니터 구성이 바뀌어 창이 화면 밖에 있을 때 해상도에 맞춰 다시 잡는다.
        if not self._fitted or not on_some_screen(self):
            self.fit_window()
        super().showEvent(ev)
        # 트레이 상태에서 미뤄 둔 업데이트 알림·팝업은 창을 처음 열 때 보인다
        if self._pending_msg:
            msg, self._pending_msg = self._pending_msg, None
            QTimer.singleShot(200, lambda: self.statusBar().showMessage(msg, 20000))
        if self._pending_popup:
            self._pending_popup = False
            QTimer.singleShot(400, self.show_update_dialog)

    # ── 업데이트 ──
    def _init_update_state(self):
        self._upd = updater.Updater()
        self._ups = updater.load_settings(core.DATA_DIR)
        self._upd_kind = None if self._upd.enabled else updater.DISABLED
        self._upd_manifest = None
        self._upd_checking = False
        self._dl: DownloadWorker | None = None
        self._dlg: UpdateDialog | None = None
        self._pending_msg = None
        self._pending_popup = False
        self._auto_wait = 0
        note = 'updated' if '--updated' in sys.argv else 'failed' if '--update-failed' in sys.argv else None
        trying = int(self._ups.get('update_trying') or 0)
        if trying and self._upd.enabled:
            if self._upd.build < trying and note != 'failed':
                note = 'failed'   # 설치를 시작했는데 판이 안 바뀜 → 실패로 보고 자동으로 다시 하지 않는다
            self._ups['update_trying'] = 0
            try:
                updater.save_settings(core.DATA_DIR, self._ups)
            except Exception:  # noqa: BLE001
                pass
        self._launch_note = note

    def _build_version_widgets(self):
        self.ver_label = QLabel(f'버전 {updater.version_text(self._upd.build)}')
        self.btn_update = QPushButton('업데이트')
        self.btn_update.clicked.connect(self.on_update_button)
        self.btn_update.setVisible(self._upd.enabled)
        self.statusBar().addPermanentWidget(self.ver_label)
        self.statusBar().addPermanentWidget(self.btn_update)
        self._paint_update_button()

    def _paint_update_button(self):
        if not hasattr(self, 'btn_update'):
            return
        if self._upd_kind == updater.AVAILABLE:
            self.btn_update.setStyleSheet('QPushButton { background:#ffd54a; border:1px solid #d9a800; font-weight:600; }')
            m = self._upd_manifest
            self.btn_update.setToolTip(f'새 버전이 있습니다 ({updater.version_text(m.version)})' if m else '새 버전이 있습니다')
        else:
            self.btn_update.setStyleSheet('')
            self.btn_update.setToolTip('눌러서 새 버전을 확인합니다')

    def _status(self, msg: str):
        """창이 보이면 상태 줄에, 트레이 상태면 창을 열 때 보이게 미룬다."""
        if self.isVisible():
            self.statusBar().showMessage(msg, 20000)
        else:
            self._pending_msg = msg

    def _start_update_flow(self):
        if self._launch_note == 'updated':
            msg = f'새 버전으로 업데이트했습니다. ({updater.version_text(self._upd.build)})'
            core.log(msg)
            self._status(msg)
        elif self._launch_note == 'failed':
            msg = '업데이트하지 못했습니다. 이전 버전으로 켰습니다. 다음에 켤 때 다시 확인합니다.'
            core.log(msg)
            self._status(msg)
        if not self._upd.enabled or self._ups['update_check_off']:
            return
        QTimer.singleShot(4000, lambda: self.check_update(startup_try=0))

    def check_update(self, manual: bool = False, dialog: 'UpdateDialog | None' = None, startup_try: int | None = None):
        """뒤에서 새 판을 확인한다. 켤 때(startup_try)는 실패하면 1분·5분 뒤 다시(로그온 직후 인터넷 대비)."""
        if self._upd_checking:
            return
        self._upd_checking = True
        if dialog is not None:
            dialog.set_state(None, None)
        w = Worker(self._upd.check, self)
        self._workers.add(w)

        def done(result, err):
            self._workers.discard(w)
            w.deleteLater()
            self._upd_checking = False
            kind, m = result if result else (updater.FAILED, None)
            # 다시 확인하다 인터넷이 끊겼다고 이미 찾은 새 판을 잊지 않는다
            if not (kind == updater.FAILED and self._upd_kind == updater.AVAILABLE):
                self._upd_kind = kind
            if m is not None:
                self._upd_manifest = m
            if kind == updater.AVAILABLE:
                self._upd.note(f'새 버전 있음: {m.version} (지금 {self._upd.build})')
            self._paint_update_button()
            if dialog is not None:
                dialog.set_state(self._upd_kind, self._upd_manifest)
                return
            if manual:
                self.show_update_dialog()
                return
            if startup_try is not None:
                if kind == updater.FAILED and startup_try < 2:
                    QTimer.singleShot((60_000, 300_000)[startup_try], lambda: self.check_update(startup_try=startup_try + 1))
                    return
                self._on_startup_result()

        w.finished_with.connect(done)
        w.start()

    def _on_startup_result(self):
        if self._upd_kind != updater.AVAILABLE:
            return
        auto = self._ups['update_auto'] and self._launch_note != 'failed'
        if auto:
            self._try_auto_install()
        elif not self._ups['update_no_popup']:
            if self.isVisible():
                self.show_update_dialog()
            else:
                self._pending_popup = True

    def _try_auto_install(self):
        """자동 업데이트. 로그온 실행이 끝나지 않았거나 창에서 작업 중이면 30초마다 다시 보고(최대 20분), 넘으면 버튼만."""
        if self._busy or core.logon_launching() or self._dl is not None or QApplication.activeModalWidget():
            self._auto_wait += 1
            if self._auto_wait <= 40:
                QTimer.singleShot(30_000, self._try_auto_install)
            return
        core.log(f'새 버전으로 업데이트합니다 ({updater.version_text(self._upd_manifest.version)})')
        if self.isVisible():
            self.show_update_dialog()
            self._notify('새 버전으로 업데이트합니다', 2000)
            QTimer.singleShot(2000, lambda: self.start_update(self._dlg))
        else:
            self.start_update(None)

    def on_update_button(self):
        # 회색이어도 눌린다: 그 자리에서 다시 확인한 뒤 팝업(바로 설치하지 않음). 확인 끔이어도 이때는 확인한다.
        if not self._upd.enabled:
            return
        self.check_update(manual=True)

    def show_update_dialog(self):
        if self._dlg is not None and self._dlg.isVisible():
            self._dlg.raise_()
            self._dlg.activateWindow()
            return
        self._dlg = UpdateDialog(self)
        self._dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._dlg.destroyed.connect(lambda *_: setattr(self, '_dlg', None))
        self._dlg.show()

    def start_update(self, dialog: 'UpdateDialog | None'):
        m = self._upd_manifest
        if m is None or self._upd_kind != updater.AVAILABLE or self._dl is not None:
            return
        reason = ''
        if self._busy:
            reason = '하던 작업이 끝난 뒤에 업데이트할 수 있습니다.'
        elif core.logon_launching():
            reason = '로그인할 때 프로그램을 켜는 중입니다. 다 켠 뒤에 업데이트할 수 있습니다.'
        if reason:
            if dialog is not None:
                show_warning(dialog, reason)
            else:
                core.log('업데이트 미룸: ' + reason)
            return
        self._dl = DownloadWorker(self._upd, m, self)
        if dialog is not None:
            dialog.set_state(self._upd_kind, m, downloading=True)
            self._dl.progress.connect(dialog.set_progress)
        self._dl.done.connect(lambda f, err: self._update_downloaded(f, err, dialog))
        self._upd.note(f'다운로드 시작: {m.version}')
        self._dl.start()

    def cancel_update(self):
        if self._dl is not None:
            self._dl.cancel = True

    def _update_downloaded(self, f, err, dialog):
        dl, self._dl = self._dl, None
        if dl is not None:
            dl.wait(2000)
            dl.deleteLater()
        alive = dialog is not None and self._dlg is dialog and dialog.isVisible()
        if err:
            if err != 'cancel':
                self._upd.note(f'업데이트 실패: {err}')
                core.log(f'업데이트하지 못했습니다: {err}')
                if alive:
                    show_warning(dialog, f'업데이트하지 못했습니다.\n\n{err}')
            if alive:
                dialog.set_state(self._upd_kind, self._upd_manifest)
            return
        m = self._upd_manifest
        self._ups['update_trying'] = m.version
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001
            pass
        def fail(e):
            self._ups['update_trying'] = 0
            try:
                updater.save_settings(core.DATA_DIR, self._ups)
            except Exception:  # noqa: BLE001
                pass
            self._upd.note(f'도우미를 띄우지 못함: {e}')
            core.log(f'업데이트하지 못했습니다: 설치 도우미가 실행되지 않음 ({e})')
            if alive:
                show_warning(dialog, f'업데이트하지 못했습니다.\n\n설치 도우미가 실행되지 않았습니다. ({e})')
                dialog.set_state(self._upd_kind, m)

        try:
            proc = self._upd.launch_installer(f, tray=not self.isVisible())
        except Exception as e:  # noqa: BLE001
            fail(e)
            return

        def go():
            # 도우미(PowerShell)가 정책 등으로 곧바로 끝났으면 프로그램을 닫지 않는다(닫으면 아무도 다시 안 켬)
            code = proc.poll()
            if code is not None:
                fail(f'종료 코드 {code}')
                return
            self._upd.note(f'설치 도우미 시작, 프로그램을 닫음 ({self._upd.build} → {m.version})')
            core.log(f'업데이트 설치를 시작합니다 ({updater.version_text(self._upd.build)} → {updater.version_text(m.version)}). '
                     '잠시 뒤 다시 켜집니다.')
            self.quit_app()

        QTimer.singleShot(1500, go)

    def fit_window(self):
        # 큰 화면은 72%x78%, 작은 화면(1280x720 상당 등)은 거의 꽉 차게 (목록이 너무 좁아지지 않게)
        geo = current_screen_geometry()
        w = max(int(geo.width() * 0.72), min(1240, int(geo.width() * 0.95)))
        h = max(int(geo.height() * 0.78), min(820, int(geo.height() * 0.95)))
        fit_to_screen(self, 0, 0, 900, 600, want_w=w, want_h=h)
        self._fitted = True
        self.autosize_columns()
        h = max(300, self.height() - 200)
        log_h = min(int(h * 0.26), 220) if h >= 700 else int(h * 0.17)
        saved = self._ups.get('log_height', 0)
        if saved > 0:
            log_h = max(90, min(saved, h - 200))
        self._split.setSizes([h - log_h, log_h])

    def _on_split_moved(self, *_):
        if not hasattr(self, '_split_save_timer'):
            self._split_save_timer = QTimer(self)
            self._split_save_timer.setSingleShot(True)
            self._split_save_timer.timeout.connect(self._save_log_height)
        self._split_save_timer.start(600)

    def _save_log_height(self):
        self._ups['log_height'] = self._split.sizes()[1]
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001
            pass

    def autosize_columns(self):
        """열 폭: 이름은 넉넉하게, 자동 실행·지금·설정·마지막 실행은 내용에 맞게, 명령은 남는 폭 전부.
        사용자가 열 경계를 직접 끌어 바꿨으면 그 뒤로는 건드리지 않는다."""
        if getattr(self, '_user_cols', False):
            return
        hdr = self.tree.header()
        avail = self.tree.viewport().width() if self.isVisible() else self.width() - 80
        avail = max(500, avail - 4)
        pad = 18

        fm = self.tree.fontMetrics()
        rows = [self.tree.topLevelItem(g).child(j) for g in range(self.tree.topLevelItemCount())
                for j in range(self.tree.topLevelItem(g).childCount())]

        def content(i):  # 묶음 머리 줄(한 줄 전체를 씀)은 빼고 실제 항목 글자만 잰다
            return max([fm.horizontalAdvance(r.text(i)) for r in rows] or [0])

        def fit(i, cap):
            w = max(content(i), hdr.sectionSizeHint(i) - pad) + pad
            return min(w, int(avail * cap))

        widths = {1: fit(1, 0.22), 2: fit(2, 0.15), 3: fit(3, 0.30), 4: fit(4, 0.30)}
        name_content = content(0) + self.tree.indentation() + pad + 24
        widths[0] = min(max(name_content, int(avail * 0.18)), int(avail * 0.34))
        if self.tree.isColumnHidden(5):
            # 명령 열을 숨겼으면(쉬운 사용 모드): 자동 실행·지금·마지막 실행은 내용만큼, 남는 폭은 이름과 설정이 나눠 쓴다
            rest = avail - widths[1] - widths[2] - widths[4] - 8
            widths[0] = max(120, int(rest * 0.55))
            widths[3] = max(90, rest - widths[0])
            self._sizing = True
            try:
                for i in range(5):
                    self.tree.setColumnWidth(i, widths[i])
                # 숨긴 명령 열이 '마지막 열'이라 머리글이 마지막 실행 열을 늘이거나 줄여 주지 않는다 →
                # 보이는 폭을 넘으면 설정·이름 열에서 줄이고, 남으면 마지막 실행 열에 더한다(가로 스크롤 막대 방지)
                if self.isVisible():
                    vp = self.tree.viewport().width()
                    diff = self.tree.header().length() - vp
                    for i in (3, 0):
                        if diff <= 0:
                            break
                        cut = min(diff, max(0, self.tree.columnWidth(i) - 90))
                        self.tree.setColumnWidth(i, self.tree.columnWidth(i) - cut)
                        diff -= cut
                    if diff < 0:
                        self.tree.setColumnWidth(4, self.tree.columnWidth(4) - diff)
            finally:
                self._sizing = False
            return
        # 명령 열에 적어도 15% 는 남긴다: 모자라면 설정·마지막 실행부터 줄인다
        over = sum(widths.values()) - int(avail * 0.85)
        for i in (3, 4, 0):
            if over <= 0:
                break
            cut = min(over, max(0, widths[i] - 90))
            widths[i] -= cut
            over -= cut
        self._sizing = True
        try:
            for i, w in widths.items():
                self.tree.setColumnWidth(i, w)
            # 마지막 열(명령)은 남는 폭 그대로 — 넘치면 가로 스크롤 막대가 생기므로 직접 맞춘다
            self.tree.setColumnWidth(5, max(80, avail - sum(widths.values())))
        finally:
            self._sizing = False

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._sync_guide()
        # 창 크기가 바뀌면 열 폭도 다시(내용 기준) — 가로 스크롤 막대가 생기지 않게
        QTimer.singleShot(0, self.autosize_columns)

    def _on_section_resized(self, idx, *_):
        # 보이는 마지막 열(명령, 쉬운 사용 모드면 마지막 실행)은 창 크기에 따라 저절로 늘고 줄므로 사용자 조작으로 보지 않는다
        last = max(i for i in range(self.tree.columnCount()) if not self.tree.isColumnHidden(i))
        if idx >= last:
            return
        if not getattr(self, '_sizing', False) and self.isVisible():
            self._user_cols = True   # 사용자가 직접 바꾼 폭은 유지하고, 다음에 켤 때도 그대로(조금 뒤 한 번에 저장)
            if not hasattr(self, '_col_save_timer'):
                self._col_save_timer = QTimer(self)
                self._col_save_timer.setSingleShot(True)
                self._col_save_timer.timeout.connect(self._save_column_widths)
            self._col_save_timer.start(600)

    def closeEvent(self, ev):
        if self._quitting or self.tray is None:
            ev.accept()
            QApplication.quit()
            return
        ev.ignore()
        self.hide()  # 트레이로 숨김 (알림은 띄우지 않음)

    def _update_tray_tooltip(self):
        if not self.tray:
            return
        managed = [e for e in self._entries if e.source == 'managed']
        tip = f'{APP_TITLE}\n관리 항목 {len(managed)}개'
        try:
            last = core.load_last_run().get('finished') or core.load_last_run().get('started')
        except Exception:  # noqa: BLE001
            last = ''
        if last:
            tip += f' · 마지막 실행 {last}'
        self.tray.setToolTip(tip)

    # ── UI 구성 ──
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        set_gap(root, (14, 12, 14, 8), 10)

        # 상단 바
        top = QHBoxLayout()
        self.launcher_label = QLabel('시작 관리자 자동 실행: 확인 중…')
        self.launcher_label.setWordWrap(True)
        self.launcher_label.setStyleSheet('font-weight:600;')
        self.launcher_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.launcher_label.setMinimumWidth(200)
        top.addWidget(self.launcher_label, 1)
        self.warn_box = QWidget()
        wl = QVBoxLayout(self.warn_box)
        wl.setContentsMargins(0, 0, 0, 0)
        set_gap(wl, spacing=2)
        self.warn_label = QLabel('⚠ 로그인할 때 켜지는 시작 관리자가 지금 이 시작 관리자와 다른 폴더에 있습니다')
        self.warn_label.setWordWrap(True)
        self.warn_label.setStyleSheet('font-weight:600; color:#a04800;')
        self.warn_old = ElideLabel()
        self.warn_new = ElideLabel()
        for x in (self.warn_label, self.warn_old, self.warn_new):
            wl.addWidget(x)
        self.warn_box.hide()
        self.btn_register = QPushButton('로그인할 때 자동 실행 켜기')
        self.btn_register.clicked.connect(self.on_register)
        self.btn_unregister = QPushButton('시작 관리자 사용 중지')
        self.btn_unregister.setToolTip('로그인할 때 시작 관리자가 켜지지 않게 합니다. 옮겨 온 항목을 Windows 에 돌려놓을지 고를 수 있습니다')
        self.btn_unregister.clicked.connect(self.on_unregister)
        self.btn_refresh = QPushButton('새로 고침')
        self.btn_refresh.clicked.connect(self.on_refresh_clicked)
        self.btn_folder = QPushButton('설정 폴더')
        self.btn_folder.setToolTip(f'설정·기록 파일이 있는 폴더 열기\n{core.DATA_DIR}')
        self.btn_folder.clicked.connect(self._open_data_dir)
        # ⋯ 더보기: 드물게 쓰거나 위험한 일(시작 관리자 멈추기 등). 쉬운 사용 모드에선 여기에만 있다
        self.btn_more = QPushButton('⋯ 더보기')
        more = QMenu(self)
        self.act_stop = more.addAction('시작 관리자 사용 중지…')
        self.act_stop.triggered.connect(self.on_unregister)
        more.addAction('설정 폴더 열기').triggered.connect(self._open_data_dir)
        more.addAction('열 너비 초기화').triggered.connect(self.reset_column_widths)
        more.addSeparator()
        more.addAction('설정 내보내기…').triggered.connect(self.on_export)
        more.addAction('설정 가져오기…').triggered.connect(self.on_import)
        more.addSeparator()
        self.act_news = more.addAction('새로 생긴 자동 실행 알리기')
        self.act_news.setToolTip('프로그램을 설치하면서 자동 실행에 추가되면 화면 오른쪽 아래에 알려 줍니다')
        self.act_news.setCheckable(True)
        self.act_news.setChecked(self._ups['notify_new'])
        self.act_news.toggled.connect(self._on_news_toggled)
        more.aboutToShow.connect(lambda: self.act_stop.setEnabled(bool(getattr(self, '_launcher_registered', False))))
        self.btn_more.setMenu(more)
        # 쉬운 사용 모드에서 아직 자동 실행을 안 켰으면: 크게 강조한 안내 + 버튼 (이걸 눌러야 로그인 때 무엇이든 켜짐)
        self.setup_banner = QFrame()
        self.setup_banner.setStyleSheet('QFrame#setup { background:#fff4c2; border:2px solid #e0a800; border-radius:8px; }')
        self.setup_banner.setObjectName('setup')
        sb = QHBoxLayout(self.setup_banner)
        set_gap(sb, (14, 10, 14, 10))
        sb_text = QLabel('⚠ 아직 준비가 끝나지 않았습니다.\n'
                         '오른쪽 버튼을 눌러야 로그인할 때 시작 관리자가 켜지고, 시작 관리자가 켜는 항목들도 켜집니다.')
        sb_text.setWordWrap(True)
        f = sb_text.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        f.setBold(True)
        sb_text.setFont(f)
        self.setup_text = sb_text
        sb_text.setStyleSheet('color:#6b4a00; background:transparent; border:none;')
        self.btn_setup = QPushButton('로그인할 때 자동 실행 켜기')
        bf = self.btn_setup.font()
        bf.setPointSizeF(bf.pointSizeF() * 1.25)
        bf.setBold(True)
        self.btn_setup.setFont(bf)
        self.btn_setup.setStyleSheet('QPushButton { background:#2f6fd6; color:white; border:none; border-radius:6px;'
                                     ' padding:10px 22px; }'
                                     'QPushButton:hover { background:#1f5cc0; }')
        self.btn_setup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_setup.clicked.connect(self.on_register)
        sb.addWidget(sb_text, 1)
        sb.addWidget(self.btn_setup, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setup_banner.hide()
        top_btns = QWidget()
        tf = FlowLayout(top_btns, align_right=True)
        tf.addWidgets(self.btn_register, self.btn_unregister, self.btn_folder, self.btn_refresh, self.btn_more)
        top_btns.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        top.addWidget(top_btns, 0)
        self._top_btns = top_btns
        root.addLayout(top)
        root.addWidget(self.setup_banner)
        root.addWidget(self.warn_box)
        # 쉬운 사용 모드 안내(처음 쓰는 사람용 한 줄 설명)
        self.guide_label = QLabel(EASY_GUIDE)
        self.guide_label.setWordWrap(True)
        self.guide_label.setStyleSheet('QLabel { background:#eef4fd; border:1px solid #cfdcf3; border-radius:6px;'
                                       ' padding:6px 10px; color:#23406b; }')
        root.addWidget(self.guide_label)

        # 트리
        self.tree = EntryTree()
        self.tree.moved.connect(self._on_dragged)
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(['이름', '자동 실행', '지금', '설정', '마지막 실행', '명령'])
        hi = self.tree.headerItem()
        hi.setToolTip(1, '로그인할 때 자동으로 켜는지.\n켜짐 / 꺼짐 / 시작 관리자가 켬(시작 관리자로 옮긴 항목)\n'
                         '작업 스케줄러 항목은 언제 켜지는지(로그인할 때·매일 등)도 함께 보입니다.')
        hi.setToolTip(2, '지금 실행 중인지')
        hi.setToolTip(3, '시작 관리자가 켜는 항목의 설정: 대기 시간·최소화·꺼지면 다시 켜기')
        hi.setToolTip(4, '마지막으로 켠 때와 결과')
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(14)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_context_menu)
        self.tree.itemSelectionChanged.connect(self.update_buttons)
        self.tree.itemDoubleClicked.connect(self.on_double_click)
        self.tree.setExpandsOnDoubleClick(False)  # 묶음 이름 더블클릭은 접기 대신 (시작프로그램 폴더면) 폴더 열기
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._sort_col: int | None = None   # None = 기본 정렬
        self._sort_desc = False
        hdr.setSectionsClickable(True)
        hdr.setSortIndicatorShown(False)
        hdr.setToolTip('머리글을 누르면 정렬: 오름차순 → 내림차순 → 기본(상태 → 실행 중 → 이름)')
        hdr.sectionClicked.connect(self.on_header_clicked)
        hdr.sectionResized.connect(self._on_section_resized)
        self._col_ratios = (0.20, 0.09, 0.08, 0.17, 0.20)  # 마지막 열(명령)은 남는 폭을 채움
        for i, w in enumerate((240, 110, 90, 200, 240, 300)):
            self.tree.setColumnWidth(i, w)

        # 버튼 줄
        bar_w = QWidget()
        bar = FlowLayout(bar_w)
        self.btn_toggle = QPushButton('자동 실행 켜기/끄기')
        self.btn_adopt = QPushButton('시작 관리자가 켜도록 옮기기')
        self.btn_adopt.setToolTip('Windows 자동 실행은 끄고, 대신 시작 관리자가 로그인할 때 켭니다 (순서·대기 시간·최소화·요일 설정 가능)')
        self.btn_settings = QPushButton('설정 바꾸기')
        self.btn_settings.setIcon(gear_icon())
        self.btn_up = QPushButton('위로')
        self.btn_down = QPushButton('아래로')
        self.btn_run = QPushButton('지금 실행')
        self.btn_release = QPushButton('시작 관리자에서 빼기')
        self.btn_release.setToolTip('시작 관리자가 켜는 목록에서 뺍니다. 옮겨 온 항목이면 원래 Windows 자동 실행이 다시 켜집니다')
        self.btn_delete = QPushButton('자동 실행 항목 삭제')
        self.btn_delete.setToolTip('필요 없어진 항목을 아예 지웁니다 (백업을 남기고, 파일은 휴지통으로)')
        self.btn_delete.clicked.connect(self.on_delete)
        self.btn_new = QPushButton('새 관리 항목…')
        self.btn_toggle.clicked.connect(self.on_toggle)
        self.btn_adopt.clicked.connect(self.on_adopt)
        self.btn_settings.clicked.connect(self.on_settings)
        self.btn_up.clicked.connect(lambda: self.on_move(-1))
        self.btn_down.clicked.connect(lambda: self.on_move(1))
        self.btn_run.clicked.connect(self.on_run_now)
        self.btn_release.clicked.connect(self.on_release)
        self.btn_new.clicked.connect(self.on_new)
        self.pick_hint = QLabel('표에서 줄을 하나 누르면, 그 프로그램에 쓸 수 있는 버튼이 여기에 나옵니다.')
        self.pick_hint.setStyleSheet('color:#6b7280;')
        # 위로·아래로: 화살표만, 맨 오른쪽 / 새 관리 항목: 다른 버튼과 구분되게 파란 버튼
        self.btn_up.setText('▲')
        self.btn_up.setToolTip('위로 (먼저 켬) — 끌어다 놓아도 됩니다')
        self.btn_down.setText('▼')
        self.btn_down.setToolTip('아래로 (나중에 켬) — 끌어다 놓아도 됩니다')
        self.btn_new.setText('+ 새 관리 항목…')
        self.btn_new.setToolTip('로그인할 때 켤 프로그램을 새로 추가합니다')
        self.btn_new.setStyleSheet('QPushButton { background:#2f6fd6; color:white; border:1px solid #2a63c0;'
                                   ' border-radius:4px; padding:4px 14px; font-weight:600; }'
                                   'QPushButton:hover { background:#1f5cc0; }'
                                   'QPushButton:disabled { background:#9db8e6; border-color:#9db8e6; }')
        bar.addWidgets(self.pick_hint, self.btn_settings, self.btn_toggle, self.btn_adopt,
                       self.btn_run, self.btn_release, self.btn_delete, self.btn_new, self.btn_up, self.btn_down)

        upper = QWidget()
        ul = QVBoxLayout(upper)
        ul.setContentsMargins(0, 0, 0, 0)
        set_gap(ul, spacing=8)
        ul.addWidget(self.tree, 1)
        ul.addWidget(bar_w)

        # 실행 기록
        self.tabs = QTabWidget()
        log_page = QWidget()
        ll = QVBoxLayout(log_page)
        set_gap(ll, (6, 6, 6, 6))
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        ll.addWidget(self.log_view)
        self.tabs.addTab(log_page, '실행 기록')
        self.log_view.setMinimumHeight(40)
        self.tabs.setMinimumHeight(90)
        self.tree.setMinimumHeight(140)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(upper)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([480, 170])
        # 실행 기록 크기는 경계를 끌어 바꾼다: 잡기 쉽게 두껍게, 올리면 색이 바뀌게. 바꾼 높이는 기억한다
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        split.setStyleSheet('QSplitter::handle:vertical { background:#e5e7eb; border-top:1px solid #d1d5db;'
                            ' border-bottom:1px solid #d1d5db; margin:2px 0; }'
                            'QSplitter::handle:vertical:hover { background:#bcd0f5; border-color:#8fb0ea; }')
        split.handle(1).setToolTip('위아래로 끌면 실행 기록 칸의 크기를 바꿀 수 있습니다')
        split.splitterMoved.connect(self._on_split_moved)
        self._split = split
        root.addWidget(split, 1)

        self.statusBar().showMessage('준비')
        self._build_version_widgets()
        # 맨 아래 줄: 쉬운 사용 모드(처음 받으면 켜짐)
        self._easy = bool(self._ups.get('easy_mode', True))
        self.easy_check = QCheckBox('쉬운 사용 모드')
        self.easy_check.setIcon(easy_icon())
        self.easy_check.setToolTip('켜면: 안내 문구가 보이고, 기록이 쉬운 말로 나오고, 명령 열·실패 코드 같은 기술 정보를 숨깁니다.\n'
                                   '끄면: 모든 정보를 그대로 보여 줍니다.')
        self.easy_check.setChecked(self._easy)
        self.easy_check.toggled.connect(self.set_easy_mode)
        self.statusBar().insertPermanentWidget(0, self.easy_check)
        self.scale_box = ScaleBox(self._ups['ui_scale'])
        self.scale_box.changed.connect(self.set_scale)
        self.statusBar().insertPermanentWidget(0, self.scale_box)
        for keys, fn in ((('Ctrl++', 'Ctrl+='), lambda: self.scale_box.step(1)), (('Ctrl+-',), lambda: self.scale_box.step(-1)),
                         (('Ctrl+0',), lambda: self.scale_box.set(100))):
            for k in keys:
                QShortcut(QKeySequence(k), self, activated=fn)
        self._fit_scale()
        self._apply_easy()
        self.update_buttons()

    # ── 화면 배율 ──
    def _fit_scale(self):
        """글꼴 크기에 맞춰 정하는 것들을 지금 배율로."""
        scale_tree(self)
        self.scale_box.refit()
        self.tree.setIndentation(px(14))
        ih = max(9, int(self.tree.fontMetrics().height() * 0.62))  # 톱니 아이콘: 글자보다 조금 작게
        self.tree.setIconSize(QSize(ih, ih))
        for b in (self.btn_up, self.btn_down):
            b.setFixedWidth(b.sizeHint().height() + px(8))

    def set_scale(self, percent: int):
        old = _scale
        apply_scale(percent)
        ratio = _scale / old
        self._ups['ui_scale'] = percent
        for key in ('col_widths', 'col_widths_easy'):  # 직접 바꾼 열 폭도 같은 비율로
            self._ups[key] = [round(w * ratio) for w in self._ups[key]]
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001 - save_settings 가 기록에 남긴다
            pass
        for w in (self.setup_text, self.btn_setup):  # 글꼴을 따로 정한 것
            f = w.font()
            f.setPointSizeF(f.pointSizeF() * ratio)
            w.setFont(f)
        self._fit_scale()
        self._apply_easy()
        if self._entries:
            e = self.selected_entry()
            self._populate(self._entries, e.key if e else None)
        QTimer.singleShot(0, self.autosize_columns)

    # ── 쉬운 사용 모드 ──
    def set_easy_mode(self, on: bool):
        self._easy = bool(on)
        self._ups['easy_mode'] = self._easy
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001
            pass
        self._apply_easy()
        self.refresh_launcher_status()
        self.refresh_log()
        if self._entries:
            self._populate(self._entries)

    def _sync_guide(self):
        """안내 문구는 쉬운 사용 모드에서, 목록이 들어갈 자리가 남을 때만 보인다(작은 화면에서 배율을 크게 한 경우 숨김)."""
        self.guide_label.setVisible(self._easy and self.height() >= px(420))

    def _apply_easy(self):
        self._sync_guide()
        self.tree.setColumnHidden(5, self._easy)  # 명령 열 (없으면 남는 폭은 이름·설정이 나눔 — autosize_columns)
        if self._easy:
            self.log_view.setFont(QApplication.font())
        else:
            mono = QFont('Consolas')
            mono.setPointSizeF(9 * _scale)
            mono.setStyleHint(QFont.StyleHint.Monospace)
            self.log_view.setFont(mono)
        self.btn_folder.setVisible(not self._easy)
        # 열 폭: 이 모드에서 사용자가 바꿔 둔 폭이 있으면 그대로, 없으면 내용에 맞춰 자동
        self._user_cols = False
        self._restore_column_widths()
        if not self._user_cols:
            QTimer.singleShot(0, self.autosize_columns)
        if hasattr(self, 'pick_hint'):
            self.update_buttons()

    # ── 열 폭 기억 (쉬운 사용 모드 켬/끔 따로) ──
    def _col_key(self) -> str:
        return 'col_widths_easy' if getattr(self, '_easy', False) else 'col_widths'

    def _restore_column_widths(self):
        ws = self._ups.get(self._col_key()) or []
        if len(ws) < 5 or not all(isinstance(w, int) and w > 20 for w in ws[:5]):
            return
        self._sizing = True
        try:
            for i, w in enumerate(ws[:5]):
                self.tree.setColumnWidth(i, w)
        finally:
            self._sizing = False
        self._user_cols = True

    def _save_column_widths(self):
        self._ups[self._col_key()] = [self.tree.columnWidth(i) for i in range(5)]
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001
            pass

    def reset_column_widths(self):
        self._ups[self._col_key()] = []
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
        except Exception:  # noqa: BLE001
            pass
        self._user_cols = False
        self.autosize_columns()

    def _open_data_dir(self):
        with childenv.outside():
            os.startfile(str(core.DATA_DIR))

    # ── 상태 표시 ──
    def refresh_launcher_status(self):
        try:
            info = core.launcher_task_info()
        except Exception as e:  # noqa: BLE001
            self.launcher_label.setText(f'시작 관리자 자동 실행: 확인 실패 ({e})')
            self._launcher_registered = None
            self.btn_register.setText('로그인할 때 자동 실행 켜기')
            self.btn_register.setVisible(True)
            self.btn_unregister.setVisible(False)
            return
        self._launcher_registered = info is not None
        self._launcher_path_ok = bool(info is None or info.get('path_ok', True))
        if info is None:
            self.warn_box.hide()
            self.launcher_label.setText('시작 관리자 자동 실행: 꺼짐 (로그인할 때 아무것도 켜지 않음)')
        else:
            last = (info.get('last') or '').split('+')[0].split('.')[0].strip()
            if not last or last.startswith(('1899', '1999', '1601', '1900')):
                last_text = '아직 실행 안 됨'
            else:
                last_text = f'{core.when_text(last)} ({info.get("result", "")})'
            state = '켜짐' if info.get('enabled') else '꺼짐 (작업 스케줄러에서 꺼 둠)'
            text = f'시작 관리자 자동 실행: {state} · 마지막 실행 {last_text}'
            if info.get('running'):
                text += f' · 감시 중 (마지막 확인 {info.get("watching", "")[-8:]})'
            if not self._launcher_path_ok:
                old_dir, new_dir = info.get('task_dir', ''), info.get('want_dir', '')
                self.warn_old.setFullText(f'    로그인할 때 켜는 것: {old_dir or "(알 수 없음)"}')
                self.warn_new.setFullText(f'    지금 이 프로그램: {new_dir}')
                self.warn_box.setToolTip(
                    f'작업 스케줄러의 "{core.LAUNCHER_TASK}" 작업(시작 관리자 자신의 자동 실행)이\n'
                    '다른 폴더의 시작 관리자를 켜도록 적혀 있습니다. 폴더를 옮겼거나 다른 복사본이면\n'
                    '"자동 실행 경로를 지금 위치로 고치기"를 누르세요.')
            self.warn_box.setVisible(not self._launcher_path_ok)
            self.launcher_label.setText(text)
        # 켜기 버튼은 꺼져 있을 때만, 위치가 어긋났을 때는 '고치기'로 보인다. 끄기 버튼은 켜져 있을 때만.
        enabled = bool(info and info.get('enabled'))
        if not self._launcher_registered or not enabled:
            self.btn_register.setText('로그인할 때 자동 실행 켜기')
            self.btn_register.setVisible(True)
        elif not self._launcher_path_ok:
            self.btn_register.setText('자동 실행 경로를 지금 위치로 고치기')
            self.btn_register.setVisible(True)
        else:
            self.btn_register.setVisible(False)
        self.btn_register.setEnabled(True)
        self.btn_unregister.setVisible(bool(self._launcher_registered))
        self.btn_unregister.setEnabled(bool(self._launcher_registered))
        easy = getattr(self, '_easy', False)
        # 쉬운 사용 모드에서 아직 자동 실행을 안 켰으면 크게 강조한 안내를 띄우고, 위쪽 작은 켜기 버튼은 숨긴다
        need_setup = easy and not enabled
        self.setup_banner.setVisible(need_setup)
        if need_setup:
            self.btn_register.setVisible(False)
        # '시작 관리자 멈추기'·'설정 폴더'는 쉬운 사용 모드에선 ⋯ 더보기 메뉴에만
        self.btn_unregister.setVisible(bool(self._launcher_registered) and not easy)
        self.btn_folder.setVisible(not easy)
        if easy:
            # 쉬운 사용 모드: 정상인지 아닌지만 (자세한 상태는 마우스를 올리면)
            self.launcher_label.setToolTip(self.launcher_label.text())
            if not enabled:
                self.launcher_label.setText('⚠ 로그인할 때 자동 실행이 꺼져 있어, 시작 관리자가 아무것도 켜지 않습니다')
            elif not self._launcher_path_ok:
                self.launcher_label.setText('⚠ 확인이 필요합니다 (아래 안내를 보세요)')
            else:
                self.launcher_label.setText('✓ 정상 동작 중')
        else:
            self.launcher_label.setToolTip('')

    def refresh_log(self):
        try:
            text = core.read_log_tail()
        except Exception as e:  # noqa: BLE001
            text = f'(기록을 읽지 못함: {e})'
        if getattr(self, '_easy', False) and text and not text.startswith('(기록을'):
            text = easy_log(text)
        self.log_view.setPlainText(text or '(아직 실행 기록이 없습니다)')
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))  # 글꼴이 바뀐 직후엔 줄 배치가 늦게 끝나므로 한 번 더 맨 아래로

    # ── 목록 갱신 ──
    def _modal_open(self) -> bool:
        return QApplication.activeModalWidget() is not None

    def _auto_refresh(self):
        if self._modal_open() or self._busy or not self.isVisible():
            return
        self.refresh()

    def on_refresh_clicked(self):
        self.refresh_launcher_status()
        self.refresh_log()
        self.refresh()

    def refresh(self, initial: bool = False, keep_key: str | None = None):
        if self._refreshing:
            return
        self._refreshing = True
        if initial:
            self.statusBar().showMessage('목록을 읽는 중…')
        w = Worker(core.list_entries, self)
        self._workers.add(w)

        def done(result, err):
            self._workers.discard(w)
            self._refreshing = False
            if err:
                self.statusBar().showMessage(f'목록을 읽지 못함: {err}')
            else:
                self._populate(result, keep_key)
                self.statusBar().showMessage(f'항목 {len(result)}개 · 갱신 {core.now_text()}')
            w.deleteLater()
            self.refreshed.emit()

        w.finished_with.connect(done)
        w.start()

    def selected_entry(self) -> core.Entry | None:
        it = self.tree.currentItem()
        if it is None or not it.isSelected():
            return None
        return it.data(0, ROLE_ENTRY)

    # ── 정렬 ──
    @staticmethod
    def _state_rank(e: core.Entry) -> int:
        return 1 if e.adopted_by else (0 if e.enabled else 2)       # 켜짐 → 옮김 → 꺼짐

    @staticmethod
    def _run_rank(e: core.Entry) -> int:
        return 0 if e.running else (1 if e.running is None else 2)  # 실행 중 → ? → 꺼짐

    def _default_key(self, e: core.Entry):
        return (self._state_rank(e), self._run_rank(e), e.name.casefold())

    def _sorted(self, es: list[core.Entry], keep_order: bool = False) -> list[core.Entry]:
        """그룹 안 정렬. 기본: 자동 실행(하는 것 위) → 지금 실행 중 → 이름(abc·가나다).
        머리글을 누르면 그 열 기준 오름/내림차순, 같은 값끼리는 기본 순서.
        관리 실행기는 켜는 순서가 의미 있으므로 늘 설정 순서 그대로 둔다."""
        if keep_order:
            return list(es)
        result = sorted(es, key=self._default_key)
        col = self._sort_col
        if col is not None:
            keys = {
                0: lambda e: e.name.casefold(),
                1: self._state_rank,
                2: self._run_rank,
                3: lambda e: (e.opts or '').casefold(),
                4: lambda e: e.last_time or '',
                5: lambda e: e.command.casefold(),
            }
            result.sort(key=keys[col], reverse=self._sort_desc)  # 안정 정렬이라 같은 값은 기본 순서 유지
        return result

    def on_header_clicked(self, col: int):
        # 같은 열을 누를 때마다: 오름차순 → 내림차순 → 기본 정렬
        if self._sort_col != col:
            self._sort_col, self._sort_desc = col, False
        elif not self._sort_desc:
            self._sort_desc = True
        else:
            self._sort_col = None
        hdr = self.tree.header()
        if self._sort_col is None:
            hdr.setSortIndicatorShown(False)
        else:
            hdr.setSortIndicatorShown(True)
            hdr.setSortIndicator(col, Qt.SortOrder.DescendingOrder if self._sort_desc
                                 else Qt.SortOrder.AscendingOrder)
        if self._entries:
            self._populate(self._entries)

    def _populate(self, entries: list[core.Entry], keep_key: str | None = None):
        sel = keep_key or (self.selected_entry().key if self.selected_entry() else None)
        vbar = self.tree.verticalScrollBar().value()
        self._entries = entries
        # 그룹 순서: 관리 실행기 먼저, 나머지는 출처 정의 순서
        order = list(core.SOURCE_LABELS.keys())
        groups: dict[str, list[core.Entry]] = {}
        for e in entries:
            if self._easy and e.source == 'task' and e.name == core.LAUNCHER_TASK:
                continue  # 시작 관리자 자신을 켜는 작업: 쉬운 사용 모드에선 숨김(맨 위 상태 줄이 같은 정보)
            groups.setdefault(e.source, []).append(e)
        sources = sorted(groups, key=lambda s: order.index(s) if s in order else 99)

        grey = QBrush(QColor('#9a9a9a'))
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        select_item = None
        for src in sources:
            es = self._sorted(groups[src], keep_order=(src == 'managed'))
            label = es[0].source_label
            if self._easy and src in EASY_GROUP_NOTE:
                label += f' — {EASY_GROUP_NOTE[src]}'
            head = QTreeWidgetItem([f'{label}  ({len(es)})'])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setData(0, ROLE_GROUP, src)
            if src in GROUP_HELP:
                tip = GROUP_HELP[src]
                if src.startswith('folder_'):
                    tip += '\n\n더블클릭하면 이 폴더를 엽니다.'
                head.setToolTip(0, tip)
            f = head.font(0)
            f.setBold(True)
            for c in range(6):
                head.setFont(c, f)
                head.setBackground(c, QBrush(QColor('#e8eef7')))
                head.setForeground(c, QBrush(QColor('#23406b')))
            self.tree.addTopLevelItem(head)
            head.setFirstColumnSpanned(True)  # 묶음 이름은 열 너비에 안 잘리게 한 줄 전체를 씀
            for e in es:
                name = e.name + ('  (관리자 권한)' if e.needs_admin else '')
                is_launcher = e.source == 'task' and e.name == core.LAUNCHER_TASK
                if is_launcher:
                    name += '  (시작 관리자 자신 · [시작 관리자 사용 중지]로 끔)'
                if e.adopted_by:
                    state = '시작 관리자가 켬'
                else:
                    state = '켜짐' if e.enabled else '꺼짐'
                opts = e.opts
                if e.source == 'task':
                    # 작업 스케줄러의 '언제 켜지는지'는 설정이 아니라 자동 실행 정보 → 자동 실행 칸에 함께
                    if e.enabled and e.opts == '정해진 때 없음':
                        state = '직접 켤 때만'  # 정해진 때가 없으면 다른 프로그램·사람이 켤 때만 돈다
                    elif e.opts:
                        state = f'{state} · {e.opts}'
                    opts = ''
                if e.source == 'managed' and e.name == core.SELF_ITEM_NAME:
                    e.running = True  # 시작 관리자 자신(트레이) — 이 창이 떠 있으니 실행 중
                run = '?' if e.running is None else ('● 실행 중' if e.running else '–')
                last = e.last
                if self._easy and (' · 실패' in last or ' · 종료 코드' in last):
                    last = last.split(' · ')[0]  # 실패·종료 코드는 일반 사용자에게 의미가 없어 숨긴다(끄면 보임)
                row = QTreeWidgetItem([name, state, run, opts, last, e.command])
                row.setData(0, ROLE_ENTRY, e)
                tip = e.command
                if e.source == 'managed' and e.name == core.SELF_ITEM_NAME:
                    tip = ('지금 보고 있는 이 프로그램(시작 관리자 창)입니다.\n'
                           '로그인할 때 창은 숨긴 채 작업 표시줄 오른쪽 시계 옆에 아이콘으로 켜 둡니다.\n'
                           '끄면 아이콘만 뜨지 않고, 아래 항목들은 그대로 켜집니다.')
                if e.needs_admin:
                    tip = '관리자 권한 필요 (켜거나 끌 때 확인 창이 뜰 수 있음)\n' + tip
                row.setToolTip(0, tip)
                row.setToolTip(1, state)
                row.setToolTip(3, (e.opts_tip or e.opts) if opts else '')
                row.setToolTip(4, e.last)
                row.setToolTip(5, e.command)
                if e.needs_admin:
                    row.setToolTip(0, '관리자 권한 필요\n' + e.command)
                if e.running:
                    row.setForeground(2, QBrush(QColor('#1a8a3a')))
                inactive = (not e.enabled) or bool(e.adopted_by)
                if inactive:  # '함'은 보통 글자색(파란색이면 눌러지는 링크처럼 보임), 꺼진 항목만 회색
                    for c in range(6):
                        row.setForeground(c, grey)
                if core.STOPPED_PREFIX in (e.last or ''):
                    row.setForeground(4, QBrush(QColor('#c62828')))
                head.addChild(row)
                if sel and e.key == sel:
                    select_item = row
            head.setExpanded(True)
        self.autosize_columns()
        self.tree.setUpdatesEnabled(True)
        self._update_tray_tooltip()
        if select_item is not None:
            self.tree.setCurrentItem(select_item)
        self.tree.verticalScrollBar().setValue(vbar)
        self.update_buttons()

    # ── 버튼 상태 ──
    def update_buttons(self):
        """고른 줄에 쓸 수 있는 버튼만 보인다(회색 버튼을 늘어놓지 않음). 아무것도 안 골랐으면 안내 한 줄과 [새 관리 항목…]만.
        '목록에서 삭제'는 위험하고 드물게 쓰므로 버튼 줄에는 두지 않고 오른쪽 클릭 메뉴에만 나온다."""
        e = self.selected_entry()
        busy = self._busy > 0
        managed = bool(e and e.source == 'managed')
        adoptable = bool(e and e.source.startswith(ADOPTABLE_PREFIX) and not e.adopted_by)
        launcher_task = bool(e and e.source == 'task' and e.name == core.LAUNCHER_TASK)
        is_self = bool(managed and e.name == core.SELF_ITEM_NAME)
        if e:
            self.btn_toggle.setText('자동 실행 끄기' if e.enabled else '자동 실행 켜기')
        else:
            self.btn_toggle.setText('자동 실행 켜기/끄기')
        # 옮겨 온 항목은 '원래대로 돌려놓기', 직접 만든 항목은 '시작 관리자에서 빼기'
        origin = False
        if managed:
            it = self._find_item(e.managed_id)
            origin = bool(it and it.origin)
        self.btn_release.setText('원래대로 돌려놓기' if origin else '시작 관리자에서 빼기')
        self.btn_release.setToolTip('시작 관리자가 켜는 목록에서 빼고, 옮겨 오기 전 Windows 자동 실행을 다시 켭니다' if origin
                                   else '시작 관리자가 켜는 목록에서 뺍니다 (로그인할 때 더는 켜지 않음)')
        deletable = bool(e) and not e.adopted_by and e.key != 'task:?' and not launcher_task and not (
            e.source == 'managed' and e.name == core.SELF_ITEM_NAME)
        applicable = {
            self.btn_toggle: bool(e) and not launcher_task,  # 시작 관리자 자신의 작업은 맨 위 버튼으로만
            self.btn_adopt: adoptable,
            # 설정(최소화·지연 등)은 Run·폴더 항목에도 연다: 저장하면 시작 관리자가 켜도록 옮겨진다.
            self.btn_settings: bool(e and (managed or adoptable or e.adopted_by)),
            self.btn_up: managed, self.btn_down: managed,
            # 시작 관리자 자신의 항목은 '지금 실행'(이미 떠 있음)·'빼기'(빼면 로그인 때 아이콘이 안 뜸)를 막는다
            self.btn_run: managed and not is_self, self.btn_release: managed and not is_self,
            self.btn_delete: deletable,
        }
        for b, ok in applicable.items():
            b.setEnabled(ok and not busy)
            if self._easy:
                # 쉬운 사용 모드: 고른 줄에 쓸 수 있는 버튼만. 삭제는 오른쪽 클릭 메뉴에만
                b.setVisible(ok and b is not self.btn_delete)
            else:
                b.setVisible(True)  # 끄면 예전처럼 모든 버튼을 늘 보여 준다(못 쓰는 건 회색)
        self.pick_hint.setVisible(self._easy and e is None)
        self.btn_new.setEnabled(not busy)

    # ── 공통 작업 실행 ──
    def run_task(self, fn, on_done, status: str, keep_key: str | None = None, refresh: bool = True):
        self._busy += 1
        self.update_buttons()
        self.statusBar().showMessage(status)
        w = Worker(fn, self)
        self._workers.add(w)

        def done(result, err):
            self._workers.discard(w)
            self._busy -= 1
            w.deleteLater()
            if err:
                show_warning(self, f'작업에 실패했습니다.\n\n{err}')
                self.statusBar().showMessage('실패: ' + err.splitlines()[0])
            elif on_done:
                on_done(result)
            self.refresh_log()
            self.update_buttons()
            if refresh:
                self.refresh(keep_key=keep_key)

        w.finished_with.connect(done)
        w.start()

    def _find_item(self, item_id: str) -> core.Item | None:
        for it in core.load_items():
            if it.id == item_id:
                return it
        return None

    def _notify(self, text: str, ms: int = 3000) -> None:
        """잠깐 보여 주고 저절로 닫히는 알림. 떠 있는 동안에도 다른 조작을 막지 않는다."""
        box = make_box(self, QMessageBox.Icon.Information, text)
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        t = QTimer(box)  # 알림 창의 자식: 먼저 닫혀도 타이머가 같이 사라짐
        t.setSingleShot(True)
        t.timeout.connect(box.close)
        t.start(ms)
        box.show()

    def _confirm(self, text: str, title: str = APP_TITLE) -> bool:
        box = make_box(self, QMessageBox.Icon.Question, text, yes_no=True)
        box.setWindowTitle(title)
        return box.exec() == QMessageBox.StandardButton.Yes

    # ── 새로 생긴 자동 실행 ──
    def _start_news_watch(self):
        self._news_popup = None
        self._news_busy = False
        self._news_timer = QTimer(self)
        self._news_timer.setInterval(30_000)
        self._news_timer.timeout.connect(self._check_news)
        self._news_timer.start()

    def _on_news_toggled(self, on: bool):
        self._ups['notify_new'] = on
        try:
            updater.save_settings(core.DATA_DIR, self._ups)
            if on:
                core.KNOWN_PATH.unlink(missing_ok=True)  # 꺼 둔 동안 생긴 것은 알리지 않고 지금부터 본다
        except Exception as e:  # noqa: BLE001
            show_warning(self, f'설정을 저장하지 못했습니다.\n\n{e}')

    def _check_news(self):
        if not self._ups['notify_new'] or self._news_popup or self._news_busy or self._busy or self._modal_open():
            return
        self._news_busy = True
        w = Worker(lambda: core.new_autostarts(core.list_entries()), self)
        self._workers.add(w)

        def done(result, err):
            self._workers.discard(w)
            w.deleteLater()
            self._news_busy = False
            if result and self._ups['notify_new'] and not self._modal_open() and can_interrupt():
                self._news_popup = NewAutostartPopup(self, result)
                self._news_popup.show()

        w.finished_with.connect(done)
        w.start()

    def on_news_closed(self, entries):
        self._news_popup = None
        try:
            core.add_known(e.key for e in entries)
        except OSError as e:
            core.log(f'새 자동 실행 기록을 저장하지 못함: {e}')

    # ── 설정 내보내기 / 가져오기 ──
    def on_export(self):
        f, _ = QFileDialog.getSaveFileName(self, '설정 내보내기', str(Path.home() / '시작 관리자 설정.json'), '설정 파일 (*.json)')
        if not f:
            return
        try:
            n = core.export_items(Path(f))
        except Exception as e:  # noqa: BLE001
            show_warning(self, f'내보내지 못했습니다.\n\n{e}')
            return
        make_box(self, QMessageBox.Icon.Information,
                 f'시작 관리자가 켜는 항목 {n}개를 저장했습니다.\n{f}\n\n'
                 '다른 PC 에서 [⋯ 더보기] → [설정 가져오기…]로 이 파일을 고르면 됩니다.\n'
                 'Windows 가 켜는 항목은 들어 있지 않습니다.').exec()

    def on_import(self):
        f, _ = QFileDialog.getOpenFileName(self, '설정 가져오기', str(Path.home()), '설정 파일 (*.json)')
        if not f:
            return
        try:
            new, skip = core.split_import(core.read_export(Path(f)))
        except Exception as e:  # noqa: BLE001
            show_warning(self, f'가져오지 못했습니다.\n\n{e}')
            return
        if not new:
            show_warning(self, '새로 넣을 항목이 없습니다.' + (f' (이미 있는 항목 {len(skip)}개)' if skip else ''))
            return
        lines = []
        for it in new[:12]:
            missing = it.type == 'exe' and not Path(it.path).exists()
            d = it.describe()
            lines.append(f'· {it.name}' + (' — ⚠ 이 PC 에 파일이 없음' if missing else '') + '\n    '
                         + (d if len(d) <= 90 else d[:87] + '…'))
        if len(new) > 12:
            lines.append(f'· 외 {len(new) - 12}개')
        if not self._confirm(f'항목 {len(new)}개를 추가할까요? 로그인할 때 아래 프로그램이 켜집니다.\n\n' + '\n'.join(lines)
                             + (f'\n\n이미 있는 항목 {len(skip)}개는 건너뜁니다.' if skip else '')):
            return
        self.run_task(lambda: core.import_items(new), None, '설정 가져오는 중…', keep_key=f'managed:{new[0].id}')

    # ── 상단 바 동작 ──
    def on_register(self):
        fixing = bool(self._launcher_registered) and not getattr(self, '_launcher_path_ok', True)
        if fixing:
            q = ('작업 스케줄러에 적힌 시작 관리자 위치를 지금 위치로 고칠까요?\n'
                 f'({core.APP_DIR})')
        else:
            q = ('로그인할 때 시작 관리자가 자동으로 켜지게 할까요?\n'
                 '켜지면 작업 표시줄 오른쪽(시계 옆)에 아이콘으로 뜨고, "시작 관리자가 켜는 항목"을 순서대로 켭니다.\n'
                 '(작업 스케줄러에 일반 권한으로 등록되며 언제든 끌 수 있습니다.)')
        if not self._confirm(q):
            return

        def after(_):
            self.refresh_launcher_status()
            self.statusBar().showMessage('자동 실행 경로를 고쳤습니다.' if fixing else '로그인할 때 자동 실행을 켰습니다.')

        # 멈출 때 Windows 에 돌려놓은 항목이 있으면 register_launcher 가 다시 이어받으므로 목록을 새로 읽는다
        self.run_task(core.register_launcher, after, '로그인 자동 실행 설정 중…', refresh=True)

    def on_unregister(self):
        on_ids = {x.managed_id for x in self._entries
                  if x.source == 'managed' and x.enabled and x.name != core.SELF_ITEM_NAME}
        # 돌려놓을 수 있는 것: 켜 둔 관리 항목 중 레지스트리·시작프로그램 폴더에서 옮겨 온 것(원래 항목이 남아 있음)
        movable = sum(1 for x in self._entries if x.adopted_by in on_ids and x.source in core._SOURCE_REG)
        own = len(on_ids) - movable

        if movable == 0:
            if not self._confirm('시작 관리자 사용을 중지할까요?\n\n'
                                 f'· 로그인해도 시작 관리자와, 시작 관리자가 켜는 항목 {len(on_ids)}개가 켜지지 않습니다.\n'
                                 '· Windows 가 켜는 항목(작업 스케줄러·시작 앱 등)은 그대로 켜집니다.\n'
                                 '· 다시 켜려면 맨 위 [로그인할 때 자동 실행 켜기]를 누르세요.'):
                return
            give_back = False
        else:
            text = ('시작 관리자 사용을 중지합니다.\n\n'
                    f'다른 곳에서 옮겨 온 항목 {movable}개는 어떻게 할까요?\n\n'
                    '· Windows 에 돌려놓기: 원래 자동 실행 항목을 다시 켜서, 로그인할 때 Windows 가 켭니다.\n'
                    '   (대기 시간·최소화·요일 같은 설정은 쓰이지 않지만 그대로 남아, 나중에 다시 켜면 이어집니다.)\n'
                    '· 켜지 않기: 로그인할 때 켜지지 않습니다.\n')
            if own:
                text += f'\n직접 만든 항목 {own}개는 돌려놓을 원래 항목이 없어 켜지지 않습니다.\n'
            text += '\n다시 켜려면 맨 위 [로그인할 때 자동 실행 켜기]를 누르세요.'
            box = make_box(self, QMessageBox.Icon.Question, text)
            box.setStandardButtons(QMessageBox.StandardButton.NoButton)
            b_back = box.addButton('Windows 에 돌려놓기 (추천)', QMessageBox.ButtonRole.AcceptRole)
            b_off = box.addButton('켜지 않기', QMessageBox.ButtonRole.DestructiveRole)
            b_cancel = box.addButton('취소', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(b_back)
            box.setEscapeButton(b_cancel)
            box.exec()
            if box.clickedButton() not in (b_back, b_off):
                return
            give_back = box.clickedButton() is b_back

        def work():
            core.unregister_launcher()
            return core.return_to_windows() if give_back else 0

        def after(n):
            self.refresh_launcher_status()
            if give_back:
                self.statusBar().showMessage(f'시작 관리자 사용을 중지하고, 옮겨 온 항목 {n}개를 Windows 에 돌려놓았습니다.')
            else:
                self.statusBar().showMessage('시작 관리자 사용을 중지했습니다. 로그인할 때 시작 관리자가 켜는 항목은 켜지지 않습니다.')

        self.run_task(work, after, '로그인 자동 실행 끄는 중…', refresh=give_back)

    # ── 행 동작 ──
    def on_toggle(self):
        e = self.selected_entry()
        if not e:
            return
        new = not e.enabled
        status = f'"{e.name}" {"켜는" if new else "끄는"} 중…'
        if e.needs_admin:
            status += ' (관리자 권한 확인 창이 뜰 수 있습니다)'
        self.run_task(lambda: core.set_enabled(e, new), None, status, keep_key=e.key)

    def on_adopt(self):
        e = self.selected_entry()
        if not e or not e.source.startswith(ADOPTABLE_PREFIX) or e.adopted_by:
            return
        if not self._confirm(
                f'"{e.name}" 을(를) 시작 관리자가 켜도록 옮길까요?\n\n'
                '· 원래 Windows 자동 실행 항목은 그대로 남지만 꺼집니다.\n'
                '· 대신 시작 관리자가 이 프로그램을 로그인할 때 켭니다 (순서·대기 시간·최소화·요일 설정 가능).\n'
                '· 나중에 "시작 관리자에서 빼기"를 누르면 원래 항목이 다시 켜집니다.'):
            return
        self.run_task(lambda: core.adopt(e), lambda it: self.statusBar().showMessage(
            f'"{e.name}" 을(를) 시작 관리자가 켜도록 옮겼습니다.'), f'"{e.name}" 옮기는 중…',
            keep_key=e.key)

    def on_settings(self):
        e = self.selected_entry()
        if not e:
            return
        if e.source.startswith(ADOPTABLE_PREFIX) and not e.adopted_by:
            # Run·폴더 항목: 설정을 저장하면 관리 실행기로 옮긴다 (Windows 자체 자동 실행엔 창 상태 옵션이 없음).
            try:
                preview = core.item_from_entry(e)
            except Exception as ex:
                show_warning(self, str(ex))
                return
            dlg = ItemDialog(self, preview)
            dlg.setWindowTitle(f'설정 - {e.name}')
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            new = dlg.item()
            if not self._confirm(
                    f'"{e.name}" 설정을 적용하려면 시작 관리자가 켜도록 옮겨야 합니다.\n\n'
                    '· 원래 Windows 자동 실행 항목은 그대로 남지만 꺼집니다.\n'
                    '· 로그인할 때 시작 관리자가 이 설정(최소화·대기 시간·요일·중복 방지)대로 켭니다.\n'
                    '· 나중에 "시작 관리자에서 빼기"를 누르면 원래대로 돌아갑니다.'):
                return
            self.run_task(lambda: core.adopt(e, new), lambda it: self.statusBar().showMessage(
                f'"{e.name}" 을(를) 시작 관리자가 켜도록 옮기고 설정을 저장했습니다.'), f'"{e.name}" 옮기는 중…',
                keep_key=f'managed:{new.id}')
            return
        item_id = e.managed_id if e.source == 'managed' else e.adopted_by
        if not item_id:
            return
        it = self._find_item(item_id)
        if it is None:
            show_warning(self, '이 항목을 설정 파일에서 찾지 못했습니다. 새로 고침해 주세요.')
            return
        dlg = ItemDialog(self, it)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new = dlg.item()
            self.run_task(lambda: core.update_item(new), None, '저장 중…', keep_key=e.key)

    def on_new(self):
        dlg = ItemDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new = dlg.item()
            self.run_task(lambda: core.update_item(new), None, '추가 중…', keep_key=f'managed:{new.id}')

    def _on_dragged(self, item_id: str, offset: int):
        e = next((x for x in self._entries if x.managed_id == item_id), None)
        self.run_task(lambda: core.move_item(item_id, offset), None, '순서 바꾸는 중…',
                      keep_key=e.key if e else None)

    def on_move(self, offset: int):
        e = self.selected_entry()
        if not e or e.source != 'managed':
            return
        self.run_task(lambda: core.move_item(e.managed_id, offset), None, '순서 바꾸는 중…', keep_key=e.key)

    def on_run_now(self):
        e = self.selected_entry()
        if not e or e.source != 'managed':
            return
        it = self._find_item(e.managed_id)
        if it is None:
            show_warning(self, '이 항목을 설정 파일에서 찾지 못했습니다. 새로 고침해 주세요.')
            return
        extra = ' (Steam 은 로그인될 때까지 몇 분 걸릴 수 있습니다)' if it.type == 'steam' else ''

        def after(result):
            if str(result).startswith('실패'):
                show_warning(self, f'"{it.name}": {result}')
            else:
                self._notify(f'"{it.name}": {result}')
                if str(result).startswith('켬') and it.can_check():
                    QTimer.singleShot(8000, lambda: self._check_after_run(it))
            self.statusBar().showMessage(f'"{it.name}": {result}')

        self.run_task(lambda: core.launch_item(it), after, f'"{it.name}" 실행 중…{extra}', keep_key=e.key)

    def _check_after_run(self, it):
        """[지금 실행] 8초 뒤에도 이 항목이 실행 중으로 안 보이면, 확인할 프로그램을 다시 지정하라고 알린다."""
        try:
            found = core.find_pids(it)
        except Exception:  # noqa: BLE001
            return
        if found:
            return
        box = make_box(self, QMessageBox.Icon.Information,
                       f'"{it.name}"을(를) 켰지만, 실행 중인지 확인하지 못했습니다.\n\n'
                       '켜는 파일과 실제로 계속 실행 중인 프로그램이 다를 수 있습니다\n'
                       '(예: Update.exe 로 켜면 Discord.exe, 실행 파일이 powershell.exe 로 스크립트를 띄움).\n'
                       '이대로면 중복 실행 방지·꺼지면 다시 켜기·최소화가 제대로 되지 않습니다.\n\n'
                       '설정 창의 [실행 중인 프로그램에서 고르기…] → [실행 파일 실행해보기]로\n'
                       '실제로 실행 중인 프로그램을 고르세요.\n'
                       'powershell·python 처럼 스크립트를 띄우는 프로그램이면 구분 키워드(스크립트 이름)도 함께 채워집니다.')
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.show()

    def on_release(self):
        e = self.selected_entry()
        if not e or e.source != 'managed':
            return
        it = self._find_item(e.managed_id)
        text = f'"{e.name}" 을(를) 시작 관리자에서 뺄까요?\n\n· 시작 관리자가 켜는 목록에서 이 항목이 빠집니다.\n'
        if it and it.origin:
            text += '· 레지스트리/시작프로그램 폴더에서 옮겨 온 항목이라 원래 항목이 다시 켜집니다.\n'
        else:
            text += '· 직접 만든 항목이라 되돌릴 원래 항목은 없습니다 (로그인할 때 더는 켜지지 않음).\n'
        if not self._confirm(text):
            return
        self.run_task(lambda: core.release(e.managed_id),
                      lambda _: self.statusBar().showMessage(f'"{e.name}" 을(를) 시작 관리자에서 뺐습니다.'),
                      f'"{e.name}" 빼는 중…')

    def on_delete(self):
        e = self.selected_entry()
        if not e or not self.btn_delete.isEnabled():
            return
        what = {
            'managed': '시작 관리자가 켜는 목록에서 지웁니다.',
            'task': '작업 스케줄러에서 작업을 삭제합니다.',
            'folder_user': '바로 가기 파일을 휴지통으로 보냅니다.',
            'folder_common': '바로 가기 파일을 휴지통으로 보냅니다.',
        }.get(e.source, '레지스트리 Run 값을 삭제합니다.')
        text = (f'"{e.name}" 을(를) 삭제할까요?\n\n· {what}\n')
        if e.source == 'managed':
            it = self._find_item(e.managed_id)
            if it and it.origin:
                text += f'· 옮겨 오기 전 원래 항목({it.origin.get("name")})도 같이 지웁니다.\n'
        if e.needs_admin:
            text += '· 관리자 권한 확인 창이 뜰 수 있습니다.\n'
        text += f'· 지우기 전 내용은 백업해 둡니다:\n  {core.BACKUP_DIR}\n\n자동 실행만 끄려면 "아니요" 후 "자동 실행 끄기"를 누르세요.'
        if not self._confirm(text):
            return
        self.run_task(lambda: core.delete_entry(e),
                      lambda b: self.statusBar().showMessage(f'"{e.name}" 을(를) 삭제했습니다. 백업: {b}'),
                      f'"{e.name}" 삭제 중…')

    def on_double_click(self, item, _col):
        e = item.data(0, ROLE_ENTRY)
        if e is None:
            # 묶음 이름 줄: 시작프로그램 폴더면 그 폴더를 연다
            src = item.data(0, ROLE_GROUP) or ''
            if src.startswith('folder_'):
                try:
                    folder = core._startup_folders()[src]
                    with childenv.outside():
                        os.startfile(str(folder))
                except Exception as ex:  # noqa: BLE001
                    show_warning(self, f'폴더를 열지 못했습니다.\n\n{ex}')
            return
        if self.btn_settings.isEnabled():
            self.on_settings()

    def on_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None or item.data(0, ROLE_ENTRY) is None:
            return
        self.tree.setCurrentItem(item)
        self.update_buttons()
        menu = QMenu(self)
        actions = [
            (self.btn_toggle, self.on_toggle),
            (self.btn_adopt, self.on_adopt),
            (self.btn_settings, self.on_settings),
            (self.btn_up, lambda: self.on_move(-1)),
            (self.btn_down, lambda: self.on_move(1)),
            (self.btn_run, self.on_run_now),
            (self.btn_release, self.on_release),
            (self.btn_delete, self.on_delete),
        ]
        for btn, fn in actions:
            if btn.isEnabled():
                label = {self.btn_up: '▲ 위로', self.btn_down: '▼ 아래로'}.get(btn, btn.text())
                act = QAction(label, menu)
                act.triggered.connect(fn)
                menu.addAction(act)
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()


# ───────────────────────── 앱 설정 ─────────────────────────

def apply_style(app: QApplication):
    from PyQt6.QtWidgets import QProxyStyle, QStyle

    PM = QStyle.PixelMetric
    SCALED_METRICS = {PM.PM_IndicatorWidth, PM.PM_IndicatorHeight, PM.PM_CheckBoxLabelSpacing, PM.PM_ButtonIconSize,
                      PM.PM_SmallIconSize, PM.PM_ScrollBarExtent, PM.PM_MessageBoxIconSize}

    class _Style(QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, returnData=None):
            if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
                return 300  # 툴팁이 빨리 뜨게(기본 약 0.7초)
            return super().styleHint(hint, option, widget, returnData)

        def pixelMetric(self, metric, option=None, widget=None):
            v = super().pixelMetric(metric, option, widget)
            return px(v) if metric in SCALED_METRICS else v

    app.setStyle(_Style('Fusion'))
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor('#f5f6f8'))
    pal.setColor(QPalette.ColorRole.WindowText, QColor('#222222'))
    pal.setColor(QPalette.ColorRole.Base, QColor('#ffffff'))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor('#f8f9fb'))
    pal.setColor(QPalette.ColorRole.Text, QColor('#222222'))
    pal.setColor(QPalette.ColorRole.Button, QColor('#ffffff'))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor('#222222'))
    pal.setColor(QPalette.ColorRole.Highlight, QColor('#2f6fd6'))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor('#ffffff'))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor('#ffffe8'))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor('#222222'))
    app.setPalette(pal)
    apply_scale(updater.load_settings(core.DATA_DIR)['ui_scale'])


def apply_scale(percent: int) -> None:
    """프로그램 전체의 글꼴과 공통 스타일을 이 배율로. 이미 만든 창은 scale_tree 로 따로 맞춘다."""
    global _scale
    _scale = max(SCALE_MIN, min(SCALE_MAX, percent)) / 100
    app = QApplication.instance()
    font = QFont('Malgun Gothic')
    font.setPointSizeF(9 * _scale)
    app.setFont(font)
    app.setStyleSheet(css("""
        QPushButton { padding: 5px 12px; border: 1px solid #c5cad3; border-radius: 5px; background: #ffffff; }
        QPushButton:hover { background: #eef3fb; }
        QPushButton:disabled { color: #a8a8a8; background: #f1f2f4; }
        QTreeWidget { border: 1px solid #d3d7de; border-radius: 5px; }
        QTreeWidget::item { padding: 3px 2px; }
        QTreeWidget::item:hover { background: #e6effb; }
        QTreeWidget::item:selected { background: #2f6fd6; color: #ffffff; }
        QHeaderView::section { background: #eceff4; padding: 5px; border: none;
                               border-right: 1px solid #d3d7de; font-weight: 600; }
        QLineEdit, QSpinBox, QTimeEdit, QComboBox, QPlainTextEdit { border: 1px solid #c5cad3; border-radius: 4px; padding: 3px; }
        QLineEdit:disabled, QSpinBox:disabled, QTimeEdit:disabled, QComboBox:disabled { background: #eceef2; color: #9a9a9a; border-color: #d6d9df; }
        QTabWidget::pane { border: 1px solid #d3d7de; border-radius: 5px; background: #ffffff; }
    """ + _spin_style()))


def _spin_style() -> str:
    """숫자 칸(QSpinBox)의 올림/내림 화살표: 스타일시트를 쓰면 기본 화살표가 거의 안 보이므로 직접 그린 화살표로."""
    import tempfile
    folder = Path(tempfile.gettempdir()) / 'StartupManager-ui'
    try:
        folder.mkdir(exist_ok=True)
        from PyQt6.QtGui import QPolygonF
        from PyQt6.QtCore import QPointF
        for name, up, color in (('up', True, '#374151'), ('down', False, '#374151'),
                                ('up_off', True, '#b0b4bb'), ('down_off', False, '#b0b4bb')):
            pm = QPixmap(48, 48)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            pts = [(6, 34), (42, 34), (24, 12)] if up else [(6, 14), (42, 14), (24, 36)]
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
            p.end()
            pm.save(str(folder / f'{name}.png'))
    except Exception:  # noqa: BLE001
        return ''
    u = folder.as_posix()
    return f"""
        QSpinBox {{ padding-right: 24px; }}
        QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 22px;
            border-left: 1px solid #c5cad3; background: #f1f3f6; }}
        QSpinBox::up-button {{ subcontrol-position: top right; border-bottom: 1px solid #dde0e6;
            border-top-right-radius: 4px; }}
        QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 4px; }}
        QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: #dce7f8; }}
        QSpinBox::up-arrow {{ image: url({u}/up.png); width: 11px; height: 11px; }}
        QSpinBox::down-arrow {{ image: url({u}/down.png); width: 11px; height: 11px; }}
        QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off {{ image: url({u}/up_off.png); }}
        QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off {{ image: url({u}/down_off.png); }}
    """


def selftest(win: MainWindow, app: QApplication):
    def report():
        counts: dict[str, int] = {}
        for e in win._entries:
            counts[e.source_label] = counts.get(e.source_label, 0) + 1
        print('SELFTEST OK 총', len(win._entries), '개', flush=True)
        for i in range(win.tree.topLevelItemCount()):
            h = win.tree.topLevelItem(i)
            print(f'  {h.text(0)} -> 행 {h.childCount()}', flush=True)
        print('  런처 라벨:', win.launcher_label.text(), flush=True)
        print('  로그 글자 수:', len(win.log_view.toPlainText()), flush=True)
        # 대화상자도 한 번 만들어 본다 (표시 안 함)
        d = ItemDialog(win)
        d._type_changed()
        QTimer.singleShot(0, app.quit)

    win.refreshed.connect(report)
    QTimer.singleShot(60000, lambda: (print('SELFTEST TIMEOUT', flush=True), app.exit(1)))


def main() -> int:
    if hasattr(Qt, 'HighDpiScaleFactorRoundingPolicy'):
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_TITLE)
    is_test = '--selftest' in sys.argv

    server = None
    if not is_test:
        sock = QLocalSocket()
        sock.connectToServer(SERVER_NAME)
        if sock.waitForConnected(300):
            sock.write(b'show')
            sock.flush()
            sock.waitForBytesWritten(300)
            sock.disconnectFromServer()
            return 0
        QLocalServer.removeServer(SERVER_NAME)
        server = QLocalServer()
        server.listen(SERVER_NAME)

    apply_style(app)
    win = MainWindow()
    if server is not None:
        def on_conn():
            c = server.nextPendingConnection()
            if c:
                c.readyRead.connect(c.readAll)
                c.disconnectFromServer()
            win.bring_to_front()
        server.newConnection.connect(on_conn)
    if is_test:
        selftest(win, app)
    if '--tray' not in sys.argv or win.tray is None:
        win.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
