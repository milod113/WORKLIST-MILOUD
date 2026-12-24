"""
Mini serveur DICOM Modality Worklist de test (pynetdicom).

    python tools/mwl_test_server.py [--port 4242] [--aet ORTHANC] [--charset "ISO_IR 100"]

Répond aux C-FIND MWL avec quelques patients accentués planifiés aujourd'hui
(filtrage simple par modalité et date), et aux C-ECHO.
"""
from __future__ import annotations

import argparse
from datetime import date

from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

PATIENTS = [
    ("LEFÈVRE^François", "100234", "19580412", "M", "A26001", "Thorax face + profil", "CR", "081500"),
    ("N'DIAYE^Aïssatou", "100871", "19910227", "F", "A26002", "Genou droit 2 incidences", "CR", "084500"),
    ("MÜLLER^Hélène", "101552", "20190803", "F", "A26003", "Poignet gauche", "DX", "091000"),
    ("GARCÍA^José", "099120", "19430130", "M", "A26004", "Bassin de face", "CR", "093000"),
    ("ŒHMICHEN^Gaëtan", "100045", "19770621", "M", "A26005", "Échographie abdominale", "US", "103000"),
]


def build_worklist(charset: str) -> list[Dataset]:
    today = date.today().strftime("%Y%m%d")
    out = []
    for i, (name, pid, dob, sex, acc, exam, mod, t) in enumerate(PATIENTS):
        ds = Dataset()
        ds.SpecificCharacterSet = charset
        ds.PatientName = name
        ds.PatientID = pid
        ds.PatientBirthDate = dob
        ds.PatientSex = sex
        ds.AccessionNumber = acc
        ds.RequestedProcedureDescription = exam
        ds.RequestedProcedureID = f"RP{i + 1:03d}"
        ds.StudyInstanceUID = f"1.2.826.0.1.3680043.10.999.{i + 1}"
        ds.ReferringPhysicianName = "MARTIN^Paul"
        ds.RequestedProcedurePriority = "STAT" if acc == "A26004" else "ROUTINE"
        sps = Dataset()
        sps.Modality = mod
        sps.ScheduledStationAETitle = "SALLE_RADIO_1"
        sps.ScheduledProcedureStepStartDate = today
        sps.ScheduledProcedureStepStartTime = t
        sps.ScheduledProcedureStepDescription = exam
        sps.ScheduledProcedureStepID = f"SPS{i + 1:03d}"
        sps.ScheduledProcedureStepStatus = "SCHEDULED"
        ds.ScheduledProcedureStepSequence = [sps]
        out.append(ds)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4242)
    ap.add_argument("--aet", default="ORTHANC")
    ap.add_argument("--charset", default="ISO_IR 100")
    args = ap.parse_args()
    worklist = build_worklist(args.charset)

    def on_find(event):
        q = event.identifier
        sps_q = q.ScheduledProcedureStepSequence[0] if "ScheduledProcedureStepSequence" in q else Dataset()
        mod = sps_q.get("Modality", "") or ""
        day = sps_q.get("ScheduledProcedureStepStartDate", "") or ""
        print(f"C-FIND de {event.assoc.requestor.ae_title} modality={mod!r} date={day!r}")
        for ds in worklist:
            sps = ds.ScheduledProcedureStepSequence[0]
            if mod and sps.Modality != mod:
                continue
            if day and sps.ScheduledProcedureStepStartDate != day:
                continue
            if event.is_cancelled:
                yield 0xFE00, None
                return
            yield 0xFF00, ds

    ae = AE(ae_title=args.aet)
    ae.add_supported_context(ModalityWorklistInformationFind)
    ae.add_supported_context(Verification)
    print(f"Serveur MWL de test : AE={args.aet} port={args.port} charset={args.charset} (Ctrl+C pour arrêter)")
    ae.start_server(("0.0.0.0", args.port), block=True,
                    evt_handlers=[(evt.EVT_C_FIND, on_find), (evt.EVT_C_ECHO, lambda e: 0x0000)])


if __name__ == "__main__":
    main()
