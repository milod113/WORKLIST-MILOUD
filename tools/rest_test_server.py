"""
Mini API REST JSON de test.

    python tools/rest_test_server.py [--port 8099] [--token secret]

Endpoints :
    GET /api/worklist?modality=CR   → format "simple" (clés françaises)
    GET /api/worklist-dicom         → format DICOM JSON (PS3.18)
Avec --token, l'en-tête  Authorization: Bearer <token>  est exigé.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TODAY = date.today().isoformat()
SIMPLE = [
    {"nom": "LEFÈVRE", "prenom": "François", "ipp": "100234", "ddn": "1958-04-12", "sexe": "H",
     "accession": "A26001", "examen": "Thorax face + profil", "modality": "CR",
     "scheduled_datetime": f"{TODAY}T08:15:00"},
    {"nom": "N'DIAYE", "prenom": "Aïssatou", "ipp": "100871", "ddn": "27/02/1991", "sexe": "F",
     "accession": "A26002", "examen": "Genou droit", "modality": "CR", "urgence": "oui",
     "scheduled_datetime": f"{TODAY}T08:45:00"},
    {"nom": "MÜLLER", "prenom": "Hélène", "ipp": "101552", "ddn": "2019-08-03", "sexe": "F",
     "accession": "A26003", "examen": "Échographie hanche", "modality": "US",
     "scheduled_datetime": f"{TODAY}T09:10:00"},
]
DICOM_JSON = [
    {
        "00100010": {"vr": "PN", "Value": [{"Alphabetic": "GARCÍA^José"}]},
        "00100020": {"vr": "LO", "Value": ["099120"]},
        "00100030": {"vr": "DA", "Value": ["19430130"]},
        "00100040": {"vr": "CS", "Value": ["M"]},
        "00080050": {"vr": "SH", "Value": ["A26004"]},
        "00321060": {"vr": "LO", "Value": ["Bassin de face"]},
        "00400100": {"vr": "SQ", "Value": [{
            "00080060": {"vr": "CS", "Value": ["CR"]},
            "00400002": {"vr": "DA", "Value": [TODAY.replace("-", "")]},
            "00400003": {"vr": "TM", "Value": ["093000"]},
        }]},
    }
]


def make_handler(token: str):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if token and self.headers.get("Authorization") != f"Bearer {token}":
                return self._send(401, {"error": "unauthorized"})
            url = urlparse(self.path)
            if url.path == "/api/worklist":
                mod = parse_qs(url.query).get("modality", [""])[0].upper()
                items = [i for i in SIMPLE if not mod or i["modality"] == mod]
                return self._send(200, {"items": items})
            if url.path == "/api/worklist-dicom":
                return self._send(200, DICOM_JSON)
            return self._send(404, {"error": "not found"})

        def _send(self, code, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--token", default="")
    args = ap.parse_args()
    print(f"API de test : http://127.0.0.1:{args.port}/api/worklist?modality=CR (Ctrl+C pour arrêter)")
    ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.token)).serve_forever()


if __name__ == "__main__":
    main()
