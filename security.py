"""
security.py — Mot de passe de la configuration.

Le mot de passe n'est jamais enregistré : seule une empreinte salée PBKDF2-SHA256
(« sel:empreinte » en hexadécimal) est stockée dans la configuration.
"""
from __future__ import annotations

import hashlib
import hmac
import os

ITERATIONS = 200_000
MIN_LENGTH = 4


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, expected = stored.split(":")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), ITERATIONS)
    except (ValueError, AttributeError):
        return False  # empreinte illisible : on refuse
    return hmac.compare_digest(digest.hex(), expected)
