"""
theme.py — Style commun (repris de l'application WORKLIST) : couleurs, icônes, contrôles.
"""
from __future__ import annotations

from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QSpinBox, QStyle, QStyledItemDelegate,
                             QWidget)

ACCENT, TEXTE, DOUX, LIGNE = "#4cc2e0", "#e9eff4", "#93a4b3", "#27333e"
VERT, AMBRE, ROUGE = "#5fd08a", "#f0b849", "#ff7b7b"
FOND, PANNEAU, SURFACE, BORD = "#0f151b", "#141c23", "#161f27", "#364552"

# Feuille de style des fenêtres classiques (configuration, boîtes de dialogue)
STYLE = f"""
* {{ font-family: 'Segoe UI', 'Inter'; font-size: 14px; }}
QDialog, #racine {{ background: {FOND}; }}
QWidget {{ color: {TEXTE}; }}
QLabel {{ background: transparent; color: {TEXTE}; }}
QCheckBox {{ color: {TEXTE}; }}
QToolTip {{ background: #1a242d; color: {TEXTE}; border: 1px solid {BORD}; padding: 6px; }}
#entete {{ background: {PANNEAU}; border-bottom: 1px solid {LIGNE}; }}
#pied {{ background: {PANNEAU}; border-top: 1px solid {LIGNE}; }}
#produit {{ font-size: 18px; font-weight: 600; }}
#page_titre {{ font-size: 22px; font-weight: 600; }}
#section_titre {{ font-size: 15px; font-weight: 600; }}
#doux {{ color: {DOUX}; font-size: 13px; }}
#etiquette {{ font-size: 14px; font-weight: 600; }}
#grand {{ font-size: 21px; font-weight: 600; }}
#section {{ background: {SURFACE}; border: 1px solid {LIGNE}; border-radius: 8px; }}
#trait {{ background: {LIGNE}; border: none; }}
#navigation {{ background: #121920; border: none; border-right: 1px solid {LIGNE}; padding: 12px 0; outline: 0; }}
QLineEdit, QComboBox {{ background: {FOND}; color: {TEXTE}; border: 1px solid {BORD};
    border-radius: 6px; padding: 9px 11px; min-height: 20px; selection-background-color: #1f6f86; }}
QLineEdit:hover, QComboBox:hover {{ border-color: #4d6070; }}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: #64727e; background: #121920; }}
QComboBox::drop-down {{ border: none; width: 34px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{ background: #1a242d; color: {TEXTE}; border: 1px solid {BORD}; padding: 4px;
    selection-background-color: #1d4654; outline: 0; }}
QPushButton {{ background: #1e2932; color: {TEXTE}; border: 1px solid {BORD}; border-radius: 6px;
    padding: 10px 18px; font-weight: 600; }}
QPushButton:hover {{ background: #263440; border-color: #4d6070; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #64727e; background: #182129; }}
QPushButton#valider {{ background: {ACCENT}; color: #06222b; border: 1px solid {ACCENT}; padding: 10px 26px; }}
QPushButton#valider:hover {{ background: #74d3ec; }}
QPushButton#valider:disabled {{ background: #1f3a44; color: #6d8792; border-color: #1f3a44; }}
QPushButton#pas {{ padding: 0; font-size: 18px; min-width: 40px; max-width: 40px; min-height: 38px; }}
QSpinBox {{ background: {FOND}; color: {TEXTE}; border: 1px solid {BORD}; border-radius: 6px; padding: 0;
    min-height: 38px; max-height: 38px; }}
QSpinBox:focus {{ border-color: {ACCENT}; }}
QPushButton#choix {{ background: {SURFACE}; border: 1px solid {LIGNE}; border-radius: 8px; padding: 0; }}
QPushButton#choix:hover {{ border-color: #4d6070; }}
QPushButton#choix:focus {{ border-color: {ACCENT}; }}
QPushButton#choix:checked {{ background: #15303a; border: 2px solid {ACCENT}; }}
QScrollArea, #fond {{ background: transparent; border: none; }}
QSlider {{ min-height: 28px; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a3843; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {TEXTE}; width: 20px; height: 20px; margin: -7px 0; border-radius: 10px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORD}; border-radius: 3px; min-height: 36px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QMessageBox {{ background: {FOND}; }}
#entete_homonyme {{ background: #33290f; border-bottom: 1px solid #6d5620; }}
#homonyme {{ background: #33290f; color: {AMBRE}; border: 1px solid #6d5620; border-radius: 6px;
    padding: 10px 12px; font-weight: 600; }}
#choisi {{ background: #15303a; border: 2px solid {ACCENT}; border-radius: 8px; }}
"""

ICONES = {
    "dicom": '<rect x="8.5" y="3" width="7" height="5.5" rx="1.2"/><rect x="2.5" y="15.5" width="7" height="5.5" rx="1.2"/><rect x="14.5" y="15.5" width="7" height="5.5" rx="1.2"/><path d="M12 8.5V12M6 15.5V12h12v3.5"/>',
    "api": '<path d="M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5M13.5 5l-3 14"/>',
    "demo": '<circle cx="12" cy="12" r="8.5"/><path d="M10 8.5l5 3.5-5 3.5z"/>',
    "source": '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/><path d="M4.5 5.5v13c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-13"/><path d="M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8"/>',
    "poste": '<rect x="3" y="4" width="18" height="12.5" rx="1.8"/><path d="M8.5 20.5h7M12 16.5v4"/><path d="M6.5 10.5h3l1.5-3 2 5.5 1.5-2.5h3"/>',
    "colonnes": '<rect x="3.5" y="4.5" width="17" height="15" rx="1.8"/><path d="M3.5 9.5h17M9.2 9.5v10M14.8 9.5v10"/>',
    "demarrage": '<path d="M12 3.5v8"/><path d="M7 6.3a7.5 7.5 0 1 0 10 0"/>',
    "urgent": '<path d="M12 4L21 19.5H3z"/><path d="M12 10v4.5M12 17v.1"/>',
    "alertes": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.6 2H4.4z"/><path d="M10 21h4"/>',
    "fermer": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "cadenas": '<rect x="5" y="10.5" width="14" height="10" rx="1.8"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3M12 14.5v2.2"/>',
    "securite": '<path d="M12 3l7.5 2.8v5.4c0 4.6-3.1 8.2-7.5 9.8-4.4-1.6-7.5-5.2-7.5-9.8V5.8z"/><path d="M8.8 12l2.3 2.3 4.2-4.4"/>',
    "actualiser": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4.2h-4.2"/>',
    "reglages": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "droite": '<path d="M9.5 5.5L16 12l-6.5 6.5"/>',
    "gauche": '<path d="M14.5 5.5L8 12l6.5 6.5"/>',
    "loupe": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20 20"/>',
}


def icone(nom: str, couleur: str, taille: int = 24) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{couleur}" '
           f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{ICONES[nom]}</svg>')
    image = QPixmap(taille * 2, taille * 2)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    image.setDevicePixelRatio(2)
    return image


def libelle(contenu: str = "", nom: str = "", retour: bool = True) -> QLabel:
    w = QLabel(contenu)
    w.setObjectName(nom)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(retour)
    return w


def bouton(titre: str, action, nom: str = "") -> QPushButton:
    b = QPushButton(titre)
    b.setObjectName(nom)
    b.setAutoDefault(False)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda *_: action())
    return b


def trait() -> QFrame:
    w = QFrame()
    w.setObjectName("trait")
    w.setFixedHeight(1)
    return w


class Interrupteur(QCheckBox):
    """Case à cocher en forme d'interrupteur."""

    def __init__(self, actif: bool):
        super().__init__()
        self.setChecked(actif)
        self.setFixedSize(52, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, _pos) -> bool:
        return True

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, actif = self.isChecked(), self.isEnabled()
        p.setOpacity(1.0 if actif else 0.4)
        p.setPen(QPen(QColor(TEXTE if self.hasFocus() else ACCENT if on else "#5a6b79"), 1.4))
        p.setBrush(QColor(ACCENT if on else "#22303a"))
        p.drawRoundedRect(QRectF(1, 2, 50, 26), 13, 13)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#06222b" if on else "#b4c1cc"))
        p.drawEllipse(QRectF(28 if on else 6, 6, 18, 18))
        p.end()


class Liste(QComboBox):
    """Liste (valeur, libellé). La molette ne change pas une valeur par accident."""

    def __init__(self, choix, valeur, modifiable: bool = False):
        super().__init__()
        self.setEditable(modifiable)
        for v, titre in choix:
            self.addItem(titre, v)
        idx = self.findData(valeur)
        if idx >= 0:
            self.setCurrentIndex(idx)
        elif modifiable:
            self.setCurrentText(str(valeur))

    def wheelEvent(self, e):
        e.ignore()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(DOUX), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        x, y = self.width() - 19, self.height() / 2
        p.drawLine(int(x - 5), int(y - 2), int(x), int(y + 3))
        p.drawLine(int(x), int(y + 3), int(x + 5), int(y - 2))
        p.end()


class Nombre(QWidget):
    """Valeur avec boutons − et +."""
    change = pyqtSignal()

    def __init__(self, valeur: int, mini: int, maxi: int, unite: str, pas: int = 1):
        super().__init__()
        self.champ = QSpinBox()
        self.champ.setRange(mini, maxi)
        self.champ.setSingleStep(pas)
        self.champ.setValue(valeur)
        self.champ.setSuffix(unite)
        self.champ.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.champ.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.champ.setFixedWidth(110)
        self.champ.wheelEvent = lambda e: e.ignore()
        self.champ.valueChanged.connect(lambda *_: self.change.emit())
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(bouton("−", self.champ.stepDown, "pas"))
        h.addWidget(self.champ)
        h.addWidget(bouton("+", self.champ.stepUp, "pas"))
        h.addStretch()

    def value(self) -> int:
        return self.champ.value()


def menu(largeur: int = 250) -> QListWidget:
    w = QListWidget()
    w.setObjectName("navigation")
    w.setFixedWidth(largeur)
    w.setMouseTracking(True)
    w.setItemDelegate(Rubriques(w))
    return w


def rubrique(liste: QListWidget, *donnees) -> None:
    """Ajoute (icône, titre, résumé) au menu."""
    element = QListWidgetItem()
    element.setData(Qt.ItemDataRole.UserRole, donnees)
    element.setData(Qt.ItemDataRole.AccessibleTextRole, donnees[1])
    liste.addItem(element)


class Rubriques(QStyledItemDelegate):
    """Menu : icône, titre et réglage actuel."""

    def sizeHint(self, *_):
        return QSize(240, 64)

    def paint(self, p, option, index):
        r = option.rect
        actif = bool(option.state & QStyle.StateFlag.State_Selected)
        nom, titre, resume = index.data(Qt.ItemDataRole.UserRole)[:3]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if actif or option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, QColor("#1a2a34" if actif else "#17212a"))
        if actif:
            p.fillRect(r.left(), r.top(), 3, r.height(), QColor(ACCENT))
        p.drawPixmap(r.left() + 20, r.center().y() - 11, icone(nom, ACCENT if actif else DOUX, 22))
        police = QFont(option.font)
        police.setPixelSize(14)
        police.setWeight(QFont.Weight.DemiBold)
        p.setFont(police)
        p.setPen(QColor(TEXTE if actif else "#c4d0da"))
        p.drawText(r.left() + 58, r.top() + (11 if resume else 21), r.width() - 68, 22,
                   Qt.AlignmentFlag.AlignVCenter, titre)
        police.setPixelSize(12)
        police.setWeight(QFont.Weight.Normal)
        p.setFont(police)
        p.setPen(QColor(DOUX))
        p.drawText(r.left() + 58, r.top() + 32, r.width() - 68, 20, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(resume, Qt.TextElideMode.ElideRight, r.width() - 68))
        p.restore()


def icone_bouton(nom: str, taille: int = 20) -> QIcon:
    """Icône grise, blanche au survol."""
    ic = QIcon(icone(nom, DOUX, taille))
    ic.addPixmap(icone(nom, TEXTE, taille), QIcon.Mode.Active)
    ic.addPixmap(icone(nom, "#4b5866", taille), QIcon.Mode.Disabled)
    return ic
