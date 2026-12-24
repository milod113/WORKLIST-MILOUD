"""
config_manager.py — Configuration locale, cache hors-ligne et état "fait".

Tout est stocké dans un unique fichier SQLite :
  - mode portable : `worklistpin.db` à côté de l'exécutable (si ce fichier ou
    un fichier `portable.flag` existe déjà dans ce dossier) ;
  - sinon : %APPDATA%\\WorklistPin\\worklistpin.db
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

APP_NAME = "WorklistPin"
log = logging.getLogger(APP_NAME)

DEFAULTS: dict[str, Any] = {
    # --- Identité de l'appareil
    "room_name": "Radio Salle 1",
    "modality": "CR",
    "station_ae": "SALLE_RADIO_1",
    # --- Source : "dicom" | "rest" | "demo"
    "source": "demo",
    "date_scope": "today",          # "today" | "all"
    "timeout": 10,                  # secondes
    # DICOM MWL
    "dicom_host": "127.0.0.1",
    "dicom_port": 4242,
    "dicom_called_ae": "ORTHANC",
    "dicom_filter_modality": True,
    "dicom_filter_ae": False,
    "fallback_charset": "ISO_IR 100",
    # REST
    "rest_url": "http://127.0.0.1:8042/api/worklist?modality=CR",
    "rest_auth": "none",            # none | bearer | apikey | basic
    "rest_token": "",
    "rest_verify_ssl": True,
    "rest_filter_modality": False,
    # --- Comportement
    "refresh_interval": 30,         # 0 = manuel
    "side": "right",                # right | left
    "tab_y": -1,                    # -1 = position par défaut
    "screen_name": "",
    "idle_opacity": 0.6,
    "drawer_width": 360,
    "drawer_height": 760,
    "auto_hide_after_copy": False,
    "hide_done": False,
    "start_with_windows": False,
    # Format du nom copié : {nom} = NOM en majuscules, {prenom} = Prénom
    "name_format": "{nom} {prenom}",
    # --- Alertes à l'arrivée d'un nouveau patient
    "notify_new": True,
    "notify_duration": 10,          # secondes
    "sound_enabled": True,
    "urgent_repeats": 3,            # répétitions du son pour une urgence
    # --- Sécurité : empreinte PBKDF2 du mot de passe de la configuration ("" = libre)
    "settings_password": "",
    "configured": False,            # passe à True après le 1er enregistrement
}

DONE_RETENTION_DAYS = 7


def app_dir() -> Path:
    """Dossier de l'exécutable (PyInstaller) ou du script."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    base = app_dir()
    if (base / "worklistpin.db").exists() or (base / "portable.flag").exists():
        return base
    root = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
    root.mkdir(parents=True, exist_ok=True)
    return root


class ConfigManager:
    def __init__(self, db_path: str | os.PathLike | None = None):
        self.db_path = Path(db_path) if db_path else data_dir() / "worklistpin.db"
        self.data_dir = self.db_path.parent
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cache  (id INTEGER PRIMARY KEY CHECK (id = 1),
                                               fetched_at REAL NOT NULL, items TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS done   (key TEXT PRIMARY KEY, marked_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS progress (key TEXT PRIMARY KEY, marked_at REAL NOT NULL);
            """
        )
        self._conn.commit()
        self._values = dict(DEFAULTS)
        for key, raw in self._conn.execute("SELECT key, value FROM config"):
            try:
                self._values[key] = json.loads(raw)
            except ValueError:
                log.warning("Valeur de config illisible ignorée : %s", key)
        self.purge_done()

    # ------------------------------------------------------------------ config
    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, DEFAULTS.get(key, default))

    def all(self) -> dict[str, Any]:
        return dict(self._values)

    def set(self, key: str, value: Any) -> None:
        self.update({key: value})

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            for key, value in values.items():
                self._values[key] = value
                self._conn.execute(
                    "INSERT INTO config(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, json.dumps(value, ensure_ascii=False)),
                )
            self._conn.commit()

    # ------------------------------------------------------------------ cache
    def save_worklist_cache(self, items: list[dict], fetched_at: float | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO cache(id, fetched_at, items) VALUES(1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET fetched_at = excluded.fetched_at, items = excluded.items",
                (fetched_at or time.time(), json.dumps(items, ensure_ascii=False)),
            )
            self._conn.commit()

    def load_worklist_cache(self) -> tuple[list[dict], float | None]:
        row = self._conn.execute("SELECT fetched_at, items FROM cache WHERE id = 1").fetchone()
        if not row:
            return [], None
        try:
            return json.loads(row[1]), row[0]
        except ValueError:
            return [], None

    # ------------------------------------------------------------------ état "fait"
    def done_keys(self) -> set[str]:
        return {r[0] for r in self._conn.execute("SELECT key FROM done")}

    def set_done(self, key: str, done: bool) -> None:
        with self._lock:
            if done:
                self._conn.execute(
                    "INSERT OR REPLACE INTO done(key, marked_at) VALUES(?, ?)", (key, time.time())
                )
            else:
                self._conn.execute("DELETE FROM done WHERE key = ?", (key,))
            self._conn.commit()

    # ------------------------------------------------------------------ état "en cours"
    def progress_keys(self) -> set[str]:
        return {r[0] for r in self._conn.execute("SELECT key FROM progress")}

    def set_progress(self, key: str, active: bool) -> None:
        with self._lock:
            if active:
                self._conn.execute(
                    "INSERT OR REPLACE INTO progress(key, marked_at) VALUES(?, ?)", (key, time.time())
                )
            else:
                self._conn.execute("DELETE FROM progress WHERE key = ?", (key,))
            self._conn.commit()

    def purge_done(self, days: int = DONE_RETENTION_DAYS) -> None:
        limit = time.time() - days * 86400
        with self._lock:
            self._conn.execute("DELETE FROM done WHERE marked_at < ?", (limit,))
            self._conn.execute("DELETE FROM progress WHERE marked_at < ?", (limit,))
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


# ---------------------------------------------------------------------------
# Lancement au démarrage de Windows (clé Run de l'utilisateur courant)
# ---------------------------------------------------------------------------
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.exists() else exe
    return f'"{interpreter}" "{Path(__file__).resolve().with_name("main.py")}"'


def set_start_with_windows(enabled: bool) -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Disponible uniquement sous Windows."
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, f"Impossible de modifier le démarrage automatique : {exc}"
