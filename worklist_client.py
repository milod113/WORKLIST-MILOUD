"""
worklist_client.py — Récupération de la Modality Worklist.

Trois sources possibles (clé de config "source") :
  - "dicom" : C-FIND Modality Worklist via pynetdicom (Orthanc, PACS/RIS...)
  - "rest"  : GET HTTP renvoyant du JSON (Orthanc, MediOffice, API maison...)
  - "demo"  : données fictives pour tester l'interface sans serveur

Toutes les fonctions publiques sont bloquantes : elles sont appelées depuis un
QThread par l'interface.
"""
from __future__ import annotations

import logging
import re
import socket
import unicodedata
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime
from typing import Any, Iterable

log = logging.getLogger("WorklistPin")


class WorklistError(Exception):
    """Erreur affichable telle quelle à l'utilisateur (message en français)."""


# ===========================================================================
# Modèle
# ===========================================================================
@dataclass
class WorklistItem:
    last_name: str = ""
    first_name: str = ""
    patient_id: str = ""
    birth_date: str = ""          # YYYYMMDD
    sex: str = ""
    accession: str = ""
    exam: str = ""
    modality: str = ""
    scheduled_date: str = ""      # YYYYMMDD
    scheduled_time: str = ""      # HHMMSS
    station_ae: str = ""
    status: str = ""
    study_uid: str = ""
    requested_procedure_id: str = ""
    referring: str = ""
    priority: str = ""            # STAT | HIGH | MEDIUM | ROUTINE | LOW (normalisé)

    # --- affichage -------------------------------------------------------
    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.last_name.upper(), self.first_name) if p)

    @property
    def birth_date_display(self) -> str:
        return format_date_fr(self.birth_date)

    @property
    def age_display(self) -> str:
        return compute_age(self.birth_date)

    @property
    def sex_display(self) -> str:
        return {"M": "M", "F": "F", "O": "Autre"}.get(self.sex.upper()[:1], self.sex)

    @property
    def time_display(self) -> str:
        t = self.scheduled_time
        return f"{t[:2]}:{t[2:4]}" if len(t) >= 4 else ""

    @property
    def date_display(self) -> str:
        return format_date_fr(self.scheduled_date)

    @property
    def urgent(self) -> bool:
        return self.priority in URGENT_PRIORITIES

    @property
    def identity(self) -> str:
        """Nom + prénom normalisés (sans accents, casse, espaces) pour repérer les homonymes."""
        return " ".join(strip_accents(f"{self.last_name} {self.first_name}").casefold().split())

    @property
    def key(self) -> str:
        """Identifiant stable pour l'état local "fait"."""
        if self.accession:
            return f"ACC:{self.accession}"
        if self.study_uid:
            return f"UID:{self.study_uid}"
        return f"PID:{self.patient_id}|{self.scheduled_date}|{self.scheduled_time}|{self.exam}"

    def search_text(self) -> str:
        return strip_accents(
            " ".join((self.last_name, self.first_name, self.patient_id, self.accession, self.exam))
        ).lower()

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "WorklistItem":
        names = {f.name for f in fields(cls)}
        return cls(**{k: str(v) for k, v in d.items() if k in names and v is not None})


# ===========================================================================
# Utilitaires dates / noms / encodage
# ===========================================================================
def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_date(value: Any) -> str:
    """Accepte YYYYMMDD, YYYY-MM-DD[...], DD/MM/YYYY → renvoie YYYYMMDD ou ''."""
    s = str(value or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{8}", s):
        return s
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return "".join(m.groups())
    m = re.match(r"(\d{2})[/.](\d{2})[/.](\d{4})", s)
    if m:
        return m.group(3) + m.group(2) + m.group(1)
    m = re.match(r"(\d{8})", s)  # ex. DICOM DT "20261223143000"
    return m.group(1) if m else ""


def normalize_time(value: Any) -> str:
    """Accepte HHMMSS[.ffff], HHMM, HH:MM[:SS], ISO datetime → renvoie HHMMSS ou ''."""
    s = str(value or "").strip()
    if not s:
        return ""
    if "T" in s:
        s = s.split("T", 1)[1]
    m = re.match(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        return f"{int(m.group(1)):02d}{m.group(2)}{m.group(3) or '00'}"
    m = re.match(r"(\d{2})(\d{2})(\d{2})?", s)
    if m:
        return f"{m.group(1)}{m.group(2)}{m.group(3) or '00'}"
    return ""


def format_date_fr(yyyymmdd: str) -> str:
    d = normalize_date(yyyymmdd)
    return f"{d[6:8]}/{d[4:6]}/{d[:4]}" if d else ""


def compute_age(yyyymmdd: str, ref: date | None = None) -> str:
    d = normalize_date(yyyymmdd)
    if not d:
        return ""
    try:
        born = date(int(d[:4]), int(d[4:6]), int(d[6:8]))
    except ValueError:
        return ""
    ref = ref or date.today()
    months = (ref.year - born.year) * 12 + (ref.month - born.month) - (1 if ref.day < born.day else 0)
    if months < 0:
        return ""
    if months < 1:
        return f"{(ref - born).days} j"
    if months < 24:
        return f"{months} mois"
    return f"{months // 12} ans"


def normalize_sex(value: Any) -> str:
    s = strip_accents(str(value or "")).strip().upper()
    mapping = {"M": "M", "MALE": "M", "H": "M", "HOMME": "M", "MASCULIN": "M",
               "F": "F", "FEMALE": "F", "FEMME": "F", "FEMININ": "F", "O": "O", "OTHER": "O"}
    return mapping.get(s, s[:1] if s else "")


URGENT_PRIORITIES = ("STAT", "HIGH")
_PRIORITY_MAP = {
    "STAT": "STAT", "URGENT": "STAT", "URGENCE": "STAT", "U": "STAT", "EMERGENCY": "STAT",
    "OUI": "STAT", "YES": "STAT", "TRUE": "STAT", "1": "STAT", "VRAI": "STAT",
    "HIGH": "HIGH", "HAUTE": "HIGH", "ELEVEE": "HIGH", "PRIORITAIRE": "HIGH",
    "MEDIUM": "MEDIUM", "MOYENNE": "MEDIUM", "NORMAL": "ROUTINE", "NORMALE": "ROUTINE",
    "ROUTINE": "ROUTINE", "LOW": "LOW", "BASSE": "LOW",
    "NON": "", "NO": "", "FALSE": "", "0": "", "FAUX": "",
}


def normalize_priority(value: Any) -> str:
    """Priorité DICOM (0040,1003) ou champ « urgence » d'une API → STAT/HIGH/MEDIUM/ROUTINE/LOW/''."""
    s = strip_accents(str(value or "")).strip().upper()
    return _PRIORITY_MAP.get(s, s if s in URGENT_PRIORITIES else "")


def split_person_name(pn: Any) -> tuple[str, str]:
    """'DUPONT^Jean^^^=...' → ('DUPONT', 'Jean')."""
    s = str(pn or "").strip()
    if "=" in s:  # on garde le groupe alphabétique
        s = s.split("=", 1)[0]
    if "^" in s:
        parts = s.split("^")
        return parts[0].strip(), (parts[1] if len(parts) > 1 else "").strip()
    return s, ""


# ===========================================================================
# Conversion DICOM Dataset → WorklistItem
# ===========================================================================
def item_from_dataset(ds, fallback_charset: str = "ISO_IR 100") -> WorklistItem:
    from pydicom.dataset import Dataset

    # Si le serveur n'a pas indiqué de jeu de caractères, on applique celui
    # configuré AVANT de lire les éléments (pydicom décode à la volée).
    if not ds.get("SpecificCharacterSet") and fallback_charset:
        ds.SpecificCharacterSet = fallback_charset

    def g(d, keyword: str) -> str:
        try:
            v = d.get(keyword, "")
        except Exception as exc:  # valeur mal encodée : on n'arrête pas tout
            log.warning("Lecture %s impossible : %s", keyword, exc)
            return ""
        if v is None:
            return ""
        if isinstance(v, (list, tuple)) or v.__class__.__name__ == "MultiValue":
            v = "\\".join(str(x) for x in v)
        return str(v).strip()

    sps = Dataset()
    seq = ds.get("ScheduledProcedureStepSequence")
    if seq:
        sps = seq[0]

    last, first = split_person_name(g(ds, "PatientName"))
    return WorklistItem(
        last_name=last,
        first_name=first,
        patient_id=g(ds, "PatientID"),
        birth_date=normalize_date(g(ds, "PatientBirthDate")),
        sex=g(ds, "PatientSex").upper(),
        accession=g(ds, "AccessionNumber"),
        exam=g(ds, "RequestedProcedureDescription") or g(sps, "ScheduledProcedureStepDescription"),
        modality=g(sps, "Modality") or g(ds, "Modality"),
        scheduled_date=normalize_date(g(sps, "ScheduledProcedureStepStartDate")),
        scheduled_time=normalize_time(g(sps, "ScheduledProcedureStepStartTime")),
        station_ae=g(sps, "ScheduledStationAETitle"),
        status=g(sps, "ScheduledProcedureStepStatus"),
        study_uid=g(ds, "StudyInstanceUID"),
        requested_procedure_id=g(ds, "RequestedProcedureID"),
        referring=split_person_name(g(ds, "ReferringPhysicianName"))[0],
        priority=normalize_priority(g(ds, "RequestedProcedurePriority")
                                    or g(sps, "ScheduledProcedureStepPriority")),
    )


# ===========================================================================
# Client DICOM C-FIND MWL
# ===========================================================================
class DicomMwlClient:
    def __init__(self, cfg: dict):
        self.host = str(cfg.get("dicom_host", "")).strip()
        self.port = int(cfg.get("dicom_port", 104))
        self.called_ae = str(cfg.get("dicom_called_ae", "")).strip()[:16]
        self.calling_ae = (str(cfg.get("station_ae", "")).strip() or "WORKLISTPIN")[:16]
        self.modality = str(cfg.get("modality", "")).strip().upper()
        self.filter_modality = bool(cfg.get("dicom_filter_modality", True))
        self.filter_ae = bool(cfg.get("dicom_filter_ae", False))
        self.today_only = cfg.get("date_scope", "today") == "today"
        self.timeout = float(cfg.get("timeout", 10))
        self.fallback_charset = cfg.get("fallback_charset") or "ISO_IR 100"
        if not self.host:
            raise WorklistError("Adresse du serveur DICOM non renseignée.")
        if not self.called_ae:
            raise WorklistError("AE Title du serveur non renseigné.")

    # ---------------------------------------------------------------------
    def _check_tcp(self) -> None:
        try:
            with socket.create_connection((self.host, self.port), timeout=min(self.timeout, 5)):
                pass
        except OSError as exc:
            raise WorklistError(
                f"Serveur injoignable {self.host}:{self.port} ({exc.__class__.__name__}). "
                "Vérifiez l'adresse IP, le port et le pare-feu."
            ) from exc

    def _associate(self, with_mwl: bool = True):
        from pynetdicom import AE
        from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

        self._check_tcp()
        ae = AE(ae_title=self.calling_ae)
        ae.acse_timeout = self.timeout
        ae.dimse_timeout = self.timeout
        ae.network_timeout = self.timeout
        ae.connection_timeout = self.timeout
        ae.add_requested_context(Verification)
        if with_mwl:
            ae.add_requested_context(ModalityWorklistInformationFind)
        assoc = ae.associate(self.host, self.port, ae_title=self.called_ae)
        if assoc.is_established:
            return assoc
        if assoc.is_rejected:
            raise WorklistError(
                f"Association refusée par le serveur. Vérifiez l'AE Title du serveur "
                f"(« {self.called_ae} ») et que l'AE Title de la station (« {self.calling_ae} ») "
                "est déclaré côté serveur."
            )
        if assoc.is_aborted:
            raise WorklistError("Association interrompue par le serveur (abort).")
        raise WorklistError("Pas de réponse DICOM du serveur (timeout de l'association).")

    def _query(self):
        from pydicom.dataset import Dataset

        ds = Dataset()
        for kw in (
            "PatientName", "PatientID", "PatientBirthDate", "PatientSex",
            "AccessionNumber", "RequestedProcedureDescription", "RequestedProcedureID",
            "StudyInstanceUID", "ReferringPhysicianName", "RequestedProcedurePriority",
        ):
            setattr(ds, kw, "")
        sps = Dataset()
        sps.Modality = self.modality if (self.filter_modality and self.modality) else ""
        sps.ScheduledStationAETitle = self.calling_ae if self.filter_ae else ""
        sps.ScheduledProcedureStepStartDate = date.today().strftime("%Y%m%d") if self.today_only else ""
        sps.ScheduledProcedureStepStartTime = ""
        sps.ScheduledProcedureStepDescription = ""
        sps.ScheduledProcedureStepID = ""
        sps.ScheduledProcedureStepStatus = ""
        ds.ScheduledProcedureStepSequence = [sps]
        return ds

    # ---------------------------------------------------------------------
    def echo(self) -> None:
        assoc = self._associate(with_mwl=False)
        try:
            status = assoc.send_c_echo()
            if not status or status.Status != 0x0000:
                raise WorklistError("Le serveur a répondu au C-ECHO avec une erreur.")
        finally:
            assoc.release()

    def fetch(self) -> list[WorklistItem]:
        from pynetdicom.sop_class import ModalityWorklistInformationFind

        assoc = self._associate()
        items: list[WorklistItem] = []
        try:
            mwl_uid = ModalityWorklistInformationFind
            if not any(cx.abstract_syntax == mwl_uid for cx in assoc.accepted_contexts):
                raise WorklistError(
                    "Le serveur n'accepte pas la Modality Worklist (C-FIND MWL). "
                    "Vérifiez que le plugin/service Worklist est activé."
                )
            for status, identifier in assoc.send_c_find(self._query(), mwl_uid):
                if not status:
                    raise WorklistError("Connexion perdue ou timeout pendant la requête C-FIND.")
                code = status.Status
                if code in (0xFF00, 0xFF01):
                    if identifier is not None:
                        try:
                            items.append(item_from_dataset(identifier, self.fallback_charset))
                        except Exception as exc:
                            log.warning("Réponse MWL ignorée : %s", exc)
                elif code == 0x0000:
                    break
                else:
                    raise WorklistError(f"Le serveur a renvoyé une erreur C-FIND (statut 0x{code:04X}).")
        finally:
            if assoc.is_established:
                assoc.release()
        return items


# ===========================================================================
# Client REST / JSON
# ===========================================================================
_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("patientname", "name", "nomcomplet", "fullname", "patientfullname"),
    "last": ("patientlastname", "lastname", "familyname", "nom", "nomnaissance", "surname"),
    "first": ("patientfirstname", "firstname", "givenname", "prenom"),
    "pid": ("patientid", "ipp", "idpatient", "patientidentifier", "pid"),
    "birth": ("patientbirthdate", "birthdate", "dateofbirth", "dob", "datenaissance", "ddn"),
    "sex": ("patientsex", "sex", "sexe", "gender"),
    "acc": ("accessionnumber", "accession", "accessionno", "numeroacces"),
    "exam": ("requestedproceduredescription", "scheduledprocedurestepdescription",
             "examen", "exam", "examdescription", "procedure", "proceduredescription",
             "studydescription", "description", "acte", "libelle"),
    "modality": ("modality", "modalite"),
    "datetime": ("scheduleddatetime", "scheduledat", "datetime", "datetimeexamen", "start"),
    "date": ("scheduledprocedurestepstartdate", "scheduleddate", "date", "dateexamen"),
    "time": ("scheduledprocedurestepstarttime", "scheduledtime", "time", "heure", "heureexamen"),
    "station": ("scheduledstationaetitle", "stationaetitle", "aetitle", "stationae", "station"),
    "status": ("scheduledprocedurestepstatus", "status", "statut", "state"),
    "uid": ("studyinstanceuid", "studyuid"),
    "rpid": ("requestedprocedureid",),
    "referring": ("referringphysicianname", "referringphysician", "prescripteur", "medecin"),
    "priority": ("requestedprocedurepriority", "priority", "priorite", "urgence", "urgent",
                 "isurgent", "emergency"),
}
_LIST_KEYS = ("items", "worklist", "worklists", "data", "results", "entries", "exams", "examens", "records")
_DICOM_TAG = re.compile(r"^[0-9A-Fa-f]{8}$")
_ORTHANC_TAG = re.compile(r"^[0-9A-Fa-f]{4},[0-9A-Fa-f]{4}$")


def _norm_key(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", strip_accents(str(k)).lower())


def _orthanc_full_to_simple(value: Any) -> Any:
    """Format Orthanc `?full` : {"0010,0010": {"Name": "PatientName", "Value": ...}}."""
    if isinstance(value, dict) and value and all(_ORTHANC_TAG.match(k) for k in value):
        out = {}
        for tag, v in value.items():
            if isinstance(v, dict):
                out[v.get("Name") or tag] = _orthanc_full_to_simple(v.get("Value"))
        return out
    if isinstance(value, list):
        return [_orthanc_full_to_simple(v) for v in value]
    return value


def _flatten(record: dict) -> dict[str, Any]:
    """Aplatit l'enregistrement : les sous-objets / 1er élément des listes d'objets
    sont fusionnés avec une priorité plus faible que les clés de 1er niveau."""
    flat: dict[str, Any] = {}

    def walk(obj: dict, depth: int):
        nested = []
        for k, v in obj.items():
            if isinstance(v, dict):
                if "Alphabetic" in v:  # PN façon DICOM JSON
                    flat.setdefault(_norm_key(k), v["Alphabetic"])
                else:
                    nested.append(v)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                nested.append(v[0])
            else:
                flat.setdefault(_norm_key(k), v)
        if depth < 3:
            for sub in nested:
                walk(sub, depth + 1)

    walk(record, 0)
    return flat


def item_from_mapping(record: dict) -> WorklistItem:
    flat = _flatten(record)

    def pick(field: str) -> str:
        for alias in _ALIASES[field]:
            v = flat.get(alias)
            if v not in (None, "", []):
                if isinstance(v, list):
                    v = v[0]
                return str(v).strip()
        return ""

    last, first = pick("last"), pick("first")
    if not last:
        last, first2 = split_person_name(pick("name"))
        first = first or first2
    dt = pick("datetime")
    return WorklistItem(
        last_name=last,
        first_name=first,
        patient_id=pick("pid"),
        birth_date=normalize_date(pick("birth")),
        sex=normalize_sex(pick("sex")),
        accession=pick("acc"),
        exam=pick("exam"),
        modality=pick("modality").upper(),
        scheduled_date=normalize_date(pick("date")) or normalize_date(dt),
        scheduled_time=normalize_time(pick("time")) or (normalize_time(dt) if "T" in dt or ":" in dt else ""),
        station_ae=pick("station"),
        status=pick("status"),
        study_uid=pick("uid"),
        requested_procedure_id=pick("rpid"),
        referring=split_person_name(pick("referring"))[0],
        priority=normalize_priority(pick("priority")),
    )


def _extract_records(data: Any) -> list:
    data = _orthanc_full_to_simple(data)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k, v in data.items():
            if _norm_key(k) in _LIST_KEYS and isinstance(v, list):
                return v
        return [data]  # un seul enregistrement
    raise WorklistError("Réponse JSON inattendue (ni liste ni objet).")


def parse_rest_payload(data: Any) -> list[WorklistItem]:
    items: list[WorklistItem] = []
    for rec in _extract_records(data):
        if not isinstance(rec, dict):
            continue
        try:
            if rec and all(_DICOM_TAG.match(k) for k in rec):  # DICOM JSON (PS3.18)
                from pydicom.dataset import Dataset

                items.append(item_from_dataset(Dataset.from_json(rec), "ISO_IR 192"))
            else:
                items.append(item_from_mapping(rec))
        except Exception as exc:
            log.warning("Enregistrement JSON ignoré : %s", exc)
    return items


class RestClient:
    def __init__(self, cfg: dict):
        self.url = str(cfg.get("rest_url", "")).strip()
        self.auth_mode = cfg.get("rest_auth", "none")
        self.token = str(cfg.get("rest_token", ""))
        self.verify = bool(cfg.get("rest_verify_ssl", True))
        self.timeout = float(cfg.get("timeout", 10))
        if not re.match(r"^https?://", self.url, re.I):
            raise WorklistError("URL de l'API invalide (doit commencer par http:// ou https://).")

    def fetch(self) -> list[WorklistItem]:
        import requests

        headers = {"Accept": "application/json"}
        auth = None
        if self.token:
            if self.auth_mode == "bearer":
                headers["Authorization"] = f"Bearer {self.token}"
            elif self.auth_mode == "apikey":
                headers["X-API-Key"] = self.token
            elif self.auth_mode == "basic":
                user, _, pwd = self.token.partition(":")
                auth = (user, pwd)
        try:
            resp = requests.get(self.url, headers=headers, auth=auth,
                                timeout=self.timeout, verify=self.verify)
        except requests.exceptions.SSLError as exc:
            raise WorklistError("Erreur de certificat SSL (décochez « Vérifier le certificat » si "
                                "le serveur utilise un certificat auto-signé).") from exc
        except requests.exceptions.Timeout as exc:
            raise WorklistError(f"Le serveur n'a pas répondu dans les {self.timeout:.0f} s.") from exc
        except requests.exceptions.ConnectionError as exc:
            raise WorklistError("Serveur injoignable. Vérifiez l'URL, le réseau et le pare-feu.") from exc
        except requests.exceptions.RequestException as exc:
            raise WorklistError(f"Erreur HTTP : {exc}") from exc

        if resp.status_code in (401, 403):
            raise WorklistError(f"Accès refusé (HTTP {resp.status_code}) : vérifiez le token / la clé API.")
        if resp.status_code == 404:
            raise WorklistError("Endpoint introuvable (HTTP 404) : vérifiez l'URL.")
        if resp.status_code >= 400:
            raise WorklistError(f"Le serveur a renvoyé l'erreur HTTP {resp.status_code}.")
        try:
            data = resp.json()
        except ValueError as exc:
            raise WorklistError("La réponse du serveur n'est pas du JSON valide.") from exc
        return parse_rest_payload(data)


# ===========================================================================
# Source démo
# ===========================================================================
def demo_items(cfg: dict) -> list[WorklistItem]:
    today = date.today().strftime("%Y%m%d")
    mod = str(cfg.get("modality", "CR")).upper() or "CR"
    rows = [
        ("LEFÈVRE", "François", "100234", "19580412", "M", "A26001", "Thorax face + profil", "081500"),
        ("N'DIAYE", "Aïssatou", "100871", "19910227", "F", "A26002", "Genou droit 2 incidences", "084500"),
        ("MÜLLER", "Hélène", "101552", "20190803", "F", "A26003", "Poignet gauche", "091000"),
        ("GARCÍA", "José", "099120", "19430130", "M", "A26004", "Bassin de face", "093000"),
        ("BENOÎT", "Chloé", "102004", "20240915", "F", "A26005", "Abdomen sans préparation", "100000"),
        ("ŒHMICHEN", "Gaëtan", "100045", "19770621", "M", "A26006", "Rachis lombaire F+P", "103000"),
        # homonyme de MÜLLER Hélène (autre patiente : autre ID, autre date de naissance)
        ("MULLER", "Helene", "103310", "19650514", "F", "A26007", "Cheville droite", "110000"),
    ]
    urgent = {"A26004"}  # GARCÍA José : urgence
    return [
        WorklistItem(last_name=l, first_name=f, patient_id=pid, birth_date=b, sex=s,
                     accession=acc, exam=exam, modality=mod, scheduled_date=today,
                     scheduled_time=t, station_ae=cfg.get("station_ae", ""), status="SCHEDULED",
                     priority="STAT" if acc in urgent else "ROUTINE")
        for l, f, pid, b, s, acc, exam, t in rows
    ]


# ===========================================================================
# API publique
# ===========================================================================
def _post_filter(items: Iterable[WorklistItem], cfg: dict) -> list[WorklistItem]:
    out = list(items)
    if cfg.get("source") == "rest":
        mod = str(cfg.get("modality", "")).upper()
        if cfg.get("rest_filter_modality") and mod:
            out = [i for i in out if not i.modality or i.modality.upper() == mod]
        if cfg.get("date_scope") == "today":
            today = date.today().strftime("%Y%m%d")
            out = [i for i in out if not i.scheduled_date or i.scheduled_date == today]
    out.sort(key=lambda i: (i.scheduled_date or "99999999", i.scheduled_time or "999999", i.last_name))
    return out


def fetch_worklist(cfg: dict) -> list[WorklistItem]:
    source = cfg.get("source", "dicom")
    if source == "dicom":
        items = DicomMwlClient(cfg).fetch()
    elif source == "rest":
        items = RestClient(cfg).fetch()
    elif source == "demo":
        items = demo_items(cfg)
    else:
        raise WorklistError(f"Source inconnue : {source}")
    return _post_filter(items, cfg)


def test_connection(cfg: dict) -> tuple[bool, str]:
    """Renvoie (succès, message clair)."""
    try:
        source = cfg.get("source", "dicom")
        if source == "dicom":
            client = DicomMwlClient(cfg)
            client.echo()
            n = len(_post_filter(client.fetch(), cfg))
            return True, f"Connexion DICOM OK (C-ECHO + C-FIND) — {n} examen(s) trouvé(s)."
        n = len(fetch_worklist(cfg))
        if source == "demo":
            return True, f"Mode démo — {n} examen(s) fictif(s)."
        return True, f"Connexion API OK — {n} examen(s) trouvé(s)."
    except WorklistError as exc:
        return False, str(exc)
    except Exception as exc:  # erreur inattendue : on la montre quand même
        log.exception("Test de connexion")
        return False, f"Erreur inattendue : {exc.__class__.__name__}: {exc}"
