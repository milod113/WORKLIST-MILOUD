"""
ui_settings.py — Configuration du poste (même présentation que l'application WORKLIST) :
menu à gauche avec résumé de chaque rubrique, pages en sections, test de connexion non bloquant.
"""
from __future__ import annotations

import re

from PyQt6.QtCore import QRegularExpression, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QIntValidator, QRegularExpressionValidator
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QPushButton, QScrollArea, QSlider, QStackedWidget,
                             QVBoxLayout, QWidget)

from security import MIN_LENGTH, hash_password, verify_password
from theme import (ACCENT, AMBRE, DOUX, ROUGE, STYLE, VERT, Interrupteur, Liste, Nombre, bouton,
                   icone, libelle, menu, rubrique, trait)
from worklist_client import test_connection

MAX_ATTEMPTS = 3        # essais avant blocage temporaire
LOCKOUT_SECONDS = 30

MODALITIES = ["CR", "DX", "US", "CT", "MR", "MG", "RF", "XA", "NM", "PT", "OT"]
SOURCES = (("dicom", "dicom", "DICOM MWL", "Requête C-FIND vers le serveur"),
           ("rest", "api", "API REST", "Service JSON du RIS ou du PACS"),
           ("demo", "demo", "Démo", "Patients fictifs, sans serveur"))
AUTH = [("none", "Aucune"), ("bearer", "Bearer token"), ("apikey", "En-tête X-API-Key"),
        ("basic", "Basic (utilisateur:motdepasse)")]
CHARSETS = [("ISO_IR 100", "ISO_IR 100 — Latin-1"),
            ("ISO_IR 192", "ISO_IR 192 — UTF-8"),
            ("ISO_IR 6", "ISO_IR 6 — ASCII")]
INTERVALS = [(0, "Manuelle"), (15, "Toutes les 15 s"), (30, "Toutes les 30 s"), (60, "Toutes les minutes"),
             (120, "Toutes les 2 min"), (300, "Toutes les 5 min")]
SCOPES = [("today", "Examens du jour uniquement"), ("all", "Tous les examens planifiés")]
SIDES = [("right", "Bord droit de l'écran"), ("left", "Bord gauche de l'écran")]
PAGE_SOURCE, PAGE_APPAREIL, PAGE_AFFICHAGE, PAGE_ALERTES, PAGE_DEMARRAGE, PAGE_SECURITE = range(6)
NAME_FORMATS = [(f, f.format(nom="DUPONT", prenom="Marie"))
                for f in ("{nom} {prenom}", "{nom}^{prenom}", "{prenom} {nom}", "{nom}")]

SERVICE_STATUS_TEXT = {
    "absent": ("Non installé", DOUX),
    "running": ("Installé, en cours d'exécution", VERT),
    "stopped": ("Installé, arrêté", AMBRE),
    "starting": ("Installé, démarrage…", ACCENT),
    "stopping": ("Installé, arrêt…", ACCENT),
    "unknown": ("État inconnu", ROUGE),
}


class ServiceActionThread(QThread):
    """Installe / désinstalle le service via un processus élevé (UAC)."""
    result = pyqtSignal(bool, str)

    def __init__(self, action: str):
        super().__init__()
        self.action = action

    def run(self):
        from service_manager import run_elevated
        flag = "--install-service" if self.action == "install" else "--uninstall-service"
        ok, msg = run_elevated([flag])
        self.result.emit(ok, msg)


class TestThread(QThread):
    result = pyqtSignal(bool, str)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self):
        ok, msg = test_connection(self.cfg)
        self.result.emit(ok, msg)


class Choix(QPushButton):
    """Carte de choix de la source."""

    def __init__(self, nom_icone: str, titre: str, detail: str):
        super().__init__()
        self.setObjectName("choix")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(104)
        self.setAccessibleName(titre)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(4)
        self.nom_icone, self.image = nom_icone, QLabel()
        for w in (self.image, libelle(titre, "etiquette"), libelle(detail, "doux")):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            v.addWidget(w)
        v.addStretch()
        self.toggled.connect(self.colorer)
        self.colorer(False)

    def colorer(self, actif: bool) -> None:
        self.image.setPixmap(icone(self.nom_icone, ACCENT if actif else DOUX, 26))


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent: QWidget | None = None, managed: bool = False):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("WorklistPin — Configuration du poste")
        self.setStyleSheet(STYLE)
        self.cfg = dict(cfg)
        self.managed = managed
        self.service_installed = False   # installé pendant cette ouverture du dialogue
        self.service_present = False     # service présent (état courant)
        self._test_thread: TestThread | None = None
        self._svc_thread: ServiceActionThread | None = None
        self._svc_status = "absent"
        self._pw_hash = str(cfg.get("settings_password") or "")  # empreinte, jamais le mot de passe

        from PyQt6.QtGui import QGuiApplication
        ecran = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1000, ecran.width() - 40), min(720, ecran.height() - 60))

        self.navigation = menu()
        self.pages = QStackedWidget()
        self.page_source()
        self.page_appareil()
        self.page_affichage()
        self.page_alertes()
        self.page_demarrage()
        self.page_securite()
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)

        tout = QVBoxLayout(self)
        tout.setContentsMargins(0, 0, 0, 0)
        tout.setSpacing(0)
        tout.addWidget(self.entete())
        corps = QHBoxLayout()
        corps.setSpacing(0)
        corps.addWidget(self.navigation)
        corps.addWidget(self.pages, 1)
        tout.addLayout(corps, 1)
        tout.addWidget(self.pied())

        self._refresh_service_ui()
        self.changer_source(self.source_choisie())
        self.initial = self.values()
        self.verifier()

    # ---- structure -------------------------------------------------------
    def entete(self) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName("entete")
        h = QHBoxLayout(cadre)
        h.setContentsMargins(22, 14, 22, 14)
        h.addWidget(libelle("Configuration du poste", "produit", False))
        h.addStretch()
        self.etat = libelle("", "", False)
        h.addWidget(self.etat)
        return cadre

    def pied(self) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName("pied")
        h = QHBoxLayout(cadre)
        h.setContentsMargins(22, 14, 22, 14)
        h.setSpacing(10)
        self.avis = libelle()
        h.addWidget(self.avis, 1)
        h.addWidget(bouton("Annuler", self.reject))
        self.btn_save = bouton("Enregistrer", self._save, "valider")
        h.addWidget(self.btn_save)
        return cadre

    def page(self, nom_icone: str, titre: str, detail: str) -> QVBoxLayout:
        contenu = QWidget()
        contenu.setObjectName("fond")
        v = QVBoxLayout(contenu)
        v.setContentsMargins(28, 24, 28, 24)
        v.setSpacing(12)
        v.addWidget(libelle(titre, "page_titre"))
        v.addWidget(libelle(detail, "doux"))
        v.addSpacing(6)
        defile = QScrollArea()
        defile.setWidgetResizable(True)
        defile.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        defile.setWidget(contenu)
        self.pages.addWidget(defile)
        rubrique(self.navigation, nom_icone, titre, "")
        return v

    @staticmethod
    def section(titre: str = "") -> tuple[QFrame, QVBoxLayout]:
        cadre = QFrame()
        cadre.setObjectName("section")
        v = QVBoxLayout(cadre)
        v.setContentsMargins(20, 6, 20, 6)
        v.setSpacing(0)
        if titre:
            t = libelle(titre, "section_titre")
            t.setContentsMargins(0, 12, 0, 8)
            v.addWidget(t)
        return cadre, v

    @staticmethod
    def ligne(v: QVBoxLayout, titre: str, controle: QWidget, detail: str = "") -> None:
        """Une ligne de réglage : nom et explication à gauche, contrôle à droite."""
        if v.count():
            v.addWidget(trait())
        cadre = QWidget()
        cadre.setObjectName("fond")
        h = QHBoxLayout(cadre)
        h.setContentsMargins(0, 12, 0, 12)
        h.setSpacing(24)
        textes = QVBoxLayout()
        textes.setSpacing(2)
        textes.addStretch()
        textes.addWidget(libelle(titre, "etiquette"))
        if detail:
            textes.addWidget(libelle(detail, "doux"))
        textes.addStretch()
        h.addLayout(textes, 5)
        if isinstance(controle, Interrupteur):
            h.addWidget(controle, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        else:
            controle.setAccessibleName(titre)
            h.addWidget(controle, 7)
        v.addWidget(cadre)

    def suivre(self, w):
        """Surveille les changements d'un contrôle (résumés du menu, avis du pied)."""
        for signal in ("change", "textChanged", "currentTextChanged", "toggled", "valueChanged"):
            if hasattr(w, signal):
                getattr(w, signal).connect(lambda *_: self.verifier())
                break
        return w

    def texte(self, valeur, exemple: str = "", secret: bool = False) -> QLineEdit:
        w = QLineEdit(str(valeur or ""))
        w.setPlaceholderText(exemple)
        if secret:
            w.setEchoMode(QLineEdit.EchoMode.Password)
        return self.suivre(w)

    def aet(self, valeur, exemple: str) -> QLineEdit:
        w = self.texte(valeur, exemple)
        w.setMaxLength(16)
        w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[A-Za-z0-9_\-\. ]{1,16}"), w))
        w.textEdited.connect(lambda t, x=w: x.setText(t.upper()))
        return w

    @staticmethod
    def avec_boutons(principal: QWidget, *autres: QWidget) -> QWidget:
        w = QWidget()
        w.setObjectName("fond")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(principal, 1)
        for b in autres:
            h.addWidget(b)
        return w

    # ---- pages -----------------------------------------------------------
    def page_source(self) -> None:
        c = self.cfg
        v = self.page("source", "Source de la worklist", "D'où WorklistPin reçoit la liste des examens planifiés.")
        cartes = QHBoxLayout()
        cartes.setSpacing(12)
        self.choix: dict[str, Choix] = {}
        groupe = QButtonGroup(self)
        courante = c.get("source", "dicom")
        if courante not in [s[0] for s in SOURCES]:
            courante = "dicom"
        for cle, nom, titre, detail in SOURCES:
            carte = self.choix[cle] = Choix(nom, titre, detail)
            carte.setChecked(courante == cle)
            groupe.addButton(carte)
            carte.toggled.connect(lambda actif, k=cle: actif and self.changer_source(k))
            cartes.addWidget(carte, 1)
        v.addLayout(cartes)

        # Test de connexion
        cadre, s = self.section()
        s.setContentsMargins(20, 14, 20, 14)
        h = QHBoxLayout()
        self.test_result = libelle("Vérifiez la connexion avant d'enregistrer.", "doux")
        self.test_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self.test_result, 1)
        self.btn_test = bouton("Tester la connexion", self._test)
        h.addWidget(self.btn_test, 0, Qt.AlignmentFlag.AlignVCenter)
        s.addLayout(h)
        v.addWidget(cadre)

        self.reglages: dict[str, QFrame] = {}
        # DICOM
        cadre, s = self.section("Serveur DICOM Modality Worklist")
        self.dicom_host = self.texte(c.get("dicom_host", ""), "192.168.1.10")
        self.dicom_port = self.texte(c.get("dicom_port", 4242), "4242")
        self.dicom_port.setValidator(QIntValidator(1, 65535, self.dicom_port))
        self.dicom_port.setFixedWidth(110)
        self.ligne(s, "Serveur et port", self.avec_boutons(self.dicom_host, self.dicom_port))
        self.dicom_called_ae = self.aet(c.get("dicom_called_ae", ""), "ORTHANC")
        self.ligne(s, "AE Title du serveur", self.dicom_called_ae, "Called AE")
        self.dicom_filter_modality = self.suivre(Interrupteur(bool(c.get("dicom_filter_modality", True))))
        self.ligne(s, "Filtrer par modalité", self.dicom_filter_modality,
                   "Ne demande que les examens de la modalité de l'appareil")
        self.dicom_filter_ae = self.suivre(Interrupteur(bool(c.get("dicom_filter_ae", False))))
        self.ligne(s, "Filtrer par AE Title de la station", self.dicom_filter_ae, "Scheduled Station AE Title")
        self.fallback_charset = self.suivre(Liste(CHARSETS, c.get("fallback_charset", "ISO_IR 100")))
        self.ligne(s, "Encodage par défaut", self.fallback_charset,
                   "Utilisé seulement si le serveur n'indique pas de Specific Character Set")
        self.reglages["dicom"] = cadre

        # REST
        cadre, s = self.section("Service web (API REST)")
        self.rest_url = self.texte(c.get("rest_url", ""), "http://serveur/api/worklist?modality=CR")
        self.ligne(s, "Adresse", self.rest_url)
        self.rest_auth = self.suivre(Liste(AUTH, c.get("rest_auth", "none")))
        self.ligne(s, "Authentification", self.rest_auth)
        self.rest_token = self.texte(c.get("rest_token", ""), secret=True)
        voir = QPushButton("Afficher")
        voir.setCheckable(True)
        voir.setAutoDefault(False)
        voir.toggled.connect(lambda on: (self.rest_token.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password),
            voir.setText("Masquer" if on else "Afficher")))
        self.ligne(s, "Jeton ou clé API", self.avec_boutons(self.rest_token, voir), "Laisser vide si non demandé")
        self.rest_verify_ssl = self.suivre(Interrupteur(bool(c.get("rest_verify_ssl", True))))
        self.ligne(s, "Vérifier le certificat HTTPS", self.rest_verify_ssl)
        self.rest_filter_modality = self.suivre(Interrupteur(bool(c.get("rest_filter_modality", False))))
        self.ligne(s, "Filtrer aussi par modalité sur le poste", self.rest_filter_modality)
        aide = libelle("Formats acceptés : liste JSON (ou {\"items\": [...]}) avec des champs PatientName, "
                       "PatientID, AccessionNumber… (DICOM JSON, format Orthanc ou noms simples comme nom, "
                       "prenom, ipp, ddn, examen).", "doux")
        aide.setContentsMargins(0, 0, 0, 12)
        s.addWidget(aide)
        self.reglages["rest"] = cadre

        # Démo
        cadre, s = self.section("Mode démo")
        s.setContentsMargins(20, 6, 20, 16)
        s.addWidget(libelle("Affiche des patients fictifs (avec accents) pour essayer l'interface sans serveur.",
                            "doux"))
        self.reglages["demo"] = cadre
        for cadre in self.reglages.values():
            v.addWidget(cadre)

        # Commun
        cadre, s = self.section("Lecture de la liste")
        self.refresh_interval = self.suivre(Liste(INTERVALS, int(c.get("refresh_interval", 30))))
        self.ligne(s, "Actualisation", self.refresh_interval, "Délai entre deux lectures de la liste")
        self.date_scope = self.suivre(Liste(SCOPES, c.get("date_scope", "today")))
        self.ligne(s, "Période", self.date_scope)
        self.timeout = self.suivre(Nombre(int(c.get("timeout", 10)), 2, 120, " s"))
        self.ligne(s, "Délai d'attente réseau", self.timeout, "Au-delà, le serveur est considéré injoignable")
        v.addWidget(cadre)
        v.addStretch()

    def page_appareil(self) -> None:
        c = self.cfg
        v = self.page("poste", "Appareil", "Identité de la salle et de la console d'acquisition.")
        cadre, s = self.section("Identité")
        self.room_name = self.texte(c.get("room_name", ""), "Radio Salle 1")
        self.ligne(s, "Nom affiché de la salle", self.room_name)
        self.modality = self.suivre(Liste([(m, m) for m in MODALITIES], c.get("modality", "CR"), modifiable=True))
        self.ligne(s, "Modalité", self.modality, "Code DICOM de l'appareil (CR, DX, US…)")
        self.station_ae = self.aet(c.get("station_ae", ""), "SALLE_RADIO_1")
        self.ligne(s, "AE Title de la station", self.station_ae,
                   "Calling AE de la requête C-FIND ; à déclarer sur le serveur "
                   "(par exemple DicomModalities d'Orthanc)")
        v.addWidget(cadre)
        v.addStretch()

    def page_affichage(self) -> None:
        c = self.cfg
        v = self.page("colonnes", "Affichage", "Position et comportement du panneau à côté de la console.")
        cadre, s = self.section("Panneau")
        self.side = self.suivre(Liste(SIDES, c.get("side", "right")))
        self.ligne(s, "Position de l'onglet", self.side)
        self.idle_opacity = self.suivre(QSlider(Qt.Orientation.Horizontal))
        self.idle_opacity.setRange(20, 100)
        self.idle_opacity.setValue(int(round(float(c.get("idle_opacity", 0.6)) * 100)))
        self.idle_opacity.wheelEvent = lambda e: e.ignore()
        self.niveau = libelle("", "etiquette", False)
        self.niveau.setFixedWidth(52)
        self.niveau.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ligne(s, "Opacité de l'onglet au repos", self.avec_boutons(self.idle_opacity, self.niveau))
        self.drawer_width = self.suivre(Nombre(int(c.get("drawer_width", 360)), 300, 520, " px", 10))
        self.ligne(s, "Largeur du tiroir", self.drawer_width)
        v.addWidget(cadre)
        cadre, s = self.section("Liste des examens")
        self.name_format = self.suivre(Liste(NAME_FORMATS, c.get("name_format", "{nom} {prenom}")))
        self.ligne(s, "Format du nom copié", self.name_format,
                   "Tel qu'il sera collé dans la console (boutons « Nom » et « Copier + En cours »)")
        self.auto_hide = self.suivre(Interrupteur(bool(c.get("auto_hide_after_copy", False))))
        self.ligne(s, "Replier après une copie", self.auto_hide, "Le panneau se range dès qu'un champ est copié")
        self.hide_done = self.suivre(Interrupteur(bool(c.get("hide_done", False))))
        self.ligne(s, "Masquer les examens faits", self.hide_done)
        v.addWidget(cadre)
        v.addStretch()

    def page_alertes(self) -> None:
        c = self.cfg
        v = self.page("alertes", "Alertes", "Signalement des nouveaux patients et des urgences.")
        cadre, s = self.section("À l'écran")
        self.notify_new = self.suivre(Interrupteur(bool(c.get("notify_new", True))))
        self.ligne(s, "Afficher les nouveaux patients", self.notify_new,
                   "Petite fenêtre en bas de l'écran ; un clic ouvre la liste sur le patient")
        self.notify_duration = self.suivre(Nombre(int(c.get("notify_duration", 10)), 3, 120, " s"))
        self.ligne(s, "Durée d'affichage", self.notify_duration)
        v.addWidget(cadre)
        cadre, s = self.section("Son")
        self.sound_enabled = self.suivre(Interrupteur(bool(c.get("sound_enabled", True))))
        self.ligne(s, "Activer le son", self.sound_enabled, "Sons système de Windows")
        self.ligne(s, "Nouveau patient", self.avec_boutons(
            libelle("Son « Astérisque » de Windows", "doux"), bouton("Écouter", lambda: self._ecouter(False))))
        self.urgent_repeats = self.suivre(Nombre(int(c.get("urgent_repeats", 3)), 1, 10, " fois"))
        self.ligne(s, "Urgence", self.avec_boutons(
            libelle("Son « Erreur critique », répété", "doux"), bouton("Écouter", lambda: self._ecouter(True))))
        self.ligne(s, "Répétitions pour une urgence", self.urgent_repeats)
        v.addWidget(cadre)
        cadre, s = self.section("Urgences")
        s.setContentsMargins(20, 6, 20, 16)
        s.addWidget(libelle(
            "Un examen est urgent si sa priorité vaut STAT ou HIGH : champ DICOM Requested Procedure "
            "Priority (0040,1003), ou champ priority / priorite / urgence / urgent de l'API "
            "(valeurs reconnues : STAT, HIGH, urgent, oui, 1). Les urgences passent en tête de liste "
            "avec une barre rouge.", "doux"))
        v.addWidget(cadre)
        v.addStretch()

    def _ecouter(self, urgent: bool) -> None:
        import sounds
        sounds.play("urgent" if urgent else "normal", self.urgent_repeats.value() if urgent else 1)

    def page_demarrage(self) -> None:
        c = self.cfg
        v = self.page("demarrage", "Démarrage", "Lancement automatique de WorklistPin sur ce poste.")
        cadre, s = self.section("Session Windows")
        self.start_with_windows = self.suivre(Interrupteur(bool(c.get("start_with_windows", False))))
        self.ligne(s, "Lancer au démarrage de Windows", self.start_with_windows,
                   "À l'ouverture de la session de l'utilisateur")
        v.addWidget(cadre)

        cadre, s = self.section("Service Windows")
        s.setContentsMargins(20, 6, 20, 16)
        h = QHBoxLayout()
        h.setContentsMargins(0, 4, 0, 10)
        self.svc_status = libelle("", "etiquette")
        h.addWidget(self.svc_status, 1)
        self.btn_svc = bouton("", self._service_action)
        h.addWidget(self.btn_svc, 0, Qt.AlignmentFlag.AlignVCenter)
        s.addLayout(h)
        s.addWidget(libelle("Le service démarre avec Windows (avant toute ouverture de session), lance "
                            "WorklistPin pour chaque utilisateur connecté et le relance en cas de plantage. "
                            "L'installation copie l'application dans « Program Files » et demande les droits "
                            "administrateur.", "doux"))
        v.addWidget(cadre)
        v.addStretch()

    def page_securite(self) -> None:
        v = self.page("securite", "Sécurité", "Accès à cette configuration.")
        existe = bool(self._pw_hash)
        cadre, s = self.section("Accès à la configuration")
        self.protege = self.suivre(Interrupteur(existe))
        self.ligne(s, "Demander un mot de passe", self.protege,
                   "Sans le mot de passe, la configuration ne s'ouvre pas")
        self.zone_mdp = QWidget()
        self.zone_mdp.setObjectName("fond")
        z = QVBoxLayout(self.zone_mdp)
        z.setContentsMargins(0, 0, 0, 0)
        z.setSpacing(0)
        self.mdp = self.texte("", "Vide : garder l'actuel" if existe else "Nouveau mot de passe", secret=True)
        self.mdp2 = self.texte("", "Saisir à nouveau", secret=True)
        voir = QPushButton("Afficher")
        voir.setCheckable(True)
        voir.setAutoDefault(False)

        def afficher(on: bool) -> None:
            mode = QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            self.mdp.setEchoMode(mode)
            self.mdp2.setEchoMode(mode)
            voir.setText("Masquer" if on else "Afficher")
        voir.toggled.connect(afficher)
        self.ligne(z, "Nouveau mot de passe", self.avec_boutons(self.mdp, voir),
                   f"{MIN_LENGTH} caractères au moins")
        self.ligne(z, "Confirmer", self.mdp2)
        s.addWidget(self.zone_mdp)
        self.zone_mdp.setVisible(existe)
        self.protege.toggled.connect(self.zone_mdp.setVisible)
        v.addWidget(cadre)

        cadre, s = self.section("Bon à savoir")
        s.setContentsMargins(20, 6, 20, 16)
        s.addWidget(libelle(
            "Le mot de passe n'est pas enregistré : seule une empreinte chiffrée (PBKDF2) est conservée. "
            f"Après {MAX_ATTEMPTS} essais incorrects, la saisie est bloquée {LOCKOUT_SECONDS} secondes. "
            "En cas d'oubli, il faut réinitialiser la configuration de WorklistPin sur ce poste.", "doux"))
        v.addWidget(cadre)
        v.addStretch()

    # ---- comportement ----------------------------------------------------
    def source_choisie(self) -> str:
        return next((k for k, w in self.choix.items() if w.isChecked()), "dicom")

    def changer_source(self, cle: str) -> None:
        for nom, cadre in self.reglages.items():
            cadre.setVisible(nom == cle)
        self.btn_test.setText("Tester la connexion")
        self.test_result.setStyleSheet("")
        self.test_result.setText("Vérifiez la connexion avant d'enregistrer.")
        self.verifier()

    def values(self) -> dict:
        port = self.dicom_port.text().strip()
        return {
            "room_name": self.room_name.text().strip() or "Radio",
            "modality": self.modality.currentText().strip().upper(),
            "station_ae": self.station_ae.text().strip().upper(),
            "source": self.source_choisie(),
            "dicom_host": self.dicom_host.text().strip(),
            "dicom_port": int(port) if port.isdigit() else 0,
            "dicom_called_ae": self.dicom_called_ae.text().strip(),
            "dicom_filter_modality": self.dicom_filter_modality.isChecked(),
            "dicom_filter_ae": self.dicom_filter_ae.isChecked(),
            "fallback_charset": self.fallback_charset.currentData(),
            "rest_url": self.rest_url.text().strip(),
            "rest_auth": self.rest_auth.currentData(),
            "rest_token": self.rest_token.text(),
            "rest_verify_ssl": self.rest_verify_ssl.isChecked(),
            "rest_filter_modality": self.rest_filter_modality.isChecked(),
            "date_scope": self.date_scope.currentData(),
            "timeout": self.timeout.value(),
            "refresh_interval": self.refresh_interval.currentData(),
            "side": self.side.currentData(),
            "idle_opacity": self.idle_opacity.value() / 100.0,
            "drawer_width": self.drawer_width.value(),
            "auto_hide_after_copy": self.auto_hide.isChecked(),
            "hide_done": self.hide_done.isChecked(),
            "start_with_windows": self.start_with_windows.isChecked(),
            "name_format": self.name_format.currentData(),
            "notify_new": self.notify_new.isChecked(),
            "notify_duration": self.notify_duration.value(),
            "sound_enabled": self.sound_enabled.isChecked(),
            "urgent_repeats": self.urgent_repeats.value(),
            "settings_password": self._pw_hash,
        }

    def verifier(self) -> None:
        """Met à jour les résumés du menu et signale les changements non enregistrés."""
        if not hasattr(self, "protege"):
            return  # construction en cours
        n = self.values()
        self.niveau.setText(f"{self.idle_opacity.value()} %")
        source = {"dicom": f"DICOM, {n['dicom_host'] or 'serveur à définir'}"
                           + (f":{n['dicom_port']}" if n["dicom_host"] and n["dicom_port"] else ""),
                  "rest": f"API REST, {n['rest_url'] or 'adresse à définir'}",
                  "demo": "Démo, patients fictifs"}[n["source"]]
        service = SERVICE_STATUS_TEXT.get(self._svc_status, SERVICE_STATUS_TEXT["unknown"])[0]
        resumes = (source,
                   f"{n['room_name']}, {n['modality'] or 'modalité à définir'}",
                   f"{'Bord droit' if n['side'] == 'right' else 'Bord gauche'}, {n['drawer_width']} px",
                   ("Écran et son" if n["notify_new"] and n["sound_enabled"] else "Écran seul"
                    if n["notify_new"] else "Son seul" if n["sound_enabled"] else "Désactivées"),
                   "Service Windows" if self.service_present
                   else "Avec la session" if n["start_with_windows"] else "Manuel",
                   "Protégée par mot de passe" if self.protege.isChecked() else "Sans mot de passe")
        for i, resume in enumerate(resumes):
            element = self.navigation.item(i)
            nom, titre, _ = element.data(Qt.ItemDataRole.UserRole)
            element.setData(Qt.ItemDataRole.UserRole, (nom, titre, resume))
        self.etat.setStyleSheet(f"color: {DOUX}; font-weight: 600;")
        self.etat.setText(f"{n['room_name']} · {n['modality']}")
        self.etat.setToolTip(f"Service : {service}")
        if hasattr(self, "initial"):
            modifie = (n != self.initial or bool(self.mdp.text() or self.mdp2.text())
                       or self.protege.isChecked() != bool(self._pw_hash))
            self.avertir("Modifications non enregistrées" if modifie else "", AMBRE)

    def avertir(self, message: str, couleur: str) -> None:
        self.avis.setStyleSheet(f"color: {couleur}; font-weight: 600;")
        self.avis.setText(message)

    def _validate(self) -> tuple[str, int]:
        v = self.values()
        if not v["modality"]:
            return "Indiquez la modalité de l'appareil", PAGE_APPAREIL
        if v["source"] == "dicom":
            if not v["dicom_host"]:
                return "Indiquez l'adresse du serveur DICOM", PAGE_SOURCE
            if not v["dicom_port"]:
                return "Indiquez le port du serveur DICOM", PAGE_SOURCE
            if not v["dicom_called_ae"]:
                return "Indiquez l'AE Title du serveur", PAGE_SOURCE
            if not v["station_ae"]:
                return "Indiquez l'AE Title de la station", PAGE_APPAREIL
        if v["source"] == "rest" and not re.match(r"^https?://", v["rest_url"], re.I):
            return "L'adresse de l'API doit commencer par http:// ou https://", PAGE_SOURCE
        if self.protege.isChecked():
            nouveau, confirme = self.mdp.text(), self.mdp2.text()
            if nouveau or confirme or not self._pw_hash:
                if not nouveau:
                    return "Saisissez un mot de passe", PAGE_SECURITE
                if len(nouveau) < MIN_LENGTH:
                    return f"Le mot de passe doit faire {MIN_LENGTH} caractères au moins", PAGE_SECURITE
                if nouveau != confirme:
                    return "Les deux mots de passe sont différents", PAGE_SECURITE
        return "", -1

    def _test(self) -> None:
        err, _page = self._validate()
        if err:
            self._show_result(False, err)
            return
        self.btn_test.setEnabled(False)
        self.test_result.setStyleSheet("")
        self.test_result.setText("Connexion en cours…")
        cfg = dict(self.cfg)
        cfg.update(self.values())
        self._test_thread = TestThread(cfg)
        self._test_thread.result.connect(self._show_result)
        self._test_thread.finished.connect(lambda: self.btn_test.setEnabled(True))
        self._test_thread.start()

    def _show_result(self, ok: bool, msg: str) -> None:
        self.test_result.setStyleSheet(f"color: {VERT if ok else ROUGE}; font-size: 14px; font-weight: 600;")
        self.test_result.setText(msg if ok else f"Échec de la connexion\n{msg}")

    # ------------------------------------------------------------------ service
    def _refresh_service_ui(self) -> None:
        from service_manager import is_frozen, service_status

        self._svc_status = service_status()
        self.service_present = self._svc_status != "absent"
        text, color = SERVICE_STATUS_TEXT.get(self._svc_status, SERVICE_STATUS_TEXT["unknown"])
        self.svc_status.setText(f"●  {text}")
        self.svc_status.setStyleSheet(f"color: {color};")
        self.btn_svc.setText("Désinstaller le service" if self.service_present else "Installer comme service")
        self.btn_svc.setEnabled(is_frozen())
        self.btn_svc.setToolTip("" if is_frozen() else "Disponible uniquement depuis WorklistPin.exe compilé.")
        # Le service remplace le lancement via la clé « Run » de l'utilisateur.
        self.start_with_windows.setEnabled(not self.service_present)
        if self.service_present:
            self.start_with_windows.setChecked(False)
            self.start_with_windows.setToolTip("Géré par le service Windows.")
        self.verifier()

    def _service_action(self) -> None:
        if self.service_present:
            msg = "Désinstaller le service WorklistPin ?"
            if self.managed:
                msg += "\n\nCette fenêtre et le panneau WorklistPin vont se fermer (ils dépendent du service)."
            if QMessageBox.question(self, "WorklistPin", msg) != QMessageBox.StandardButton.Yes:
                return
            action = "uninstall"
        else:
            action = "install"
        self.btn_svc.setEnabled(False)
        self.svc_status.setStyleSheet(f"color: {ACCENT};")
        self.svc_status.setText("●  Opération en cours (validez l'invite Windows)…")
        self._svc_thread = ServiceActionThread(action)
        self._svc_thread.result.connect(lambda ok, m, a=action: self._service_done(a, ok, m))
        self._svc_thread.start()

    def _service_done(self, action: str, ok: bool, msg: str) -> None:
        self._refresh_service_ui()
        if ok and action == "install":
            self.service_installed = True
            if not self.managed:
                msg += "\n\nWorklistPin va redémarrer sous le contrôle du service."
            QMessageBox.information(self, "WorklistPin", msg)
            if not self.managed:
                self.reject()  # le contrôleur ferme cette instance, le service prend le relais
            return
        (QMessageBox.information if ok else QMessageBox.warning)(self, "WorklistPin", msg)

    def _save(self) -> None:
        err, page = self._validate()
        if err:
            self.navigation.setCurrentRow(page)
            self.avertir(err, ROUGE)
            return
        if not self.protege.isChecked():
            self._pw_hash = ""
        elif self.mdp.text():
            self._pw_hash = hash_password(self.mdp.text())
        self.accept()

    def done(self, result: int) -> None:
        # Un test encore en cours ne doit ni bloquer la fermeture ni être détruit
        # pendant son exécution : on le garde en vie jusqu'à sa fin.
        for t in (self._test_thread, self._svc_thread):
            if t and t.isRunning():
                t.result.disconnect()
                try:
                    t.finished.disconnect()
                except TypeError:
                    pass
                _orphans.add(t)
                t.finished.connect(lambda t=t: _orphans.discard(t))
        super().done(result)


_orphans: set[QThread] = set()


class UnlockDialog(QDialog):
    """Demande le mot de passe avant d'ouvrir la configuration."""
    _failures = 0          # partagés entre deux ouvertures : fermer la fenêtre ne remet pas à zéro
    _locked_until = 0.0

    def __init__(self, stored_hash: str, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("WorklistPin — Configuration protégée")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(440)
        self._hash = stored_hash
        v = QVBoxLayout(self)
        v.setContentsMargins(34, 30, 34, 28)
        v.setSpacing(12)
        tete = QHBoxLayout()
        tete.setSpacing(16)
        signe = QLabel()
        signe.setPixmap(icone("cadenas", ACCENT, 38))
        tete.addWidget(signe)
        textes = QVBoxLayout()
        textes.setSpacing(2)
        textes.addWidget(libelle("Configuration protégée", "produit"))
        textes.addWidget(libelle("Saisissez le mot de passe puis Entrée", "doux"))
        tete.addLayout(textes, 1)
        v.addLayout(tete)
        v.addSpacing(10)
        self.champ = QLineEdit()
        self.champ.setEchoMode(QLineEdit.EchoMode.Password)
        self.champ.setPlaceholderText("Mot de passe")
        self.champ.setMinimumHeight(46)
        self.champ.textEdited.connect(lambda *_: self.erreur.setText(""))
        self.champ.returnPressed.connect(self._valider)
        v.addWidget(self.champ)
        voir = Interrupteur(False)
        voir.setAccessibleName("Afficher le mot de passe")
        voir.toggled.connect(lambda oui: self.champ.setEchoMode(
            QLineEdit.EchoMode.Normal if oui else QLineEdit.EchoMode.Password))
        ligne = QHBoxLayout()
        ligne.addWidget(libelle("Afficher le mot de passe"), 1)
        ligne.addWidget(voir)
        v.addLayout(ligne)
        self.erreur = libelle("", "etiquette")
        self.erreur.setStyleSheet(f"color: {ROUGE};")
        self.erreur.setMinimumHeight(22)
        v.addWidget(self.erreur)
        boutons = QHBoxLayout()
        boutons.setSpacing(10)
        boutons.addWidget(bouton("Annuler", self.reject), 1)
        self.ok = bouton("Déverrouiller", self._valider, "valider")
        boutons.addWidget(self.ok, 1)
        v.addLayout(boutons)
        self._minuterie = QTimer(self)
        self._minuterie.setInterval(1000)
        self._minuterie.timeout.connect(self._etat_blocage)
        self._etat_blocage()
        self.champ.setFocus()

    @staticmethod
    def _now() -> float:
        import time
        return time.monotonic()

    def _etat_blocage(self) -> None:
        reste = int(UnlockDialog._locked_until - self._now() + 0.999)
        bloque = reste > 0
        self.champ.setEnabled(not bloque)
        self.ok.setEnabled(not bloque)
        if bloque:
            self.erreur.setText(f"Trop d'essais : réessayez dans {reste} s")
            if not self._minuterie.isActive():
                self._minuterie.start()
        else:
            if self._minuterie.isActive():
                self._minuterie.stop()
                self.erreur.setText("")
                self.champ.setFocus()

    def _valider(self) -> None:
        if UnlockDialog._locked_until > self._now():
            return
        if verify_password(self.champ.text(), self._hash):
            UnlockDialog._failures = 0
            self.accept()
            return
        UnlockDialog._failures += 1
        self.champ.selectAll()
        self.champ.setFocus()
        if UnlockDialog._failures >= MAX_ATTEMPTS:
            UnlockDialog._failures = 0
            UnlockDialog._locked_until = self._now() + LOCKOUT_SECONDS
            self._etat_blocage()
        else:
            self.erreur.setText("Mot de passe incorrect")
