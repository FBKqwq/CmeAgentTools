from typing import Any

from fastapi import APIRouter, Body, Query

from app.response import fail, ok
from app.services import consultation as consultation_svc

router = APIRouter(tags=["consultation"])


@router.get("/api/consultation/select")
def select_consultation(
    patient_id: str = Query(...),
    disease_id: str = Query(...),
    doctor_id: str = Query(...),
):
    try:
        data = consultation_svc.select_consultation(patient_id, disease_id, doctor_id)
        return ok("查询咨询成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询咨询失败: {exc}")


@router.get("/api/consultation/selectExpert")
def select_expert(
    records_id: str = Query(...),
    doctor_id: str = Query(...),
):
    try:
        data = consultation_svc.select_expert(records_id, doctor_id)
        return ok("查询专家问诊摘要成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询专家问诊摘要失败: {exc}")


@router.post("/api/consultation/update")
def update_consultation(params: dict[str, Any] = Body(...)):
    try:
        result = consultation_svc.update_consultation(params)
        return ok("更新咨询记录成功", **result)
    except Exception as exc:  # noqa: BLE001
        return fail(f"更新咨询记录失败: {exc}")


@router.post("/api/consultation/delete")
def delete_consultation(params: dict[str, Any] = Body(...)):
    try:
        patient_id = str(params["patient_id"])
        disease_id = str(params["disease_id"])
        data = consultation_svc.delete_consultation(patient_id, disease_id)
        return ok("删除咨询记录成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"删除咨询记录失败: {exc}")


@router.get("/api/records/select")
def select_records(records_id: str = Query(...)):
    try:
        data = consultation_svc.select_records(records_id)
        return ok("查询问诊记录成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询问诊记录失败: {exc}")


@router.post("/api/diagnosis/update")
def update_diagnosis(params: dict[str, Any] = Body(...)):
    try:
        result = consultation_svc.update_diagnosis(params)
        return ok("更新诊断成功", data=result)
    except Exception as exc:  # noqa: BLE001
        return fail(f"更新诊断失败: {exc}")


@router.post("/api/compare/diagnosis")
def compare_diagnosis(params: dict[str, Any] = Body(...)):
    try:
        records_id = str(params["records_id"])
        result = consultation_svc.compare_diagnosis(records_id)
        if not result.get("ok"):
            from fastapi.responses import JSONResponse

            return JSONResponse(
                content={"code": 1, "msg": result.get("msg", "对比分析失败")}
            )
        return ok(
            "对比分析成功",
            comparison_results=result["comparison_results"],
            expert_count=result["expert_count"],
        )
    except Exception as exc:  # noqa: BLE001
        return fail(f"对比诊断失败: {exc}")
