from typing import Any

from fastapi import APIRouter, Body

from app.response import fail, ok
from app.services import patient as patient_svc

router = APIRouter(tags=["patient"])


@router.get("/api/patient/select")
def select_patients():
    try:
        return ok("查询患者成功", data=patient_svc.select_patients())
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询患者失败: {exc}")


@router.post("/api/patient/create")
def create_patient(params: dict[str, Any] = Body(...)):
    try:
        name = str(params["name"])
        data = patient_svc.create_patient(name)
        return ok("创建患者成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"创建患者失败: {exc}")


@router.post("/api/patient/delete")
def delete_patient(params: dict[str, Any] = Body(...)):
    try:
        patient_id = params["patient_id"]
        data = patient_svc.delete_patient(patient_id)
        return ok("删除患者成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"删除患者失败: {exc}")


@router.post("/api/patient/inite")
def init_patient(params: dict[str, Any] = Body(...)):
    try:
        patient_id = str(params["patient_id"])
        disease_id = str(params["disease_id"])
        doctor_id = str(params["doctor_id"])
        result = patient_svc.init_patient(patient_id, disease_id, doctor_id)
        return ok(f"初始化患者流程成功：{patient_id}", **result)
    except Exception as exc:  # noqa: BLE001
        return fail(f"初始化患者流程失败: {exc}")
