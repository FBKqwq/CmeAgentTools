"""患者相关：对齐 Java PatientSelect / PatientUpdate / PatientInited。"""

from __future__ import annotations

from typing import Any

from app import db


def select_patients() -> list[dict[str, Any]]:
    return db.query_list("SELECT * FROM patients")


def create_patient(name: str) -> dict[str, Any]:
    patient_id = db.execute_insert("INSERT INTO patients (name) VALUES (%s)", (name,))
    return {"patient_id": patient_id, "name": name}


def delete_patient(patient_id: str | int) -> int:
    return db.execute("DELETE FROM patients WHERE patient_id = %s", (patient_id,))


def init_patient(patient_id: str, disease_id: str, doctor_id: str) -> dict[str, Any]:
    """对齐 PatientInited：确保 consultation_records 与 expert_consultations 存在。"""
    rows = db.query_list(
        "SELECT records_id FROM consultation_records "
        "WHERE patient_id = %s AND disease_id = %s LIMIT 1",
        (patient_id, disease_id),
    )

    records_id: Any = None
    if rows:
        records_id = rows[0]["records_id"]
        rel = db.query_list(
            "SELECT * FROM expert_consultations "
            "WHERE records_id = %s AND doctor_id = %s LIMIT 1",
            (records_id, doctor_id),
        )
        if not rel:
            db.execute(
                "INSERT INTO expert_consultations (records_id, doctor_id) VALUES (%s, %s)",
                (records_id, doctor_id),
            )
    else:
        db.execute(
            "INSERT INTO consultation_records (patient_id, disease_id) VALUES (%s, %s)",
            (patient_id, disease_id),
        )
        again = db.query_list(
            "SELECT records_id FROM consultation_records "
            "WHERE patient_id = %s AND disease_id = %s LIMIT 1",
            (patient_id, disease_id),
        )
        records_id = again[0]["records_id"] if again else None
        if records_id is not None:
            db.execute(
                "INSERT INTO expert_consultations (records_id, doctor_id) VALUES (%s, %s)",
                (records_id, doctor_id),
            )

    return {"records_id": records_id, "patient_id": patient_id, "disease_id": disease_id}
