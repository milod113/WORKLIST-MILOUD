"""
WorklistPin — point d'entrée.

    python main.py              lance l'application
    python main.py --settings   ouvre directement les paramètres

Exe compilé uniquement (voir service_manager.py) :
    WorklistPin.exe --install-service | --uninstall-service [--quiet]
    WorklistPin.exe --service    (lancé par le gestionnaire de services)
    WorklistPin.exe --agent      (interface lancée par le service)
"""
from __future__ import annotations

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QLockFile, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from config_manager import APP_NAME, ConfigManager

log = logging.getLogger(APP_NAME)


def setup_logging(config: ConfigManager) -> None:
    handler = RotatingFileHandler(config.data_dir / "worklistpin.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    if not getattr(sys, "frozen", False):
        log.addHandler(logging.StreamHandler())


def install_excepthook() -> None:
    # Sans ce hook, PyQt6 termine le programme à la moindre exception dans un slot.
    def hook(exc_type, exc, tb):
        log.error("Exception non gérée :\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = hook


def main() -> int:
    argv = sys.argv[1:]
    # --- Modes sans interface (service Windows, installation) -------------
    if "--service" in argv:
        from service_manager import run_service_dispatcher
        return run_service_dispatcher()
    if "--install-service" in argv or "--uninstall-service" in argv:
        from service_manager import run_cli
        return run_cli("install" if "--install-service" in argv else "uninstall", argv)

    from service_manager import EXIT_ALREADY_RUNNING
    managed = "--agent" in argv  # lancé par le service

    if sys.platform == "win32":
        import ctypes
        try:  # icône propre dans la barre des tâches / zone de notification
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WorklistPin.App")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    config = ConfigManager()
    setup_logging(config)
    install_excepthook()

    lock = QLockFile(str(config.data_dir / "worklistpin.lock"))
    if not lock.tryLock(200):
        if managed:  # une instance tourne déjà : le service réessaiera plus tard
            return EXIT_ALREADY_RUNNING
        QMessageBox.information(None, APP_NAME, "WorklistPin est déjà lancé sur ce poste\n"
                                                "(voir l'onglet sur le bord de l'écran ou l'icône près de l'horloge).")
        return 0

    from ui_drawer import Controller

    log.info("Démarrage%s — base : %s", " (via le service)" if managed else "", config.db_path)
    controller = Controller(config, managed=managed)
    if "--settings" in sys.argv or not config.get("configured"):
        QTimer.singleShot(400, controller.open_settings)

    code = app.exec()
    config.close()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
