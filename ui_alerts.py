"""
ui_alerts.py — Alertes (même présentation que l'application WORKLIST) :

  HomonymDialog : comparaison avant copie quand plusieurs patients portent le même nom.
  Toast         : notification « nouveau patient » / « urgence », qui ne prend pas le focus.
"""
from __future__ import annotations

from PyQt6.QtCore import QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout,
                             QWidget)

from theme import (ACCENT, AMBRE, BORD, DOUX, ROUGE, STYLE, SURFACE, TEXTE, bouton, icone,
                   icone_bouton, libelle, trait)
from winutil import win_keep_topmost, win_set_noactivate
from worklist_client import WorklistItem


# ===========================================================================
# Homonymes
# ===========================================================================
class HomonymDialog(QDialog):
    """Compare le patient choisi avec ceux du même nom. « Annuler » est le choix par défaut."""

    def __init__(self, chosen: WorklistItem, others: list[WorklistItem], parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("Homonyme : vérifiez l'identité")
        self.setStyleSheet(STYLE)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        entete = QFrame()
        entete.setObjectName("entete_homonyme")
        h = QHBoxLayout(entete)
        h.setContentsMargins(24, 16, 24, 16)
        h.setSpacing(16)
        signe = QLabel()
        signe.setPixmap(icone("urgent", AMBRE, 34))
        h.addWidget(signe)
        textes = QVBoxLayout()
        textes.setSpacing(2)
        titre = libelle("Homonyme : vérifiez l'identité", "produit")
        titre.setStyleSheet(f"color: {AMBRE};")
        textes.addWidget(titre)
        textes.addWidget(libelle(f"{len(others) + 1} patients s'appellent {chosen.full_name}"))
        h.addLayout(textes, 1)
        v.addWidget(entete)

        ligne = QHBoxLayout()
        ligne.setContentsMargins(24, 20, 24, 10)
        ligne.setSpacing(14)
        for i, x in enumerate([chosen] + others[:2]):
            c = QFrame()
            c.setObjectName("choisi" if i == 0 else "section")
            c.setMinimumWidth(260)
            f = QVBoxLayout(c)
            f.setContentsMargins(20, 16, 20, 18)
            f.setSpacing(3)
            etiquette = libelle("Patient choisi" if i == 0 else "Autre patient", "etiquette")
            etiquette.setStyleSheet(f"color: {ACCENT if i == 0 else DOUX};")
            f.addWidget(etiquette)
            nom = libelle(x.full_name)
            nom.setStyleSheet("font-size: 20px; font-weight: 600;")
            f.addWidget(nom)
            naissance = x.birth_date_display + (f" ({x.age_display})" if x.age_display else "")
            for titre_champ, valeur, grand in (("Date de naissance", naissance, True),
                                               ("Identifiant", x.patient_id, True),
                                               ("Examen", x.exam, False),
                                               ("Heure", x.time_display, False)):
                if valeur.strip():
                    f.addSpacing(8)
                    f.addWidget(trait())
                    f.addSpacing(6)
                    f.addWidget(libelle(titre_champ, "doux"))
                    f.addWidget(libelle(valeur, "grand" if grand else "etiquette"))
            f.addStretch()
            ligne.addWidget(c, 1)
        v.addLayout(ligne)
        if len(others) > 2:
            reste = libelle("Autres homonymes non affichés : ID "
                            + ", ".join(o.patient_id for o in others[2:]), "homonyme")
            reste.setContentsMargins(24, 0, 24, 0)
            v.addWidget(reste)
        question = libelle("Demandez au patient sa date de naissance. Est-ce bien le patient choisi ?",
                           "etiquette")
        question.setContentsMargins(24, 6, 24, 6)
        v.addWidget(question)

        boutons = QHBoxLayout()
        boutons.setContentsMargins(24, 10, 24, 20)
        boutons.setSpacing(10)
        non = bouton("Annuler", self.reject)
        oui = bouton("Identité vérifiée, copier", self.accept, "valider")
        non.setDefault(True)
        boutons.addWidget(non, 1)
        boutons.addWidget(oui, 1)
        v.addLayout(boutons)
        non.setFocus()


# ===========================================================================
# Notification
# ===========================================================================
TOAST_STYLE = f"""
* {{ font-family: 'Segoe UI', 'Inter'; font-size: 13px; color: {TEXTE}; }}
QLabel {{ background: transparent; }}
#avis {{ background: {SURFACE}; border: 1px solid {BORD}; border-radius: 8px; }}
#avis[urgent="true"] {{ background: #2a1719; border-color: #6b2a2e; }}
#avisTitre {{ font-size: 15px; font-weight: 600; }}
#avisNoms {{ font-size: 14px; font-weight: 600; }}
#avisDetail {{ color: {DOUX}; font-size: 12px; }}
QToolButton {{ background: transparent; border: none; border-radius: 4px; padding: 2px; }}
QToolButton:hover {{ background: #263440; }}
"""


class Toast(QWidget):
    """Petite fenêtre en bas de l'écran ; un clic ouvre la liste sur le patient."""
    clicked = pyqtSignal(str)   # clé de l'examen à sélectionner

    WIDTH = 360

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(TOAST_STYLE)
        self.setFixedWidth(self.WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._key = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.cadre = QFrame()
        self.cadre.setObjectName("avis")
        outer.addWidget(self.cadre)
        h = QHBoxLayout(self.cadre)
        h.setContentsMargins(0, 0, 8, 0)
        h.setSpacing(12)
        self.barre = QFrame()
        self.barre.setFixedWidth(6)
        h.addWidget(self.barre)
        self.signe = QLabel()
        h.addWidget(self.signe, 0, Qt.AlignmentFlag.AlignTop)
        textes = QVBoxLayout()
        textes.setContentsMargins(0, 12, 0, 12)
        textes.setSpacing(2)
        self.titre = libelle("", "avisTitre")
        self.noms = libelle("", "avisNoms")
        self.detail = libelle("", "avisDetail")
        for w in (self.titre, self.noms, self.detail):
            textes.addWidget(w)
        h.addLayout(textes, 1)
        fermer = QToolButton()
        fermer.setIcon(icone_bouton("fermer", 16))
        fermer.setToolTip("Fermer")
        fermer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        fermer.clicked.connect(self.hide)
        h.addWidget(fermer, 0, Qt.AlignmentFlag.AlignTop)
        self._minuterie = QTimer(self)
        self._minuterie.setSingleShot(True)
        self._minuterie.timeout.connect(self.hide)
        self.winId()
        win_set_noactivate(self, True)

    def notify(self, items: list[WorklistItem], duration_s: int, area: QRect, side: str) -> None:
        urgent = [i for i in items if i.urgent]
        first = (urgent or items)[0]
        self._key = first.key
        couleur = ROUGE if urgent else ACCENT
        self.cadre.setProperty("urgent", bool(urgent))
        self.cadre.style().unpolish(self.cadre)
        self.cadre.style().polish(self.cadre)
        self.barre.setStyleSheet(f"background: {couleur}; border-top-left-radius: 8px;"
                                 "border-bottom-left-radius: 8px;")
        self.signe.setContentsMargins(0, 14, 0, 0)
        self.signe.setPixmap(icone("urgent" if urgent else "alertes", couleur, 26))
        if urgent:
            titre = "Urgence" if len(urgent) == 1 else f"{len(urgent)} urgences"
        else:
            titre = "Nouveau patient" if len(items) == 1 else f"{len(items)} nouveaux patients"
        self.titre.setText(titre)
        self.titre.setStyleSheet(f"color: {couleur};")
        ordered = urgent + [i for i in items if not i.urgent]
        noms = [i.full_name for i in ordered[:3]]
        if len(ordered) > 3:
            noms.append(f"et {len(ordered) - 3} autre(s)")
        self.noms.setText("\n".join(noms))
        self.detail.setText(", ".join(x for x in (first.exam, first.time_display) if x)
                            + "\nCliquer pour ouvrir la liste")
        self.adjustSize()
        x = area.right() - self.WIDTH - 12 if side == "right" else area.left() + 12
        self.move(x, area.bottom() - self.height() - 12)
        self.show()
        win_keep_topmost(self)
        self._minuterie.start(max(2, int(duration_s)) * 1000)

    def showEvent(self, e):
        super().showEvent(e)
        win_set_noactivate(self, True)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.hide()
            self.clicked.emit(self._key)
