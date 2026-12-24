"""
sounds.py — Sons d'alerte (sons système Windows, non bloquants).

    play("normal")             nouveau patient
    play("urgent", repeats=3)  urgence, répétée
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

# Alias des sons système Windows (Panneau de configuration > Son)
_ALIASES = {"normal": "SystemAsterisk", "urgent": "SystemHand"}
_GAP_MS = 1300  # délai entre deux répétitions


def _play_once(kind: str) -> None:
    if sys.platform == "win32":
        import winsound
        try:
            winsound.PlaySound(_ALIASES.get(kind, "SystemAsterisk"),
                               winsound.SND_ALIAS | winsound.SND_ASYNC)
            return
        except RuntimeError:
            pass  # pas de périphérique audio : bip de repli
    QApplication.beep()


def play(kind: str = "normal", repeats: int = 1) -> None:
    for i in range(max(1, int(repeats))):
        QTimer.singleShot(i * _GAP_MS, lambda k=kind: _play_once(k))
