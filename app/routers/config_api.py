from fastapi import APIRouter, Query

from app.response import fail, ok
from app.services import config_svc

router = APIRouter(tags=["config"])


@router.get("/api/config/select")
def select_config(
    disease_id: str = Query(...),
    doctor_id: str = Query(...),
    type: str = Query(..., alias="type"),
):
    try:
        data = config_svc.select_config(disease_id, doctor_id, type)
        return ok("查询配置成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询配置失败: {exc}")


@router.get("/api/config/diseaseGroup")
def disease_group():
    try:
        data = config_svc.select_disease_group()
        return ok("查询疾病分组成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return fail(f"查询疾病分组失败: {exc}")
