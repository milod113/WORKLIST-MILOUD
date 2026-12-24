"""
ui_drawer.py — Interface principale de WorklistPin.

  PinTab        : onglet replié collé au bord de l'écran (WL (n)), déplaçable.
  Drawer        : tiroir déplié (en-tête, recherche, cartes patients).
  PatientCard   : carte compacte, chaque champ se copie en 1 clic.
  Controller    : relie config, client worklist (QThread), tiroir, onglet, tray.

Anti-vol de focus : les deux fenêtres sont « non activables » (WS_EX_NOACTIVATE).
Un clic copie la valeur sans retirer le focus clavier de la console
d'acquisition. Seul un clic dans la barre de recherche rend temporairement la
fenêtre activable ; Entrée / Échap / une copie rendent alors le focus à la
fenêtre qui l'avait avant.
"""
from __future__ import annotations

import logging
import sys
import time
from datetime import datetime

from PyQt6.QtCore import (QEasingCurve, QEvent, QObject, QParallelAnimationGroup, QPoint,
                          QPropertyAnimation, QRect, QRectF, QSize, Qt, QThread, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import (QAction, QColor, QFont, QGuiApplication, QIcon, QPainter,
                         QPainterPath, QPen, QPixmap)
from PyQt6.QtWidgets import (QApplication, QCheckBox, QFrame, QGraphicsOpacityEffect,
                             QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                             QScrollArea, QSizePolicy, QSystemTrayIcon, QToolButton,
                             QVBoxLayout, QWidget)

from config_manager import ConfigManager, set_start_with_windows
from worklist_client import WorklistItem, fetch_worklist, strip_accents

log = logging.getLogger("WorklistPin")

STATUS_COLORS = {
    "online": "#3ccf6e",
    "offline": "#f0a030",
    "error": "#e5484d",
    "busy": "#4ea1ff",
    "unknown": "#8a93a5",
}

# ===========================================================================
# Win32 : fenêtres non activables, premier plan, topmost
# ===========================================================================
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _user32.SetWindowLongW.restype = ctypes.c_long
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
    HWND_TOPMOST = ctypes.c_void_p(-1)

    def win_set_noactivate(widget: QWidget, enabled: bool) -> None:
        hwnd = int(widget.winId())
        style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new = (style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) if enabled else (style & ~WS_EX_NOACTIVATE)
        if new != style:
            _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new)

    def win_foreground() -> int:
        return int(_user32.GetForegroundWindow() or 0)

    def win_set_foreground(hwnd: int) -> None:
        if not hwnd or not _user32.IsWindow(hwnd):
            return
        if _user32.SetForegroundWindow(hwnd):
            return
        # Repli : attacher temporairement notre file d'entrée à celle du 1er plan
        fg = _user32.GetForegroundWindow()
        fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        me = _kernel32.GetCurrentThreadId()
        if fg_thread and fg_thread != me:
            _user32.AttachThreadInput(me, fg_thread, True)
            _user32.SetForegroundWindow(hwnd)
            _user32.AttachThreadInput(me, fg_thread, False)

    def win_keep_topmost(widget: QWidget) -> None:
        _user32.SetWindowPos(int(widget.winId()), HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
else:  # autres OS : no-op (dev uniquement)
    def win_set_noactivate(widget, enabled):  # noqa: D401
        pass

    def win_foreground() -> int:
        return 0

    def win_set_foreground(hwnd) -> None:
        pass

    def win_keep_topmost(widget) -> None:
        widget.raise_()


# ===========================================================================
# Style
# ===========================================================================
STYLE = """
QWidget { color: #e6e9ef; font-family: 'Segoe UI'; font-size: 9pt; }
#drawerRoot { background: #1b2029; border: 1px solid #343c4c; border-radius: 10px; }
#title { font-size: 10.5pt; font-weight: 600; }
#subtitle { color: #8a93a5; font-size: 8pt; }
QToolButton { background: transparent; border: none; border-radius: 5px; padding: 3px 6px;
              font-size: 11pt; color: #c9d1df; }
QToolButton:hover { background: #2d3545; }
QToolButton:pressed { background: #3a4458; }
QLineEdit { background: #11151c; border: 1px solid #343c4c; border-radius: 6px; padding: 5px 8px; }
QLineEdit:focus { border-color: #4ea1ff; }
QScrollArea, #listHost { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #3a4458; border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

#card { background: #252c39; border: 1px solid #313a4b; border-radius: 8px; }
#card:hover { border-color: #46526a; }
#card[done="true"] { background: #1f242e; border-color: #2a303c; }

CopyChip { border-radius: 4px; padding: 1px 4px; background: transparent; }
CopyChip:hover { background: #34405a; }
CopyChip[copied="true"] { background: #1f6f43; color: #ffffff; }
CopyChip#lastName { font-size: 11pt; font-weight: 700; color: #ffffff; }
CopyChip#firstName { font-size: 11pt; color: #e6e9ef; }
CopyChip#value { font-family: 'Consolas', 'Segoe UI'; color: #d6e4ff; }
CopyChip#exam { color: #f2d49b; }
#fieldLabel { color: #7d879a; font-size: 7.5pt; }
#meta { color: #a9b3c4; }
#time { color: #4ea1ff; font-weight: 600; }
#statusTag { color: #8a93a5; font-size: 7.5pt; }
#doneBtn { font-size: 8pt; border: 1px solid #3a4458; padding: 1px 8px; }
#doneBtn:checked { background: #1f6f43; border-color: #2b8a57; color: #fff; }
#empty { color: #8a93a5; padding: 24px; }
#footer { color: #8a93a5; font-size: 8pt; }
QCheckBox { color: #a9b3c4; font-size: 8pt; spacing: 4px; }
QCheckBox::indicator { width: 12px; height: 12px; }
#grip { background: transparent; }
#grip:hover { background: #2d3545; border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }
QMenu { background: #252c39; border: 1px solid #3a4458; }
QMenu::item { padding: 5px 18px; }
QMenu::item:selected { background: #34405a; }
QToolTip { background: #11151c; color: #e6e9ef; border: 1px solid #3a4458; }
"""


def make_app_icon(color: str = "#4ea1ff", size: int = 64) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1f3a5f"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.2, size * 0.2)
    p.setPen(QPen(QColor("#e6e9ef"), size * 0.07, cap=Qt.PenCapStyle.RoundCap))
    for i, w in enumerate((0.55, 0.45, 0.5)):
        y = size * (0.32 + i * 0.18)
        p.drawLine(int(size * 0.2), int(y), int(size * (0.2 + w)), int(y))
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    r = size * 0.13
    p.drawEllipse(QRectF(size * 0.78 - r, size * 0.78 - r, 2 * r, 2 * r))
    p.end()
    return QIcon(pm)


# ===========================================================================
# Onglet replié
# ===========================================================================
class PinTab(QWidget):
    clicked = pyqtSignal()
    moved = pyqtSignal(int)
    menu_requested = pyqtSignal(QPoint)

    W, H = 32, 110

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Worklist — clic : ouvrir · glisser : déplacer · clic droit : menu")
        self.count = 0
        self.status = "unknown"
        self.side = "right"
        self.idle_opacity = 0.6
        self._hover = False
        self._press_global: QPoint | None = None
        self._press_y = 0
        self._dragging = False
        self.winId()
        win_set_noactivate(self, True)
        self.setWindowOpacity(self.idle_opacity)

    def set_state(self, count: int, status: str) -> None:
        self.count, self.status = count, status
        self.update()

    def set_side(self, side: str) -> None:
        self.side = side
        self.update()

    def set_idle_opacity(self, value: float) -> None:
        self.idle_opacity = max(0.2, min(1.0, value))
        if not self._hover:
            self.setWindowOpacity(self.idle_opacity)

    def showEvent(self, e):
        super().showEvent(e)
        win_set_noactivate(self, True)

    def enterEvent(self, e):
        self._hover = True
        self.setWindowOpacity(1.0)
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        if not self._dragging:
            self.setWindowOpacity(self.idle_opacity)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_global = e.globalPosition().toPoint()
            self._press_y = self.y()
            self._dragging = False
        elif e.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press_global is None:
            return
        dy = e.globalPosition().toPoint().y() - self._press_global.y()
        if not self._dragging and abs(dy) > 5:
            self._dragging = True
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        if self._dragging:
            geo = self.screen().availableGeometry()
            y = max(geo.top(), min(self._press_y + dy, geo.bottom() - self.H + 1))
            self.move(self.x(), y)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or self._press_global is None:
            return
        was_dragging = self._dragging
        self._press_global = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if was_dragging:
            self.moved.emit(self.y())
        else:
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.W, self.H
        # coin arrondi uniquement côté intérieur de l'écran
        rect = QRectF(0.5, 0.5, w + 12, h - 1) if self.side == "right" else QRectF(-12, 0.5, w + 11.5, h - 1)
        path = QPainterPath()
        path.addRoundedRect(rect, 9, 9)
        p.setPen(QPen(QColor("#4b5873"), 1))
        p.setBrush(QColor("#24406a") if self._hover else QColor("#1f3a5f"))
        p.drawPath(path)
        # pastille de statut
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(STATUS_COLORS.get(self.status, STATUS_COLORS["unknown"])))
        p.drawEllipse(QRectF(w / 2 - 4.5, 9, 9, 9))
        # texte vertical
        p.save()
        p.translate(w / 2, h / 2 + 6)
        p.rotate(-90 if self.side == "right" else 90)
        f = QFont("Segoe UI", 9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(-40, -10, 80, 20), Qt.AlignmentFlag.AlignCenter, f"WL ({self.count})")
        p.restore()
        # chevron
        p.setPen(QColor("#9fb3d1"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(QRectF(0, h - 20, w, 16), Qt.AlignmentFlag.AlignCenter,
                   "‹" if self.side == "right" else "›")
        p.end()


# ===========================================================================
# Champ copiable
# ===========================================================================
class CopyChip(QLabel):
    copied = pyqtSignal(str, str)   # valeur, libellé

    def __init__(self, value: str, display: str | None = None, label: str = "",
                 role: str = "value", parent: QWidget | None = None):
        super().__init__(parent)
        self._value = value or ""
        self._display = (display if display is not None else self._value) or "—"
        self._shown = self._display
        self._label = label
        self.setObjectName(role)
        self.setProperty("copied", False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._restore)
        if self._value:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(f"Cliquer pour copier {label} : {self._value}" if label else
                            f"Cliquer pour copier : {self._value}")
        QLabel.setText(self, self._shown)

    # texte élidé si la carte est trop étroite
    def _apply_text(self) -> None:
        avail = self.contentsRect().width()
        txt = self._shown
        if avail > 12:
            txt = self.fontMetrics().elidedText(self._shown, Qt.TextElideMode.ElideRight, avail)
        QLabel.setText(self, txt)

    def sizeHint(self) -> QSize:
        self.ensurePolished()
        m = self.contentsMargins()
        return QSize(self.fontMetrics().horizontalAdvance(self._shown) + m.left() + m.right() + 2,
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(min(self.sizeHint().width(), 40), super().minimumSizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_text()

    def mouseReleaseEvent(self, e):
        if (e.button() == Qt.MouseButton.LeftButton and self._value
                and self.rect().contains(e.position().toPoint())):
            QGuiApplication.clipboard().setText(self._value)
            self._flash()
            self.copied.emit(self._value, self._label)
        super().mouseReleaseEvent(e)

    def _flash(self) -> None:
        self._shown = "✓ Copié"
        m = self.contentsMargins()
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance(self._shown) + m.left() + m.right() + 4)
        self._set_copied(True)
        self._apply_text()
        self._timer.start()

    def _restore(self) -> None:
        self._shown = self._display
        self.setMinimumWidth(0)
        self._set_copied(False)
        self.updateGeometry()
        self._apply_text()

    def _set_copied(self, value: bool) -> None:
        self.setProperty("copied", value)
        self.style().unpolish(self)
        self.style().polish(self)


# ===========================================================================
# Carte patient
# ===========================================================================
def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("fieldLabel")
    return lbl


class PatientCard(QFrame):
    copied = pyqtSignal(str, str)
    done_toggled = pyqtSignal(str, bool)

    def __init__(self, item: WorklistItem, done: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.item = item
        self.setObjectName("card")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self._search = item.search_text()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(3)

        # Ligne 1 : NOM Prénom ............ heure
        r1 = QHBoxLayout()
        r1.setSpacing(2)
        r1.addWidget(self._chip(item.last_name.upper(), label="le nom", role="lastName"), 0)
        r1.addWidget(self._chip(item.first_name, label="le prénom", role="firstName"), 0)
        r1.addStretch(1)
        if item.time_display:
            t = QLabel(item.time_display)
            t.setObjectName("time")
            if item.scheduled_date and item.scheduled_date != datetime.now().strftime("%Y%m%d"):
                t.setText(f"{item.date_display[:5]} {item.time_display}")
            r1.addWidget(t)
        lay.addLayout(r1)

        # Ligne 2 : Sexe · âge · DDN
        r2 = QHBoxLayout()
        r2.setSpacing(4)
        r2.addWidget(_field_label("Sexe"))
        r2.addWidget(self._chip(item.sex, display=item.sex_display or "—", label="le sexe"))
        r2.addSpacing(6)
        r2.addWidget(_field_label("DDN"))
        r2.addWidget(self._chip(item.birth_date_display, label="la date de naissance"))
        if item.age_display:
            age = QLabel(f"({item.age_display})")
            age.setObjectName("meta")
            r2.addWidget(age)
        r2.addStretch(1)
        lay.addLayout(r2)

        # Ligne 3 : ID · Accession
        r3 = QHBoxLayout()
        r3.setSpacing(4)
        r3.addWidget(_field_label("ID"))
        r3.addWidget(self._chip(item.patient_id, label="l'ID patient"), 1)
        r3.addSpacing(6)
        r3.addWidget(_field_label("ACC"))
        r3.addWidget(self._chip(item.accession, label="l'Accession Number"), 1)
        lay.addLayout(r3)

        # Ligne 4 : examen .......... [Fait]
        r4 = QHBoxLayout()
        r4.setSpacing(4)
        r4.addWidget(self._chip(item.exam, display=item.exam or "Examen non précisé",
                                label="l'examen", role="exam"), 1)
        if item.status and item.status.upper() not in ("SCHEDULED",):
            st = QLabel(item.status.capitalize())
            st.setObjectName("statusTag")
            r4.addWidget(st)
        self.done_btn = QToolButton()
        self.done_btn.setObjectName("doneBtn")
        self.done_btn.setCheckable(True)
        self.done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.done_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.done_btn.toggled.connect(self._on_done)
        r4.addWidget(self.done_btn)
        lay.addLayout(r4)

        self._opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity)
        self.set_done(done)

    def _chip(self, value: str, display: str | None = None, label: str = "", role: str = "value") -> CopyChip:
        chip = CopyChip(value, display, label, role, self)
        chip.copied.connect(self.copied)
        return chip

    @property
    def is_done(self) -> bool:
        return self.done_btn.isChecked()

    def matches(self, needle: str) -> bool:
        return not needle or all(part in self._search for part in needle.split())

    def set_done(self, done: bool) -> None:
        self.done_btn.blockSignals(True)
        self.done_btn.setChecked(done)
        self.done_btn.blockSignals(False)
        self._apply_done_style(done)

    def _apply_done_style(self, done: bool) -> None:
        self.done_btn.setText("✓ Fait" if done else "Fait ?")
        self.done_btn.setToolTip("Remettre en attente" if done else "Marquer comme fait (local)")
        self.setProperty("done", done)
        self.style().unpolish(self)
        self.style().polish(self)
        self._opacity.setOpacity(0.45 if done else 1.0)

    def _on_done(self, checked: bool) -> None:
        self._apply_done_style(checked)
        self.done_toggled.emit(self.item.key, checked)

    def _context_menu(self, pos: QPoint) -> None:
        it = self.item
        menu = QMenu(self)
        entries = [
            ("Copier NOM Prénom", it.full_name),
            ("Copier NOM^Prénom (format DICOM)", f"{it.last_name.upper()}^{it.first_name}"),
            ("Copier la fiche complète", "\t".join((it.last_name.upper(), it.first_name, it.patient_id,
                                                     it.birth_date_display, it.sex, it.accession, it.exam))),
        ]
        for text, value in entries:
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, v=value, t=text: self._copy(v, t))
        menu.exec(self.mapToGlobal(pos))

    def _copy(self, value: str, label: str) -> None:
        QGuiApplication.clipboard().setText(value)
        self.copied.emit(value, label)


# ===========================================================================
# Tiroir
# ===========================================================================
class SearchEdit(QLineEdit):
    keyboard_requested = pyqtSignal()
    keyboard_done = pyqtSignal()

    def mousePressEvent(self, e):
        self.keyboard_requested.emit()
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.text():
                self.clear()
            else:
                self.keyboard_done.emit()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.keyboard_done.emit()
            return
        super().keyPressEvent(e)


class HeightGrip(QWidget):
    """Poignée en bas du tiroir pour régler sa hauteur."""
    resized = pyqtSignal(int)

    def __init__(self, target: QWidget):
        super().__init__(target)
        self.setObjectName("grip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(8)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip("Glisser pour ajuster la hauteur")
        self._target = target
        self._start: tuple[int, int] | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._start = (int(e.globalPosition().y()), self._target.height())

    def mouseMoveEvent(self, e):
        if self._start:
            geo = self._target.screen().availableGeometry()
            h = self._start[1] + int(e.globalPosition().y()) - self._start[0]
            h = max(260, min(h, geo.bottom() - self._target.y() + 1))
            self._target.resize(self._target.width(), h)

    def mouseReleaseEvent(self, e):
        if self._start:
            self._start = None
            self.resized.emit(self._target.height())

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(QPen(QColor("#4b5873"), 2, cap=Qt.PenCapStyle.RoundCap))
        cx = self.width() // 2
        p.drawLine(cx - 14, 4, cx + 14, 4)
        p.end()


class Drawer(QWidget):
    collapse_requested = pyqtSignal()
    refresh_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    keyboard_requested = pyqtSignal()
    keyboard_done = pyqtSignal()
    deactivated = pyqtSignal()
    copied = pyqtSignal(str, str)
    done_toggled = pyqtSignal(str, bool)
    hide_done_changed = pyqtSignal(bool)
    auto_hide_changed = pyqtSignal(bool)
    height_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("WorklistPin")
        self.setStyleSheet(STYLE)
        self._cards: list[PatientCard] = []
        self._signature: tuple | None = None
        self._hide_done = False
        self.side = "right"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QFrame()
        root.setObjectName("drawerRoot")
        outer.addWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(10, 8, 10, 0)
        lay.setSpacing(6)

        # --- En-tête
        head = QHBoxLayout()
        head.setSpacing(2)
        self.status_dot = QLabel("●")
        self.status_dot.setFixedWidth(14)
        head.addWidget(self.status_dot)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel("Worklist")
        self.title.setObjectName("title")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)
        self.btn_refresh = self._tool("⟳", "Actualiser maintenant", self.refresh_requested.emit)
        self.btn_settings = self._tool("⚙", "Paramètres", self.settings_requested.emit)
        self.btn_collapse = self._tool("»", "Replier (épingler sur le bord)", self.collapse_requested.emit)
        for b in (self.btn_refresh, self.btn_settings, self.btn_collapse):
            head.addWidget(b)
        lay.addLayout(head)

        # --- Recherche
        self.search = SearchEdit()
        self.search.setPlaceholderText("🔍  Rechercher nom, ID, accession…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        self.search.keyboard_requested.connect(self.keyboard_requested)
        self.search.keyboard_done.connect(self.keyboard_done)
        lay.addWidget(self.search)

        # --- Liste
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        host = QWidget()
        host.setObjectName("listHost")
        self.list_layout = QVBoxLayout(host)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(6)
        self.empty = QLabel("Aucun examen")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.list_layout.addWidget(self.empty)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(host)
        lay.addWidget(self.scroll, 1)

        # --- Pied
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.chk_auto_hide = QCheckBox("Replier après copie")
        self.chk_auto_hide.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_hide.toggled.connect(self.auto_hide_changed)
        self.chk_hide_done = QCheckBox("Masquer faits")
        self.chk_hide_done.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_hide_done.toggled.connect(self._on_hide_done)
        self.footer = QLabel("")
        self.footer.setObjectName("footer")
        foot.addWidget(self.chk_auto_hide)
        foot.addWidget(self.chk_hide_done)
        foot.addStretch(1)
        foot.addWidget(self.footer)
        lay.addLayout(foot)
        self.grip = HeightGrip(self)
        self.grip.resized.connect(self.height_changed)
        lay.addWidget(self.grip)

        self.winId()
        self.set_keyboard_mode(False)

    def _tool(self, text: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(slot)
        return b

    # --- focus ------------------------------------------------------------
    def set_keyboard_mode(self, enabled: bool) -> None:
        """enabled=False : fenêtre non activable (ne vole jamais le focus)."""
        flags = self.windowFlags()
        if enabled:
            flags &= ~Qt.WindowType.WindowDoesNotAcceptFocus
        else:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        if flags != self.windowFlags():
            self.overrideWindowFlags(flags)
            if self.windowHandle():
                self.windowHandle().setFlags(flags)
        win_set_noactivate(self, not enabled)

    def showEvent(self, e):
        super().showEvent(e)
        win_set_noactivate(self, not self.isActiveWindow())

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.deactivated.emit()

    # --- apparence -----------------------------------------------------------
    def set_side(self, side: str) -> None:
        self.side = side
        self.btn_collapse.setText("»" if side == "right" else "«")

    def set_header(self, room: str, modality: str) -> None:
        self.title.setText(room or "Worklist")
        self.title.setToolTip(f"{room} — {modality}")

    def set_status(self, status: str, text: str, tooltip: str = "") -> None:
        self.status_dot.setStyleSheet(f"color: {STATUS_COLORS.get(status, STATUS_COLORS['unknown'])};"
                                      "font-size: 11pt;")
        self.subtitle.setText(text)
        self.subtitle.setToolTip(tooltip)
        self.status_dot.setToolTip(tooltip or text)
        self.btn_refresh.setEnabled(status != "busy")

    def set_options(self, auto_hide: bool, hide_done: bool) -> None:
        for chk, val in ((self.chk_auto_hide, auto_hide), (self.chk_hide_done, hide_done)):
            chk.blockSignals(True)
            chk.setChecked(val)
            chk.blockSignals(False)
        self._hide_done = hide_done

    # --- liste ----------------------------------------------------------------
    def set_items(self, items: list[WorklistItem], done_keys: set[str], empty_text: str) -> None:
        signature = tuple(tuple(i.to_dict().values()) for i in items)
        self.empty.setText(empty_text)
        if signature == self._signature:
            for c in self._cards:
                c.set_done(c.item.key in done_keys)
            self._reorder()
            return
        self._signature = signature
        scroll_pos = self.scroll.verticalScrollBar().value()
        for c in self._cards:
            c.setParent(None)
            c.deleteLater()
        self._cards = []
        for item in items:
            card = PatientCard(item, item.key in done_keys)
            card.copied.connect(self.copied)
            card.done_toggled.connect(self._on_card_done)
            self._cards.append(card)
        self._reorder()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(scroll_pos))

    def _reorder(self) -> None:
        # Les examens "faits" passent en bas, l'ordre horaire est conservé sinon.
        ordered = [c for c in self._cards if not c.is_done] + [c for c in self._cards if c.is_done]
        for idx, card in enumerate(ordered):
            self.list_layout.insertWidget(idx, card)
        self._apply_filter()

    def _on_card_done(self, key: str, done: bool) -> None:
        self.done_toggled.emit(key, done)
        self._reorder()

    def _on_hide_done(self, value: bool) -> None:
        self._hide_done = value
        self.hide_done_changed.emit(value)
        self._apply_filter()

    def _apply_filter(self) -> None:
        needle = strip_accents(self.search.text()).lower().strip()
        visible = 0
        for c in self._cards:
            show = c.matches(needle) and not (self._hide_done and c.is_done)
            c.setVisible(show)
            visible += show
        self.empty.setVisible(visible == 0)
        if self._cards and visible == 0:
            self.empty.setText("Aucun résultat" if needle else "Tous les examens sont faits ✓")
        pending = sum(not c.is_done for c in self._cards)
        done = len(self._cards) - pending
        self.footer.setText(f"{pending} en attente" + (f" · {done} fait(s)" if done else ""))


# ===========================================================================
# Thread réseau
# ===========================================================================
class FetchThread(QThread):
    result = pyqtSignal(bool, object, str)   # ok, items, message d'erreur

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self):
        try:
            self.result.emit(True, fetch_worklist(self.cfg), "")
        except Exception as exc:  # WorklistError ou inattendu
            if exc.__class__.__name__ != "WorklistError":
                log.exception("Erreur de récupération")
            self.result.emit(False, [], str(exc) or exc.__class__.__name__)


# ===========================================================================
# Contrôleur
# ===========================================================================
class Controller(QObject):
    def __init__(self, config: ConfigManager, managed: bool = False):
        super().__init__()
        self.config = config
        self.managed = managed  # True : interface lancée et supervisée par le service Windows
        self.items: list[WorklistItem] = []
        self.done = config.done_keys()
        self.status = "unknown"
        self.last_sync: float | None = None
        self.last_error = ""
        self._threads: set[FetchThread] = set()
        self._busy = False
        self._kb_mode = False
        self._prev_fg = 0
        self._settings_open = False

        cached, fetched_at = config.load_worklist_cache()
        if cached:
            self.items = [WorklistItem.from_dict(d) for d in cached]
            self.last_sync = fetched_at
            self.status = "offline"

        self.tab = PinTab()
        self.drawer = Drawer()
        self._anim: QParallelAnimationGroup | None = None

        self.tab.clicked.connect(self.expand)
        self.tab.moved.connect(self._on_tab_moved)
        self.tab.menu_requested.connect(self._show_menu)
        d = self.drawer
        d.collapse_requested.connect(self.collapse)
        d.refresh_requested.connect(self.refresh)
        d.settings_requested.connect(self.open_settings)
        d.keyboard_requested.connect(self._enter_keyboard_mode)
        d.keyboard_done.connect(lambda: self._leave_keyboard_mode(restore=True))
        d.deactivated.connect(lambda: self._leave_keyboard_mode(restore=False))
        d.copied.connect(self._on_copied)
        d.done_toggled.connect(self._on_done)
        d.hide_done_changed.connect(lambda v: self.config.set("hide_done", v))
        d.auto_hide_changed.connect(lambda v: self.config.set("auto_hide_after_copy", v))
        d.height_changed.connect(lambda h: self.config.set("drawer_height", h))

        self._build_tray()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.topmost_timer = QTimer(self)  # réaffirme le "toujours au-dessus"
        self.topmost_timer.setInterval(4000)
        self.topmost_timer.timeout.connect(self._reassert_topmost)
        self.topmost_timer.start()

        app = QGuiApplication.instance()
        app.screenAdded.connect(lambda _s: self._place_all())
        app.screenRemoved.connect(lambda _s: QTimer.singleShot(300, self._place_all))
        for s in QGuiApplication.screens():
            s.availableGeometryChanged.connect(lambda _g: self._place_all())

        self.apply_settings()
        self._render()
        self.tab.show()
        QTimer.singleShot(200, self.refresh)

    # ------------------------------------------------------------------ tray
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        self.tray.setToolTip("WorklistPin")
        menu = QMenu()
        menu.setStyleSheet(STYLE)
        self._menu_actions = []
        for text, slot in (("Afficher / masquer la worklist", self.toggle),
                           ("Actualiser", self.refresh),
                           ("Paramètres…", self.open_settings),
                           (None, None),
                           ("Quitter (jusqu'à la prochaine session)" if self.managed
                            else "Quitter WorklistPin", self.quit)):
            if text is None:
                menu.addSeparator()
                continue
            act = QAction(text, menu)
            act.triggered.connect(slot)
            menu.addAction(act)
            self._menu_actions.append(act)
        self.tray.setContextMenu(menu)
        self._tray_menu = menu
        self.tray.activated.connect(
            lambda reason: self.toggle() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def _show_menu(self, pos: QPoint) -> None:
        self._tray_menu.exec(pos)

    # ------------------------------------------------------------------ réglages
    def apply_settings(self) -> None:
        c = self.config
        self.tab.set_side(c.get("side"))
        self.tab.set_idle_opacity(float(c.get("idle_opacity")))
        self.drawer.set_side(c.get("side"))
        self.drawer.set_header(c.get("room_name"), c.get("modality"))
        self.drawer.set_options(bool(c.get("auto_hide_after_copy")), bool(c.get("hide_done")))
        interval = int(c.get("refresh_interval") or 0)
        if interval > 0:
            self.timer.start(max(5, interval) * 1000)
        else:
            self.timer.stop()
        self.tray.setToolTip(f"WorklistPin — {c.get('room_name')} ({c.get('modality')})")
        self._place_all()

    def _screen(self):
        name = self.config.get("screen_name")
        for s in QGuiApplication.screens():
            if s.name() == name:
                return s
        return QGuiApplication.primaryScreen()

    def _place_all(self) -> None:
        geo = self._screen().availableGeometry()
        y = int(self.config.get("tab_y"))
        if y < 0:
            y = geo.top() + geo.height() // 3
        y = max(geo.top(), min(y, geo.bottom() - PinTab.H + 1))
        right = self.config.get("side") == "right"
        self.tab.move(geo.right() - PinTab.W + 1 if right else geo.left(), y)
        if self.drawer.isVisible():
            self.drawer.setGeometry(self._drawer_rect())

    def _drawer_rect(self) -> QRect:
        geo = self._screen().availableGeometry()
        w = max(300, min(int(self.config.get("drawer_width")), 520))
        h = max(260, min(int(self.config.get("drawer_height")), geo.height()))
        y = max(geo.top(), min(self.tab.y(), geo.bottom() - h + 1))
        x = geo.right() - w + 1 if self.config.get("side") == "right" else geo.left()
        return QRect(x, y, w, h)

    def _on_tab_moved(self, y: int) -> None:
        self.config.update({"tab_y": y, "screen_name": self.tab.screen().name()})

    # ------------------------------------------------------------------ tiroir
    def toggle(self) -> None:
        if self.drawer.isVisible():
            self.collapse()
        else:
            self.expand()

    def expand(self) -> None:
        if self.drawer.isVisible():
            return
        rect = self._drawer_rect()
        offset = 28 if self.config.get("side") == "right" else -28
        self.drawer.setGeometry(rect.translated(offset, 0))
        self.drawer.setWindowOpacity(0.0)
        self.tab.hide()
        self.drawer.set_keyboard_mode(False)
        self.drawer.show()
        win_keep_topmost(self.drawer)

        group = QParallelAnimationGroup(self)
        a_pos = QPropertyAnimation(self.drawer, b"pos")
        a_pos.setDuration(170)
        a_pos.setStartValue(rect.topLeft() + QPoint(offset, 0))
        a_pos.setEndValue(rect.topLeft())
        a_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        a_op = QPropertyAnimation(self.drawer, b"windowOpacity")
        a_op.setDuration(170)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        group.addAnimation(a_pos)
        group.addAnimation(a_op)
        group.finished.connect(lambda: win_set_noactivate(self.drawer, not self._kb_mode))
        self._anim = group
        group.start()

    def collapse(self) -> None:
        if self._anim:
            self._anim.stop()
        self._leave_keyboard_mode(restore=True)
        self.drawer.hide()
        self.drawer.setWindowOpacity(1.0)
        self._place_all()
        self.tab.show()
        win_keep_topmost(self.tab)

    def _reassert_topmost(self) -> None:
        for w in (self.tab, self.drawer):
            if w.isVisible():
                win_keep_topmost(w)

    # ------------------------------------------------------------------ focus clavier
    def _enter_keyboard_mode(self) -> None:
        if self._kb_mode:
            return
        fg = win_foreground()
        if fg and fg != int(self.drawer.winId()):
            self._prev_fg = fg
        self._kb_mode = True
        self.drawer.set_keyboard_mode(True)
        win_set_foreground(int(self.drawer.winId()))
        self.drawer.activateWindow()
        self.drawer.search.setFocus(Qt.FocusReason.MouseFocusReason)

    def _leave_keyboard_mode(self, restore: bool) -> None:
        if not self._kb_mode:
            return
        self._kb_mode = False
        self.drawer.search.clearFocus()
        self.drawer.set_keyboard_mode(False)
        if restore and self._prev_fg:
            win_set_foreground(self._prev_fg)
        self._prev_fg = 0

    # ------------------------------------------------------------------ actions
    def _on_copied(self, value: str, label: str) -> None:
        log.info("Copié %s", label or "")
        if self._kb_mode:  # on rend la main à la console pour coller directement
            self._leave_keyboard_mode(restore=True)
        if self.drawer.chk_auto_hide.isChecked():
            QTimer.singleShot(450, self.collapse)

    def _on_done(self, key: str, done: bool) -> None:
        self.config.set_done(key, done)
        if done:
            self.done.add(key)
        else:
            self.done.discard(key)
        self._update_tab()

    # ------------------------------------------------------------------ réseau
    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.drawer.set_status("busy", "Synchronisation…")
        thread = FetchThread(self.config.all())
        thread.result.connect(self._on_result)
        thread.finished.connect(lambda t=thread: self._threads.discard(t))
        thread.finished.connect(thread.deleteLater)
        self._threads.add(thread)
        thread.start()

    def _on_result(self, ok: bool, items: list, error: str) -> None:
        self._busy = False
        if ok:
            self.items = items
            self.last_sync = time.time()
            self.status = "online"
            self.last_error = ""
            self.config.save_worklist_cache([i.to_dict() for i in items], self.last_sync)
            log.info("Synchro OK : %d examen(s)", len(items))
        else:
            self.last_error = error
            self.status = "offline" if self.items else "error"
            log.warning("Synchro échouée : %s", error)
        self._render()

    # ------------------------------------------------------------------ rendu
    def _update_tab(self) -> None:
        pending = sum(1 for i in self.items if i.key not in self.done)
        self.tab.set_state(pending, self.status)
        self.tray.setIcon(make_app_icon(STATUS_COLORS.get(self.status, STATUS_COLORS["unknown"])))

    def _render(self) -> None:
        sync = datetime.fromtimestamp(self.last_sync).strftime("%H:%M") if self.last_sync else None
        src = {"dicom": "DICOM MWL", "rest": "API REST", "demo": "Démo"}.get(self.config.get("source"), "")
        mod = self.config.get("modality")
        if self.status == "online":
            text, tip = f"En ligne · synchro {sync} · {src} {mod}", ""
        elif self.status == "offline":
            text = f"Hors-ligne · cache de {sync}" if sync else "Hors-ligne"
            tip = self.last_error or "Liste issue du cache local, en attente du serveur."
        elif self.status == "error":
            text, tip = "Serveur injoignable", self.last_error
        else:
            text, tip = "En attente de synchronisation…", ""
        if self.status == "error":
            empty = f"⚠ {self.last_error}\n\nVérifiez les paramètres (⚙)."
        elif self.status == "unknown":
            empty = "Chargement…"
        else:
            empty = "Aucun examen planifié"
        self.drawer.set_status(self.status, text, tip)
        self.drawer.set_items(self.items, self.done, empty)
        self._update_tab()

    # ------------------------------------------------------------------ paramètres
    def open_settings(self) -> None:
        if self._settings_open:
            return
        from ui_settings import SettingsDialog

        self._leave_keyboard_mode(restore=False)
        self._settings_open = True
        try:
            dlg = SettingsDialog(self.config.all(), managed=self.managed)
            dlg.setWindowIcon(make_app_icon())
            win_set_foreground(int(dlg.winId()))
            accepted = dlg.exec()
            if dlg.service_installed:
                # Le service gère désormais le lancement : on retire l'entrée « Run »
                # de l'utilisateur pour éviter un double lancement.
                set_start_with_windows(False)
                self.config.set("start_with_windows", False)
            if dlg.service_installed and not self.managed:
                # Cette instance manuelle laisse la place à celle lancée par le service.
                QTimer.singleShot(0, self.quit)
                return
            if accepted:
                values = dlg.values()
                values["configured"] = True
                old_startup = bool(self.config.get("start_with_windows"))
                if dlg.service_present:
                    values["start_with_windows"] = False
                elif values.get("start_with_windows") != old_startup or values.get("start_with_windows"):
                    ok, msg = set_start_with_windows(bool(values.get("start_with_windows")))
                    if not ok:
                        QMessageBox.warning(None, "WorklistPin", msg)
                        values["start_with_windows"] = old_startup
                source_changed = any(values.get(k) != self.config.get(k) for k in values
                                     if k.startswith(("dicom_", "rest_", "source", "modality",
                                                      "station_ae", "date_scope", "fallback")))
                self.config.update(values)
                self.apply_settings()
                if source_changed:
                    self.items, self.status, self.last_sync = [], "unknown", None
                    self.drawer._signature = None
                self._render()
                self.refresh()
        finally:
            self._settings_open = False

    def quit(self) -> None:
        self.timer.stop()
        self.tray.hide()
        for t in list(self._threads):
            t.wait(3000)
        QApplication.instance().quit()
