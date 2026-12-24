"""
ui_drawer.py — Interface principale de WorklistPin.

  PinTab        : onglet replié collé au bord de l'écran (WL (n)), déplaçable.
  Drawer        : tiroir déplié, liste seule Patient | ID | ✓ (statut en couleur sous le nom) :
                  clic sur la ligne = copie le nom (et passe « En cours »),
                  ID = copie l'ID patient, ✓ = examen fait / remis en attente.
  Controller    : relie config, client worklist (QThread), tiroir, onglet, tray.

Anti-vol de focus : les deux fenêtres sont « non activables » (WS_EX_NOACTIVATE).
Un clic copie la valeur sans retirer le focus clavier de la console
d'acquisition. Seul un clic dans la barre de recherche rend temporairement la
fenêtre activable ; Entrée / Échap / une copie rendent alors le focus à la
fenêtre qui l'avait avant.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from PyQt6.QtCore import (QEasingCurve, QEvent, QObject, QParallelAnimationGroup,
                          QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QThread, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import (QAction, QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter,
                         QPainterPath, QPen, QPixmap)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog, QFrame,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                             QMessageBox, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate,
                             QSystemTrayIcon, QTableWidget, QTableWidgetItem, QToolButton,
                             QVBoxLayout, QWidget)

from config_manager import ConfigManager, set_start_with_windows
from winutil import win_foreground, win_keep_topmost, win_set_foreground, win_set_noactivate
from theme import (ACCENT, AMBRE, BORD, DOUX, FOND, LIGNE, PANNEAU, ROUGE, SURFACE, TEXTE, VERT,
                   icone, icone_bouton)
from worklist_client import WorklistItem, fetch_worklist, strip_accents

log = logging.getLogger("WorklistPin")

MIN_DRAWER_HEIGHT = 480

STATUS_COLORS = {
    "online": VERT,
    "offline": AMBRE,
    "error": ROUGE,
    "busy": ACCENT,
    "unknown": DOUX,
}

# ===========================================================================
# Style
# ===========================================================================
STYLE = f"""
* {{ font-family: 'Segoe UI', 'Inter'; font-size: 13px; }}
QWidget {{ color: {TEXTE}; }}
QLabel {{ background: transparent; }}
#drawerRoot {{ background: {FOND}; border: 1px solid {LIGNE}; border-radius: 10px; }}
#entete {{ background: {PANNEAU}; border: none; border-bottom: 1px solid {LIGNE};
          border-top-left-radius: 10px; border-top-right-radius: 10px; }}
#pied {{ background: {PANNEAU}; border: none; border-top: 1px solid {LIGNE};
        border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }}
#corps {{ background: transparent; }}
#title {{ font-size: 16px; font-weight: 600; }}
#subtitle {{ font-size: 12px; font-weight: 600; color: {DOUX}; }}
QToolButton#iconBtn {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 5px; }}
QToolButton#iconBtn:hover {{ background: #1a242d; border-color: {BORD}; }}
QToolButton#iconBtn:pressed {{ background: #263440; }}
QLineEdit {{ background: {FOND}; color: {TEXTE}; border: 1px solid {BORD}; border-radius: 6px;
            padding: 8px 10px; selection-background-color: #1f6f86; }}
QLineEdit:hover {{ border-color: #4d6070; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QScrollArea, #listHost {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORD}; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: #4d6070; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

QTableWidget {{ background: {SURFACE}; color: {TEXTE}; border: 1px solid {LIGNE}; border-radius: 8px;
    outline: 0; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: {SURFACE}; color: {DOUX}; border: none; border-bottom: 1px solid {BORD};
    padding: 9px 12px; font-size: 12px; font-weight: 600; }}
#section {{ background: {SURFACE}; border: 1px solid {LIGNE}; border-radius: 8px; }}
#fond {{ background: transparent; }}

QPushButton {{ background: #1e2932; color: {TEXTE}; border: 1px solid {BORD}; border-radius: 6px;
    padding: 6px 9px; font-weight: 600; }}
QPushButton:hover {{ background: #263440; border-color: #4d6070; }}
QPushButton:disabled {{ color: #64727e; background: #182129; border-color: {LIGNE}; }}
QPushButton#valider {{ background: {ACCENT}; color: #06222b; border: 1px solid {ACCENT}; padding: 6px 9px; }}
QPushButton#valider:hover {{ background: #74d3ec; }}
QPushButton#valider:disabled {{ background: #1f3a44; color: #6d8792; border-color: #1f3a44; }}
#empty {{ color: {DOUX}; padding: 28px 16px; font-size: 14px; }}
#footer {{ color: {DOUX}; font-size: 12px; font-weight: 600; }}
#copyInfo {{ color: {DOUX}; font-size: 12px; }}
#grip {{ background: transparent; }}
#grip:hover {{ background: #1a242d; border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }}
QMenu {{ background: #1a242d; color: {TEXTE}; border: 1px solid {BORD}; padding: 4px; }}
QMenu::item {{ padding: 7px 20px; border-radius: 4px; }}
QMenu::item:selected {{ background: #1d4654; }}
QMenu::separator {{ height: 1px; background: {BORD}; margin: 4px 8px; }}
QToolTip {{ background: #1a242d; color: {TEXTE}; border: 1px solid {BORD}; padding: 6px; }}
"""

class Interrupteur(QCheckBox):
    """Case à cocher en forme d'interrupteur (style WORKLIST), avec son libellé."""

    def __init__(self, texte: str, parent: QWidget | None = None):
        super().__init__(texte, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        f = QFont(self.font())
        f.setPixelSize(12)
        return QSize(34 + 8 + QFontMetrics(f).horizontalAdvance(self.text()) + 2, 22)

    def hitButton(self, _pos) -> bool:
        return True

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        y = (self.height() - 18) / 2
        p.setPen(QPen(QColor(ACCENT if on else "#5a6b79"), 1.2))
        p.setBrush(QColor(ACCENT if on else "#22303a"))
        p.drawRoundedRect(QRectF(0.5, y, 33, 18), 9, 9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#06222b" if on else "#b4c1cc"))
        p.drawEllipse(QRectF(19 if on else 4, y + 3, 12, 12))
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(TEXTE if (on or self.underMouse()) else DOUX))
        p.drawText(QRectF(42, 0, self.width() - 42, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


def make_app_icon(color: str = ACCENT, size: int = 64) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(PANNEAU))
    p.setPen(QPen(QColor(BORD), size * 0.03))
    p.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.2, size * 0.2)
    p.setPen(QPen(QColor(TEXTE), size * 0.07, cap=Qt.PenCapStyle.RoundCap))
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

    W, H = 34, 142

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Worklist — clic : ouvrir · glisser : déplacer · clic droit : menu")
        self.count = 0
        self.urgent = 0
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

    def set_state(self, count: int, status: str, urgent: int = 0) -> None:
        self.count, self.status, self.urgent = count, status, urgent
        self.setToolTip("Worklist — clic : ouvrir · glisser : déplacer · clic droit : menu"
                        + (f"\n{urgent} urgence(s) en attente" if urgent else ""))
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
        right = self.side == "right"
        rect = QRectF(0.5, 0.5, w + 12, h - 1) if right else QRectF(-12, 0.5, w + 11.5, h - 1)
        path = QPainterPath()
        path.addRoundedRect(rect, 11, 11)
        p.setPen(QPen(QColor("#4d6070" if self._hover else BORD), 1))
        p.setBrush(QColor("#1a242d" if self._hover else PANNEAU))
        p.drawPath(path)
        # liseré d'accent côté intérieur
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT))
        p.fillRect(QRectF(0.5 if right else w - 3.5, 0.5, 3, h - 1), QColor(ACCENT))
        cx = w / 2 + (1.5 if right else -1.5)
        # pastille de statut
        p.setBrush(QColor(STATUS_COLORS.get(self.status, STATUS_COLORS["unknown"])))
        p.drawEllipse(QRectF(cx - 4.5, 11, 9, 9))
        # nombre d'examens en attente (style compteur du menu WORKLIST)
        bf = QFont("Segoe UI")
        bf.setPixelSize(17 if self.count < 100 else 13)
        bf.setWeight(QFont.Weight.DemiBold)
        p.setFont(bf)
        p.setPen(QColor(ROUGE if self.urgent else ACCENT if self.count else DOUX))
        p.drawText(QRectF(0, 26, w, 26), Qt.AlignmentFlag.AlignCenter, str(self.count))
        # texte vertical
        p.save()
        p.translate(cx, 84)
        p.rotate(-90 if right else 90)
        f = QFont("Segoe UI")
        f.setPixelSize(11)
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        p.setFont(f)
        p.setPen(QColor(TEXTE if self._hover else "#c4d0da"))
        p.drawText(QRectF(-38, -9, 76, 18), Qt.AlignmentFlag.AlignCenter, "WORKLIST")
        p.restore()
        # chevron
        chevron = icone("gauche" if right else "droite", TEXTE if self._hover else DOUX, 14)
        p.drawPixmap(int(cx - 7), h - 19, chevron)
        p.end()


# ===========================================================================
# Champ copiable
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
            h = max(MIN_DRAWER_HEIGHT, min(h, geo.bottom() - self._target.y() + 1))
            self._target.resize(self._target.width(), h)

    def mouseReleaseEvent(self, e):
        if self._start:
            self._start = None
            self.resized.emit(self._target.height())

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(QPen(QColor(BORD), 2, cap=Qt.PenCapStyle.RoundCap))
        cx = self.width() // 2
        p.drawLine(cx - 16, 5, cx + 16, 5)
        p.end()


class StatusDot(QWidget):
    """Pastille de statut pleine (style WORKLIST)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._color = QColor(STATUS_COLORS["unknown"])

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(QRectF(0.5, 0.5, 9, 9))
        p.end()


ATTENTE = "#b4c1cc"


def item_status(item: WorklistItem, done: set[str], progress: set[str]) -> tuple[str, str]:
    """(libellé, couleur) du statut affiché, comme dans WORKLIST."""
    if item.key in done:
        return "Fait", VERT
    if item.key in progress:
        return ("En cours, urgent" if item.urgent else "En cours"), AMBRE
    return ("Urgent", ROUGE) if item.urgent else ("En attente", ATTENTE)


class PatientRows(QStyledItemDelegate):
    """Lignes de la liste : nom et détail, urgence signalée à gauche, statut en couleur."""

    def paint(self, p, option, index):
        r = option.rect
        p.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.fillRect(r, QColor("#1a3640" if selected else "#17212a" if hover else SURFACE))
        p.fillRect(r.left(), r.bottom(), r.width(), 1, QColor(LIGNE))
        data = index.data(Qt.ItemDataRole.UserRole) or {}
        police = QFont(option.font)
        if index.column() == 0:
            if data.get("urgent"):
                p.fillRect(r.left(), r.top(), 4, r.height() - 1, QColor(ROUGE))
            zone = r.adjusted(16, 0, -6, 0)
            haut = r.center().y() - 19
            police.setPixelSize(15)
            police.setWeight(QFont.Weight.DemiBold)
            p.setFont(police)
            couleur = AMBRE if data.get("homonym") else (DOUX if data.get("done") else TEXTE)
            p.setPen(QColor(couleur))
            nom = ("⚠ " if data.get("homonym") else "") + data.get("name", "")
            p.drawText(zone.left(), haut, zone.width(), 21, Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(nom, Qt.TextElideMode.ElideRight, zone.width()))
            # 2e ligne : statut en couleur, puis heure · âge · examen
            police.setPixelSize(12)
            police.setWeight(QFont.Weight.DemiBold)
            p.setFont(police)
            statut = data.get("status", "")
            p.setPen(QColor(data.get("color", ATTENTE)))
            p.drawText(zone.left(), haut + 21, zone.width(), 18, Qt.AlignmentFlag.AlignVCenter, statut)
            decale = p.fontMetrics().horizontalAdvance(statut)
            police.setWeight(QFont.Weight.Normal)
            p.setFont(police)
            p.setPen(QColor(DOUX))
            reste = zone.width() - decale
            if reste > 20 and data.get("detail"):
                p.drawText(zone.left() + decale, haut + 21, reste, 18, Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(" · " + data["detail"], Qt.TextElideMode.ElideRight,
                                                      reste))
        else:
            # petit bouton dessiné : ID (copie) ou ✓ (fait)
            box = QRect(r.center().x() - 17, r.center().y() - 15, 34, 30)
            actif = bool(data.get("on"))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QColor(VERT if actif else BORD))
            p.setBrush(QColor("#1d3b2a" if actif else "#1c2730"))
            p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
            police.setPixelSize(13 if index.column() == 1 else 15)
            police.setWeight(QFont.Weight.DemiBold)
            p.setFont(police)
            p.setPen(QColor(VERT if actif else TEXTE))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, data.get("text", ""))
        p.restore()


class Drawer(QWidget):
    collapse_requested = pyqtSignal()
    refresh_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    keyboard_requested = pyqtSignal()
    keyboard_done = pyqtSignal()
    deactivated = pyqtSignal()
    copied = pyqtSignal(str, str)
    done_toggled = pyqtSignal(str, bool)
    progress_changed = pyqtSignal(str, bool)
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
        self.items: list[WorklistItem] = []
        self.done: set[str] = set()
        self.progress: set[str] = set()
        self._homonyms: dict[str, list[WorklistItem]] = {}
        self._row_keys: list[str] = []
        self._selected_key: str | None = None
        self._confirmed_key: str | None = None   # homonyme déjà vérifié pour cette sélection
        self._hide_done = False
        self._name_format = "{nom} {prenom}"
        self._empty_text = "Aucun examen"
        self.side = "right"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QFrame()
        root.setObjectName("drawerRoot")
        outer.addWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)

        # --- En-tête
        header = QFrame()
        header.setObjectName("entete")
        head = QHBoxLayout(header)
        head.setContentsMargins(16, 10, 8, 10)
        head.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title = QLabel("Worklist")
        self.title.setObjectName("title")
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_dot = StatusDot()
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        status_row.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.subtitle, 1)
        titles.addWidget(self.title)
        titles.addLayout(status_row)
        head.addLayout(titles, 1)
        self.btn_refresh = self._tool("actualiser", "Actualiser maintenant", self.refresh_requested.emit)
        self.btn_settings = self._tool("reglages", "Paramètres", self.settings_requested.emit)
        self.btn_collapse = self._tool("droite", "Replier (épingler sur le bord)",
                                       self.collapse_requested.emit)
        for btn in (self.btn_refresh, self.btn_settings, self.btn_collapse):
            head.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(header)

        body = QWidget()
        body.setObjectName("corps")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(12, 12, 12, 8)
        body_lay.setSpacing(10)

        # --- Recherche
        self.search = SearchEdit()
        self.search.setPlaceholderText("Rechercher un nom, un ID, un examen")
        self.search.addAction(QIcon(icone("loupe", DOUX, 16)), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._rebuild())
        self.search.keyboard_requested.connect(self.keyboard_requested)
        self.search.keyboard_done.connect(self.keyboard_done)
        body_lay.addWidget(self.search)

        # --- Liste (Patient | Statut)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Patient", "ID", "Fait"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.setItemDelegate(PatientRows(self.table))
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setMouseTracking(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        cols = self.table.horizontalHeader()
        cols.setHighlightSections(False)
        cols.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cols.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 46), (2, 46)):
            cols.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
            self.table.horizontalHeaderItem(col).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setMinimumHeight(40 + 3 * 56)  # en-tête + 3 lignes toujours visibles
        # clic sur la ligne = copie le nom (+ En cours) ; ID = copie l'ID ; ✓ = fait
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.empty = QLabel("Aucun examen")
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        body_lay.addWidget(self.table, 1)
        body_lay.addWidget(self.empty, 1)

        self.message = QLabel("")
        self.message.setObjectName("copyInfo")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        body_lay.addWidget(self.message)
        lay.addWidget(body, 1)

        # --- Pied
        foot_bar = QFrame()
        foot_bar.setObjectName("pied")
        foot_lay = QVBoxLayout(foot_bar)
        foot_lay.setContentsMargins(14, 8, 14, 0)
        foot_lay.setSpacing(6)
        foot = QHBoxLayout()
        foot.setSpacing(14)
        self.chk_auto_hide = Interrupteur("Replier après copie")
        self.chk_auto_hide.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_hide.toggled.connect(self.auto_hide_changed)
        self.chk_hide_done = Interrupteur("Masquer faits")
        self.chk_hide_done.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_hide_done.toggled.connect(self._on_hide_done)
        foot.addWidget(self.chk_auto_hide)
        foot.addWidget(self.chk_hide_done)
        foot.addStretch(1)
        foot_lay.addLayout(foot)
        self.footer = QLabel("")
        self.footer.setObjectName("footer")
        foot_lay.addWidget(self.footer)
        self.grip = HeightGrip(self)
        self.grip.resized.connect(self.height_changed)
        foot_lay.addWidget(self.grip)
        lay.addWidget(foot_bar)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.setInterval(8000)
        self._message_timer.timeout.connect(lambda: self.message.setText(""))

        self.winId()
        self.set_keyboard_mode(False)

    def _tool(self, icon_name: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setObjectName("iconBtn")
        b.setIcon(icone_bouton(icon_name))
        b.setIconSize(QSize(20, 20))
        b.setAutoRaise(True)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _button(text: str, slot, name: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(name)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda *_: slot())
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
        self.btn_collapse.setIcon(icone_bouton("droite" if side == "right" else "gauche"))

    def set_header(self, room: str, modality: str) -> None:
        self.title.setText(room or "Worklist")
        self.title.setToolTip(f"{room} — {modality}")

    def set_name_format(self, fmt: str) -> None:
        self._name_format = fmt or "{nom} {prenom}"

    def set_status(self, status: str, text: str, tooltip: str = "") -> None:
        color = STATUS_COLORS.get(status, STATUS_COLORS["unknown"])
        self.status_dot.set_color(color)
        # comme WORKLIST : l'état de connexion est écrit dans sa couleur
        self.subtitle.setStyleSheet(f"color: {color if status != 'unknown' else DOUX};")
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
        self._rebuild()

    # --- données ----------------------------------------------------------------
    def set_items(self, items: list[WorklistItem], done: set[str], progress: set[str],
                  empty_text: str) -> None:
        self.items, self.done, self.progress = list(items), set(done), set(progress)
        self._empty_text = empty_text
        # Homonymes : même nom + prénom (sans accents ni casse), autre identifiant, non faits
        pending = [i for i in self.items if i.key not in self.done]
        self._homonyms = {
            i.key: [o for o in pending if o.identity == i.identity and o.patient_id != i.patient_id]
            for i in self.items if i.identity
        }
        self._homonyms = {k: v for k, v in self._homonyms.items() if v}
        self._rebuild()

    def _item(self, key: str | None) -> WorklistItem | None:
        return next((i for i in self.items if i.key == key), None) if key else None

    def _ordered(self) -> list[WorklistItem]:
        # en attente d'abord (urgences en tête, ordre horaire conservé), faits en bas
        return sorted(self.items, key=lambda i: (i.key in self.done, not i.urgent))

    def _rebuild(self) -> None:
        needle = strip_accents(self.search.text()).lower().strip()
        rows = [i for i in self._ordered()
                if (not needle or all(part in i.search_text() for part in needle.split()))
                and not (self._hide_done and i.key in self.done)]
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        self._row_keys = []
        selected_row = -1
        for r, it in enumerate(rows):
            status, color = item_status(it, self.done, self.progress)
            done = it.key in self.done
            detail = " · ".join(x for x in (it.time_display, it.age_display, it.exam) if x)
            name_cell = QTableWidgetItem(it.full_name)
            name_cell.setData(Qt.ItemDataRole.UserRole, {
                "name": it.full_name, "detail": detail or f"ID {it.patient_id}",
                "urgent": it.urgent and not done, "homonym": it.key in self._homonyms and not done,
                "done": done, "status": status, "color": color})
            if it.key in self._homonyms and not done:
                name_cell.setToolTip("Homonyme : vérifiez l'ID et la date de naissance")
            id_cell = QTableWidgetItem("ID")
            id_cell.setData(Qt.ItemDataRole.UserRole, {"text": "ID"})
            id_cell.setToolTip(f"Copier l'ID patient ({it.patient_id})")
            done_cell = QTableWidgetItem("✓")
            done_cell.setData(Qt.ItemDataRole.UserRole, {"text": "✓", "on": done})
            done_cell.setToolTip("Remettre en attente" if done else "Marquer comme fait")
            name_cell.setToolTip((name_cell.toolTip() + "\n" if name_cell.toolTip() else "")
                                 + f"ID {it.patient_id} · né(e) le {it.birth_date_display or '—'}"
                                 + (f" · ACC {it.accession}" if it.accession else "")
                                 + "\nClic : copier le nom" + ("" if done else " et passer « En cours »"))
            for c, cell in enumerate((name_cell, id_cell, done_cell)):
                self.table.setItem(r, c, cell)
            self._row_keys.append(it.key)
            if it.key == self._selected_key:
                selected_row = r
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        else:
            self.table.clearSelection()
            if self._selected_key and not self._item(self._selected_key):
                self._selected_key = None  # l'examen a disparu de la liste
        self.table.blockSignals(False)
        has_rows = bool(rows)
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
        if not has_rows:
            self.empty.setText("Aucun résultat" if needle and self.items else
                               "Tous les examens sont faits ✓" if self.items else self._empty_text)
        pending = sum(i.key not in self.done for i in self.items)
        urgent = sum(i.urgent and i.key not in self.done for i in self.items)
        done = len(self.items) - pending
        parts = [f"{pending} en attente"]
        if urgent:
            parts.append(f"{urgent} urgence(s)")
        if done:
            parts.append(f"{done} fait(s)")
        self.footer.setText(" · ".join(parts))

    def select_key(self, key: str) -> None:
        """Sélectionne un examen (clic sur une notification)."""
        if not self._item(key):
            return
        if self.search.text():
            self.search.clear()
        self._selected_key = key
        self._confirmed_key = None
        self._rebuild()
        if key in self._row_keys:
            self.table.scrollToItem(self.table.item(self._row_keys.index(key), 0))

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if not 0 <= row < len(self._row_keys):
            return
        key = self._row_keys[row]
        if key != self._selected_key:
            self._confirmed_key = None
        self._selected_key = key
        if col == 1:
            self.copy_id()
        elif col == 2:
            self.toggle_done()
        elif key in self.done:
            self.copy_name()
        else:
            self.copy_and_start()

    def _on_hide_done(self, value: bool) -> None:
        self._hide_done = value
        self.hide_done_changed.emit(value)
        self._rebuild()

    # --- copie ------------------------------------------------------------------
    def _check_identity(self) -> bool:
        """Homonyme : comparaison obligatoire avant la première copie de ce patient."""
        it = self._item(self._selected_key)
        others = self._homonyms.get(it.key) if it else None
        if not others or self._confirmed_key == it.key:
            return True
        from ui_alerts import HomonymDialog

        previous = win_foreground()
        dlg = HomonymDialog(it, others)
        keep_front = QTimer(dlg)  # reste devant le tiroir et la console
        keep_front.timeout.connect(lambda: dlg.isVisible() and win_keep_topmost(dlg))
        keep_front.start(1000)
        win_set_foreground(int(dlg.winId()))
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        keep_front.stop()
        dlg.deleteLater()
        if previous and previous != int(self.winId()):
            win_set_foreground(previous)  # la console retrouve le clavier pour coller
        if ok:
            self._confirmed_key = it.key
        return ok

    def _formatted_name(self, it: WorklistItem) -> str:
        try:
            text = self._name_format.format(nom=it.last_name.upper(), prenom=it.first_name)
        except (KeyError, IndexError, ValueError):
            text = it.full_name
        return " ".join(text.split()) if "^" not in text else text.strip("^ ")

    def _copy(self, value: str, label: str) -> bool:
        if not value or not self._check_identity():
            return False
        QGuiApplication.clipboard().setText(value)
        self._after_copy(value, label)
        return True

    def _after_copy(self, value: str, label: str) -> None:
        it = self._item(self._selected_key)
        extra = f"  (ID {it.patient_id}, né(e) le {it.birth_date_display})" if it else ""
        self.message.setText(f"Copié : {' '.join(value.split())}{extra}")
        self.message.setToolTip(value)
        self._message_timer.start()
        self.copied.emit(value, label)

    def copy_name(self) -> None:
        it = self._item(self._selected_key)
        if it:
            self._copy(self._formatted_name(it), "le nom")

    def copy_id(self) -> None:
        it = self._item(self._selected_key)
        if it:
            self._copy(it.patient_id, "l'ID patient")

    def copy_and_start(self) -> None:
        it = self._item(self._selected_key)
        if not it or it.key in self.done:
            return
        if self._copy(self._formatted_name(it), "le nom") and it.key not in self.progress:
            self.progress.add(it.key)
            self.progress_changed.emit(it.key, True)
            self._rebuild()

    def toggle_done(self) -> None:
        it = self._item(self._selected_key)
        if not it:
            return
        done = it.key not in self.done
        if done:
            self.done.add(it.key)
            self.progress.discard(it.key)
        else:
            self.done.discard(it.key)
        self.done_toggled.emit(it.key, done)
        self.set_items(self.items, self.done, self.progress, self._empty_text)

    def _context_menu(self, pos: QPoint) -> None:
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        it = self._item(self._selected_key)
        if not it:
            return
        menu = QMenu(self)
        entries = [
            ("Copier le nom", self._formatted_name(it)),
            ("Copier NOM^Prénom (format DICOM)", f"{it.last_name.upper()}^{it.first_name}"),
            ("Copier la fiche complète", "\t".join((it.last_name.upper(), it.first_name, it.patient_id,
                                                     it.birth_date_display, it.sex, it.accession, it.exam))),
        ]
        for text, value in entries:
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, v=value, t=text: self._copy(v, t))
        menu.exec(self.table.viewport().mapToGlobal(pos))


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
        self.progress = config.progress_keys()
        self._known_keys: set[str] | None = None  # examens déjà vus (alerte « nouveau patient »)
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
        from ui_alerts import Toast
        self.toast = Toast()
        self.toast.clicked.connect(self._open_on)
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
        d.progress_changed.connect(self._on_progress)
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
        self.drawer.set_name_format(str(c.get("name_format") or "{nom} {prenom}"))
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
        h = max(min(MIN_DRAWER_HEIGHT, geo.height()), min(int(self.config.get("drawer_height")), geo.height()))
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
            if key in self.progress:  # « Fait » remplace « En cours »
                self.progress.discard(key)
                self.config.set_progress(key, False)
        else:
            self.done.discard(key)
        self._update_tab()

    def _on_progress(self, key: str, active: bool) -> None:
        self.config.set_progress(key, active)
        (self.progress.add if active else self.progress.discard)(key)

    def _open_on(self, key: str) -> None:
        """Clic sur une notification : ouvre la liste sur l'examen."""
        self.expand()
        self.drawer.select_key(key)

    # ------------------------------------------------------------------ alertes
    def _check_new(self, items: list[WorklistItem]) -> None:
        keys = {i.key for i in items}
        known, self._known_keys = self._known_keys, keys
        if known is None:
            return  # première lecture : rien n'est « nouveau »
        new = [i for i in items if i.key not in known and i.key not in self.done]
        if not new:
            return
        urgent = any(i.urgent for i in new)
        log.info("Nouveau(x) patient(s) : %d%s", len(new), " dont urgence" if urgent else "")
        c = self.config
        if c.get("notify_new"):
            self.toast.notify(new, int(c.get("notify_duration") or 10),
                              self._screen().availableGeometry(), c.get("side"))
        if c.get("sound_enabled"):
            import sounds
            sounds.play("urgent" if urgent else "normal",
                        int(c.get("urgent_repeats") or 1) if urgent else 1)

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
            self._check_new(items)
        else:
            self.last_error = error
            self.status = "offline" if self.items else "error"
            log.warning("Synchro échouée : %s", error)
        self._render()

    # ------------------------------------------------------------------ rendu
    def _update_tab(self) -> None:
        pending = sum(1 for i in self.items if i.key not in self.done)
        urgent = sum(1 for i in self.items if i.urgent and i.key not in self.done)
        self.tab.set_state(pending, self.status, urgent)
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
        self.drawer.set_items(self.items, self.done, self.progress, empty)
        self._update_tab()

    # ------------------------------------------------------------------ paramètres
    def open_settings(self) -> None:
        if self._settings_open:
            return
        from ui_settings import SettingsDialog

        self._leave_keyboard_mode(restore=False)
        stored = str(self.config.get("settings_password") or "")
        if stored:  # configuration protégée : mot de passe obligatoire
            from ui_settings import UnlockDialog
            self._settings_open = True
            try:
                lock = UnlockDialog(stored)
                lock.setWindowIcon(make_app_icon())
                win_set_foreground(int(lock.winId()))
                if not lock.exec():
                    return
            finally:
                self._settings_open = False
        self._settings_open = True
        # Le tiroir et l'onglet se remettent au premier plan toutes les 4 s : sans cette
        # pause ils passeraient devant la configuration (qui les chevauche souvent).
        self.topmost_timer.stop()
        if self.drawer.isVisible():
            self.collapse()
        keep_front = QTimer(self)
        try:
            dlg = SettingsDialog(self.config.all(), managed=self.managed)
            dlg.setWindowIcon(make_app_icon())
            win_set_foreground(int(dlg.winId()))
            # La console d'acquisition peut elle aussi être « toujours au-dessus » :
            # la configuration réaffirme sa place devant elle tant qu'elle est ouverte.
            keep_front.setInterval(1000)
            keep_front.timeout.connect(lambda: dlg.isVisible() and win_keep_topmost(dlg))
            keep_front.start()
            accepted = dlg.exec()
            keep_front.stop()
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
                    self._known_keys = None  # nouvelle source : pas d'alerte pour toute la liste
                self._render()
                self.refresh()
        finally:
            keep_front.stop()
            keep_front.deleteLater()
            self._settings_open = False
            self.topmost_timer.start()

    def quit(self) -> None:
        self.timer.stop()
        self.toast.hide()
        self.tray.hide()
        for t in list(self._threads):
            t.wait(3000)
        QApplication.instance().quit()
