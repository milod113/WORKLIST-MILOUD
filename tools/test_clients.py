"""
Tests rapides des clients (sans interface) contre les serveurs de test.

    python tools/test_clients.py
Lance lui-même tools/mwl_test_server.py (Latin-1 puis UTF-8) et tools/rest_test_server.py.
"""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from worklist_client import (compute_age, fetch_worklist, format_date_fr,  # noqa: E402
                             normalize_priority, normalize_time, test_connection)


def start(script: str, *args: str) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, str(ROOT / "tools" / script), *args],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    return p


def check(cond: bool, label: str) -> None:
    print(("  OK   " if cond else "  FAIL ") + label)
    if not cond:
        global failures
        failures += 1


failures = 0
print("Utilitaires")
check(format_date_fr("19580412") == "12/04/1958", "date DICOM → JJ/MM/AAAA")
check(compute_age("20000101", date(2026, 12, 23)) == "26 ans", "âge en années")
check(compute_age("20260301", date(2026, 12, 23)) == "9 mois", "âge en mois")
check(normalize_time("081500.000") == "081500" and normalize_time("2026-12-23T8:05") == "080500", "heures")
check([normalize_priority(v) for v in ("STAT", "high", "Urgent", "oui", "1", "ROUTINE", "non", "")]
      == ["STAT", "HIGH", "STAT", "STAT", "STAT", "ROUTINE", "", ""], "priorités / urgence")

base = {"modality": "CR", "station_ae": "SALLE_RADIO_1", "dicom_host": "127.0.0.1",
        "dicom_called_ae": "ORTHANC", "date_scope": "today", "timeout": 5,
        "dicom_filter_modality": True, "fallback_charset": "ISO_IR 100"}

for charset, port in (("ISO_IR 100", 11112), ("ISO_IR 192", 11113)):
    print(f"DICOM MWL ({charset})")
    srv = start("mwl_test_server.py", "--port", str(port), "--charset", charset)
    try:
        cfg = dict(base, source="dicom", dicom_port=port)
        items = fetch_worklist(cfg)
        check(len(items) == 3, f"3 examens CR (reçu {len(items)})")
        names = {i.last_name: i for i in items}
        check("LEFÈVRE" in names and names["LEFÈVRE"].first_name == "François", "accents décodés")
        check("N'DIAYE" in names and names["N'DIAYE"].first_name == "Aïssatou", "tréma décodé")
        check(names["LEFÈVRE"].accession == "A26001" and names["LEFÈVRE"].time_display == "08:15", "accession/heure")
        check(names["GARCÍA"].urgent and not names["LEFÈVRE"].urgent, "priorité STAT → urgence")
        ok, msg = test_connection(cfg)
        check(ok, f"test de connexion : {msg}")
        ok, msg = test_connection(dict(cfg, dicom_called_ae="MAUVAIS"))
        print(f"         (mauvais AE, pynetdicom accepte tout AE appelé par défaut) → {ok} {msg}")
    finally:
        srv.terminate()

print("DICOM serveur absent")
ok, msg = test_connection(dict(base, source="dicom", dicom_port=11999))
check(not ok and "injoignable" in msg, msg)

print("REST")
srv = start("rest_test_server.py", "--port", "8099", "--token", "secret")
try:
    cfg = dict(base, source="rest", rest_url="http://127.0.0.1:8099/api/worklist?modality=CR",
               rest_auth="bearer", rest_token="secret")
    items = fetch_worklist(cfg)
    check(len(items) == 2, f"2 examens CR (reçu {len(items)})")
    it = items[0]
    check(it.last_name == "LEFÈVRE" and it.sex == "M" and it.birth_date == "19580412"
          and it.time_display == "08:15", f"mapping clés françaises ({it})")
    check(items[1].birth_date == "19910227", "DDN au format JJ/MM/AAAA")
    check(items[1].urgent and not items[0].urgent, "champ « urgence: oui » → urgence")
    ok, msg = test_connection(dict(cfg, rest_token="faux"))
    check(not ok and "401" in msg, msg)
    items = fetch_worklist(dict(cfg, rest_url="http://127.0.0.1:8099/api/worklist-dicom"))
    check(len(items) == 1 and items[0].first_name == "José" and items[0].exam == "Bassin de face",
          "format DICOM JSON")
finally:
    srv.terminate()

print("Démo")
demo = fetch_worklist(dict(base, source="demo"))
check(len(demo) == 7, "7 patients fictifs")
check(sum(i.urgent for i in demo) == 1, "1 urgence dans la démo")
ids = {}
for i in demo:
    ids.setdefault(i.identity, set()).add(i.patient_id)
check(any(len(v) > 1 for v in ids.values()), "un homonyme (MÜLLER Hélène / MULLER Helene)")

print(f"\n{'Tous les tests passent.' if not failures else f'{failures} échec(s).'}")
sys.exit(1 if failures else 0)
