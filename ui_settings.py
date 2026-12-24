"""
ui_settings.py — Fenêtre de paramètres et test de connexion (non bloquant).
"""
from __future__ import annotations

import re

from PyQt6.QtCore import QRegularExpression, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QSlider, QSpinBox, QStackedWidget, QTabWidget,
                             QVBoxLayout, QWidget)

from worklist_client import test_connection

MODALITIES = ["CR", "DX", "US", "CT", "MR", "MG", "RF", "XA", "NM", "PT", "OT"]
SOURCES = [("dicom", "DICOM MWL (C-FIND)"), ("rest", "API REST (JSON)"), ("demo", "Démo (données fictives)")]
AUTH = [("none", "Aucune"), ("bearer", "Bearer token"), ("apikey", "En-tête X-API-Key"),
        ("basic", "Basic (utilisateur:motdepasse)")]
CHARSETS = [("ISO_IR 100", "ISO_IR 100 — Latin-1 (Europe occidentale)"),
            ("ISO_IR 192", "ISO_IR 192 — UTF-8"),
            ("ISO_IR 6", "ISO_IR 6 — ASCII")]
INTERVALS = [(0, "Manuel"), (15, "15 s"), (30, "30 s"), (60, "1 min"), (120, "2 min"), (300, "5 min")]
SCOPES = [("today", "Examens du jour uniquement"), ("all", "Tous les examens planifiés")]

STYLE = """
QDialog { background: #1b2029; }
QWidget { color: #e6e9ef; font-family: 'Segoe UI'; font-size: 9pt; }
QTabWidget::pane { border: 1px solid #343c4c; border-radius: 6px; top: -1px; }
QTabBar::tab { background: #252c39; padding: 6px 14px; border: 1px solid #343c4c;
               border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #313a4b; }
QGroupBox { border: 1px solid #343c4c; border-radius: 6px; margin-top: 10px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #8a93a5; }
QLineEdit, QSpinBox, QComboBox { background: #11151c; border: 1px solid #343c4c; border-radius: 5px;
                                 padding: 4px 6px; min-height: 18px; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #4ea1ff; }
QComboBox QAbstractItemView { background: #11151c; selection-background-color: #34405a; }
QPushButton { background: #2d3545; border: 1px solid #3a4458; border-radius: 5px; padding: 5px 14px; }
QPushButton:hover { background: #34405a; }
QPushButton:default { border-color: #4ea1ff; }
QPushButton:disabled { color: #6b7485; }
#hint { color: #8a93a5; font-size: 8pt; }
"""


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


SERVICE_STATUS_TEXT = {
    "absent": ("Non installé", "#8a93a5"),
    "running": ("Installé — en cours d'exécution", "#3ccf6e"),
    "stopped": ("Installé — arrêté", "#f0a030"),
    "starting": ("Installé — démarrage…", "#4ea1ff"),
    "stopping": ("Installé — arrêt…", "#4ea1ff"),
    "unknown": ("État inconnu", "#e5484d"),
}


class TestThread(QThread):
    result = pyqtSignal(bool, str)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self):
        ok, msg = test_connection(self.cfg)
        self.result.emit(ok, msg)


def _combo(pairs, current) -> QComboBox:
    cb = QComboBox()
    for value, label in pairs:
        cb.addItem(label, value)
    idx = cb.findData(current)
    cb.setCurrentIndex(idx if idx >= 0 else 0)
    return cb


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setWordWrap(True)
    return lbl


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent: QWidget | None = None, managed: bool = False):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("WorklistPin — Paramètres")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(470)
        self.cfg = dict(cfg)
        self.managed = managed
        self.service_installed = False   # installé pendant cette ouverture du dialogue
        self.service_present = False     # service présent (état courant)
        self._test_thread: TestThread | None = None
        self._svc_thread: ServiceActionThread | None = None
        ae_validator = QRegularExpressionValidator(QRegularExpression(r"[A-Za-z0-9_\-\. ]{1,16}"))

        tabs = QTabWidget()

        # ------------------------------------------------------ Appareil
        dev = QWidget()
        f = QFormLayout(dev)
        self.room_name = QLineEdit(cfg.get("room_name", ""))
        self.room_name.setPlaceholderText("Radio Salle 1")
        self.modality = QComboBox()
        self.modality.setEditable(True)
        self.modality.addItems(MODALITIES)
        self.modality.setCurrentText(cfg.get("modality", "CR"))
        self.station_ae = QLineEdit(cfg.get("station_ae", ""))
        self.station_ae.setValidator(ae_validator)
        self.station_ae.setMaxLength(16)
        self.station_ae.setPlaceholderText("SALLE_RADIO_1")
        f.addRow("Nom affiché de la salle", self.room_name)
        f.addRow("Modalité", self.modality)
        f.addRow("AE Title de la station", self.station_ae)
        f.addRow(_hint("L'AE Title de la station est utilisé comme « Calling AE » pour la requête "
                       "C-FIND ; il doit être déclaré sur le serveur (ex. DicomModalities d'Orthanc)."))
        tabs.addTab(dev, "Appareil")

        # ------------------------------------------------------ Source
        src = QWidget()
        sv = QVBoxLayout(src)
        top = QFormLayout()
        self.source = _combo(SOURCES, cfg.get("source", "dicom"))
        top.addRow("Source de la worklist", self.source)
        sv.addLayout(top)
        self.stack = QStackedWidget()

        # DICOM
        dpage = QGroupBox("DICOM Modality Worklist")
        df = QFormLayout(dpage)
        self.dicom_host = QLineEdit(str(cfg.get("dicom_host", "")))
        self.dicom_host.setPlaceholderText("192.168.1.10")
        self.dicom_port = QSpinBox()
        self.dicom_port.setRange(1, 65535)
        self.dicom_port.setValue(int(cfg.get("dicom_port", 4242)))
        self.dicom_called_ae = QLineEdit(str(cfg.get("dicom_called_ae", "")))
        self.dicom_called_ae.setValidator(ae_validator)
        self.dicom_called_ae.setMaxLength(16)
        self.dicom_filter_modality = QCheckBox("Filtrer par modalité")
        self.dicom_filter_modality.setChecked(bool(cfg.get("dicom_filter_modality", True)))
        self.dicom_filter_ae = QCheckBox("Filtrer par AE Title de la station (Scheduled Station AE)")
        self.dicom_filter_ae.setChecked(bool(cfg.get("dicom_filter_ae", False)))
        self.fallback_charset = _combo(CHARSETS, cfg.get("fallback_charset", "ISO_IR 100"))
        df.addRow("Serveur (IP / nom)", self.dicom_host)
        df.addRow("Port", self.dicom_port)
        df.addRow("AE Title du serveur", self.dicom_called_ae)
        df.addRow("", self.dicom_filter_modality)
        df.addRow("", self.dicom_filter_ae)
        df.addRow("Encodage par défaut", self.fallback_charset)
        df.addRow(_hint("L'encodage par défaut ne s'applique que si le serveur n'indique pas "
                        "de Specific Character Set dans ses réponses."))
        self.stack.addWidget(dpage)

        # REST
        rpage = QGroupBox("API REST (JSON)")
        rf = QFormLayout(rpage)
        self.rest_url = QLineEdit(str(cfg.get("rest_url", "")))
        self.rest_url.setPlaceholderText("http://serveur/api/worklist?modality=CR")
        self.rest_auth = _combo(AUTH, cfg.get("rest_auth", "none"))
        token_row = QHBoxLayout()
        self.rest_token = QLineEdit(str(cfg.get("rest_token", "")))
        self.rest_token.setEchoMode(QLineEdit.EchoMode.Password)
        show = QPushButton("👁")
        show.setCheckable(True)
        show.setFixedWidth(34)
        show.toggled.connect(lambda on: self.rest_token.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        token_row.addWidget(self.rest_token)
        token_row.addWidget(show)
        self.rest_verify_ssl = QCheckBox("Vérifier le certificat HTTPS")
        self.rest_verify_ssl.setChecked(bool(cfg.get("rest_verify_ssl", True)))
        self.rest_filter_modality = QCheckBox("Filtrer aussi par modalité côté poste")
        self.rest_filter_modality.setChecked(bool(cfg.get("rest_filter_modality", False)))
        rf.addRow("URL endpoint", self.rest_url)
        rf.addRow("Authentification", self.rest_auth)
        rf.addRow("Token / clé API", token_row)
        rf.addRow("", self.rest_verify_ssl)
        rf.addRow("", self.rest_filter_modality)
        rf.addRow(_hint("Formats acceptés : liste JSON (ou {\"items\": [...]}) avec des champs "
                        "PatientName/PatientID/AccessionNumber… (DICOM JSON, format Orthanc ou "
                        "noms simples comme nom, prenom, ipp, ddn, examen)."))
        self.stack.addWidget(rpage)

        # Démo
        mpage = QGroupBox("Mode démo")
        QVBoxLayout(mpage).addWidget(_hint("Affiche des patients fictifs (avec accents) pour tester "
                                           "l'interface sans serveur."))
        self.stack.addWidget(mpage)
        sv.addWidget(self.stack)

        common = QFormLayout()
        self.date_scope = _combo(SCOPES, cfg.get("date_scope", "today"))
        self.timeout = QSpinBox()
        self.timeout.setRange(2, 120)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(int(cfg.get("timeout", 10)))
        common.addRow("Période", self.date_scope)
        common.addRow("Délai d'attente réseau", self.timeout)
        sv.addLayout(common)
        sv.addStretch(1)
        self.source.currentIndexChanged.connect(self._on_source)
        self._on_source()
        tabs.addTab(src, "Source worklist")

        # ------------------------------------------------------ Comportement
        beh = QWidget()
        bf = QFormLayout(beh)
        self.refresh_interval = _combo(INTERVALS, int(cfg.get("refresh_interval", 30)))
        self.side = _combo([("right", "Bord droit"), ("left", "Bord gauche")], cfg.get("side", "right"))
        op_row = QHBoxLayout()
        self.idle_opacity = QSlider(Qt.Orientation.Horizontal)
        self.idle_opacity.setRange(20, 100)
        self.idle_opacity.setValue(int(round(float(cfg.get("idle_opacity", 0.6)) * 100)))
        op_label = QLabel()
        op_label.setFixedWidth(40)
        self.idle_opacity.valueChanged.connect(lambda v: op_label.setText(f"{v} %"))
        op_label.setText(f"{self.idle_opacity.value()} %")
        op_row.addWidget(self.idle_opacity)
        op_row.addWidget(op_label)
        self.drawer_width = QSpinBox()
        self.drawer_width.setRange(300, 520)
        self.drawer_width.setSuffix(" px")
        self.drawer_width.setValue(int(cfg.get("drawer_width", 360)))
        self.auto_hide = QCheckBox("Replier automatiquement après une copie")
        self.auto_hide.setChecked(bool(cfg.get("auto_hide_after_copy", False)))
        self.hide_done = QCheckBox("Masquer les examens marqués « fait »")
        self.hide_done.setChecked(bool(cfg.get("hide_done", False)))
        self.start_with_windows = QCheckBox("Lancer au démarrage de Windows")
        self.start_with_windows.setChecked(bool(cfg.get("start_with_windows", False)))
        bf.addRow("Actualisation automatique", self.refresh_interval)
        bf.addRow("Position de l'onglet", self.side)
        bf.addRow("Opacité au repos", op_row)
        bf.addRow("Largeur du tiroir", self.drawer_width)
        bf.addRow("", self.auto_hide)
        bf.addRow("", self.hide_done)
        bf.addRow("", self.start_with_windows)

        svc = QGroupBox("Service Windows")
        sl = QVBoxLayout(svc)
        row = QHBoxLayout()
        self.svc_status = QLabel()
        self.btn_svc = QPushButton()
        self.btn_svc.clicked.connect(self._service_action)
        row.addWidget(self.svc_status, 1)
        row.addWidget(self.btn_svc)
        sl.addLayout(row)
        sl.addWidget(_hint("Le service démarre avec Windows (avant toute ouverture de session), "
                           "lance WorklistPin pour chaque utilisateur connecté et le relance "
                           "en cas de plantage. L'installation copie l'application dans "
                           "« Program Files » et demande les droits administrateur."))
        bf.addRow(svc)
        self._refresh_service_ui()
        tabs.addTab(beh, "Comportement")

        # ------------------------------------------------------ Bas
        self.btn_test = QPushButton("Tester la connexion")
        self.btn_test.clicked.connect(self._test)
        self.test_result = QLabel("")
        self.test_result.setWordWrap(True)
        self.test_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        test_row = QHBoxLayout()
        test_row.addWidget(self.btn_test, 0, Qt.AlignmentFlag.AlignTop)
        test_row.addWidget(self.test_result, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addLayout(test_row)
        lay.addWidget(buttons)

    # ------------------------------------------------------------------
    def _on_source(self) -> None:
        self.stack.setCurrentIndex(self.source.currentIndex())

    def values(self) -> dict:
        return {
            "room_name": self.room_name.text().strip() or "Radio",
            "modality": self.modality.currentText().strip().upper(),
            "station_ae": self.station_ae.text().strip().upper(),
            "source": self.source.currentData(),
            "dicom_host": self.dicom_host.text().strip(),
            "dicom_port": self.dicom_port.value(),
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
        }

    def _validate(self) -> str:
        v = self.values()
        if not v["modality"]:
            return "Indiquez la modalité de l'appareil."
        if v["source"] == "dicom":
            if not v["dicom_host"]:
                return "Indiquez l'adresse du serveur DICOM."
            if not v["dicom_called_ae"]:
                return "Indiquez l'AE Title du serveur."
            if not v["station_ae"]:
                return "Indiquez l'AE Title de la station (onglet Appareil)."
        if v["source"] == "rest" and not re.match(r"^https?://", v["rest_url"], re.I):
            return "L'URL de l'API doit commencer par http:// ou https://."
        return ""

    def _test(self) -> None:
        err = self._validate()
        if err:
            self._show_result(False, err)
            return
        self.btn_test.setEnabled(False)
        self.test_result.setStyleSheet("color: #4ea1ff;")
        self.test_result.setText("Test en cours…")
        cfg = dict(self.cfg)
        cfg.update(self.values())
        self._test_thread = TestThread(cfg)
        self._test_thread.result.connect(self._show_result)
        self._test_thread.finished.connect(lambda: self.btn_test.setEnabled(True))
        self._test_thread.start()

    def _show_result(self, ok: bool, msg: str) -> None:
        self.test_result.setStyleSheet(f"color: {'#3ccf6e' if ok else '#e5484d'};")
        self.test_result.setText(("✔ " if ok else "✖ ") + msg)

    # ------------------------------------------------------------------ service
    def _refresh_service_ui(self) -> None:
        from service_manager import is_frozen, service_status

        status = service_status()
        self.service_present = status != "absent"
        text, color = SERVICE_STATUS_TEXT.get(status, SERVICE_STATUS_TEXT["unknown"])
        self.svc_status.setText(f"● {text}")
        self.svc_status.setStyleSheet(f"color: {color};")
        self.btn_svc.setText("Désinstaller le service" if self.service_present else "Installer comme service")
        self.btn_svc.setEnabled(is_frozen())
        self.btn_svc.setToolTip("" if is_frozen() else "Disponible uniquement depuis WorklistPin.exe compilé.")
        # Le service remplace le lancement via la clé « Run » de l'utilisateur.
        self.start_with_windows.setEnabled(not self.service_present)
        if self.service_present:
            self.start_with_windows.setChecked(False)
            self.start_with_windows.setToolTip("Géré par le service Windows.")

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
        self.svc_status.setStyleSheet("color: #4ea1ff;")
        self.svc_status.setText("● Opération en cours (validez l'invite Windows)…")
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
        err = self._validate()
        if err:
            QMessageBox.warning(self, "WorklistPin", err)
            return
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
