import logging
from typing import Any

from fastapi import APIRouter, Body

from app.response import fail, ok
from app.schemas.knowledge import (
    EtiologyDifferentiationRequest,
    EtiologyTheoryRequest,
    JingluoDifferentiationRequest,
    JingluoTheoryRequest,
    LiujingDifferentiationRequest,
    LiujingTheoryRequest,
    QixueDifferentiationRequest,
    QixueTheoryRequest,
    SymptomListRequest,
    ZangfuDifferentiationRequest,
    ZangfuTheoryRequest,
)
from app.services import (
    bagang,
    etiology,
    jingluo,
    liujing,
    qixue,
    reason_chain,
    sanjiao,
    weiqiyingxue,
    zangfu,
)

router = APIRouter(tags=["knowledge"])
logger = logging.getLogger(__name__)


def _dependency_error(tool_name: str, exc: Exception):
    # 不记录请求正文、连接地址或异常文本，避免患者信息与基础设施信息泄露。
    logger.error(
        "knowledge dependency failed: tool=%s error_type=%s",
        tool_name,
        type(exc).__name__,
    )
    return fail(
        "知识库查询服务暂时不可用",
        status_code=503,
        error_type="dependency_unavailable",
        meta={"tool": tool_name},
    )


def _meta(source_table: str, result_count: int, query: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_table": source_table,
        "result_count": result_count,
        "query": query,
    }


@router.post("/api/knowledge/reason")
def reason(params: dict[str, Any] = Body(...)):
    symptom_list = params.get("symptom_list")
    if not isinstance(symptom_list, list) or not symptom_list:
        return fail("症状列表不能为空", status_code=400)
    try:
        result = reason_chain.reason([str(x) for x in symptom_list])
        return ok("推理成功", **result)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("reason", exc)


@router.post("/api/knowledge/baGang/theory")
def get_theory(params: dict[str, Any] = Body(default={})):
    try:
        dimensions = params.get("dimensions") if isinstance(params.get("dimensions"), list) else None
        data = bagang.query_theory(dimensions)
        return ok("查询八纲理论成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("bagang_theory", exc)


@router.post("/api/knowledge/baGang/symptom-mapping")
def get_symptom_mapping(params: dict[str, Any] = Body(...)):
    symptom_list = params.get("symptom_list")
    if not isinstance(symptom_list, list) or not symptom_list:
        return fail("症状列表不能为空", status_code=400)
    try:
        data = bagang.query_symptom_mapping([str(x) for x in symptom_list])
        return ok("批量查询症状-八纲映射成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("bagang_symptom_mapping", exc)


@router.post("/api/knowledge/baGang/differentiation")
def get_differentiation(params: dict[str, Any] = Body(default={})):
    try:
        dimensions = params.get("dimensions") if isinstance(params.get("dimensions"), list) else None
        data = bagang.query_differentiation(dimensions)
        return ok("查询八纲鉴别规则成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("bagang_differentiation", exc)


@router.post("/api/knowledge/baGang/transformation")
def get_transformation(params: dict[str, Any] = Body(default={})):
    try:
        dimension = str(params["dimension"]) if params.get("dimension") is not None else None
        from_state = str(params["from_state"]) if params.get("from_state") is not None else None
        data = bagang.query_transformation(dimension, from_state)
        return ok("查询八纲转化规律成功", data=data)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("bagang_transformation", exc)


@router.post("/api/knowledge/etiology/classification")
def get_etiology_classification(params: SymptomListRequest):
    try:
        data = etiology.query_classification(params.symptom_list)
        meta = _meta(
            "etiology_classification",
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询病因分类证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("etiology_classification", exc)


@router.post("/api/knowledge/etiology/theory")
def get_etiology_theory(params: EtiologyTheoryRequest):
    try:
        data = etiology.query_theory(params.etiology_name)
        return ok(
            "查询病因基本理论成功",
            data=data,
            meta=_meta(
                "etiology_theory",
                len(data),
                {"etiology_name": params.etiology_name},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("etiology_theory", exc)


@router.post("/api/knowledge/etiology/differentiation")
def get_etiology_differentiation(params: EtiologyDifferentiationRequest):
    try:
        data = etiology.query_differentiation(params.etiology_a, params.etiology_b)
        return ok(
            "查询病因鉴别规则成功",
            data=data,
            meta=_meta(
                "etiology_differentiation",
                len(data),
                {"etiology_a": params.etiology_a, "etiology_b": params.etiology_b},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("etiology_differentiation", exc)


@router.post("/api/knowledge/qixue/classification")
def get_qixue_classification(params: SymptomListRequest):
    try:
        data = qixue.query_classification(params.symptom_list)
        meta = _meta(
            "qixue_symptom_mapping",
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询气血津液分类证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("qixue_classification", exc)


@router.post("/api/knowledge/qixue/theory")
def get_qixue_theory(params: QixueTheoryRequest):
    try:
        data = qixue.query_theory(params.factor_name)
        return ok(
            "查询气血津液基本理论成功",
            data=data,
            meta=_meta(
                "qixue_theory",
                len(data),
                {"factor_name": params.factor_name},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("qixue_theory", exc)


@router.post("/api/knowledge/qixue/differentiation")
def get_qixue_differentiation(params: QixueDifferentiationRequest):
    try:
        data = qixue.query_differentiation(params.factor_a, params.factor_b)
        return ok(
            "查询气血津液鉴别规则成功",
            data=data,
            meta=_meta(
                "qixue_differentiation",
                len(data),
                {"factor_a": params.factor_a, "factor_b": params.factor_b},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("qixue_differentiation", exc)


@router.post("/api/knowledge/zangfu/symptom-mapping")
def get_zangfu_symptom_mapping(params: SymptomListRequest):
    try:
        data = zangfu.query_symptom_mapping(params.symptom_list)
        meta = _meta(
            "zangfu_symptom_mapping",
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询脏腑症状映射证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("zangfu_symptom_mapping", exc)


@router.post("/api/knowledge/zangfu/theory")
def get_zangfu_theory(params: ZangfuTheoryRequest):
    try:
        data = zangfu.query_theory(params.zangfu_name)
        return ok(
            "查询脏腑基本理论成功",
            data=data,
            meta=_meta(
                "zangfu_theory",
                len(data),
                {"zangfu_name": params.zangfu_name},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("zangfu_theory", exc)


@router.post("/api/knowledge/zangfu/differentiation")
def get_zangfu_differentiation(params: ZangfuDifferentiationRequest):
    try:
        data = zangfu.query_differentiation(params.zangfu_a, params.zangfu_b)
        return ok(
            "查询脏腑鉴别规则成功",
            data=data,
            meta=_meta(
                "zangfu_differentiation",
                len(data),
                {"zangfu_a": params.zangfu_a, "zangfu_b": params.zangfu_b},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("zangfu_differentiation", exc)


@router.post("/api/knowledge/jingluo/symptom-mapping")
def get_jingluo_symptom_mapping(params: SymptomListRequest):
    try:
        data = jingluo.query_symptom_mapping(params.symptom_list)
        meta = _meta(
            "jingluo_symptom_mapping",
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["knowledge_mode"] = "database"
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok(
            "查询经络症状映射证据成功",
            data=data,
            meta=meta,
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("jingluo_symptom_mapping", exc)


@router.post("/api/knowledge/jingluo/theory")
def get_jingluo_theory(params: JingluoTheoryRequest):
    try:
        data = jingluo.query_theory(params.jingluo_name)
        meta = _meta(
            "jingluo_theory",
            len(data),
            {"jingluo_name": params.jingluo_name},
        )
        meta["knowledge_mode"] = "database"
        return ok(
            "查询经络基本理论成功",
            data=data,
            meta=meta,
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("jingluo_theory", exc)


@router.post("/api/knowledge/jingluo/differentiation")
def get_jingluo_differentiation(params: JingluoDifferentiationRequest):
    try:
        data = jingluo.query_differentiation(params.jingluo_a, params.jingluo_b)
        meta = _meta(
            "jingluo_differentiation",
            len(data),
            {"jingluo_a": params.jingluo_a, "jingluo_b": params.jingluo_b},
        )
        meta["knowledge_mode"] = "database"
        meta["evidence_semantics"] = "database_rule_without_numeric_score"
        return ok(
            "查询经络鉴别规则成功",
            data=data,
            meta=meta,
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("jingluo_differentiation", exc)


@router.post("/api/knowledge/liujing/symptom-mapping")
def get_liujing_symptom_mapping(params: SymptomListRequest):
    try:
        data = liujing.query_symptom_mapping(params.symptom_list)
        meta = _meta(
            "liujing_symptom_mapping",
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询六经症状映射证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("liujing_symptom_mapping", exc)


@router.post("/api/knowledge/liujing/theory")
def get_liujing_theory(params: LiujingTheoryRequest):
    try:
        data = liujing.query_theory(params.liujing_name)
        return ok(
            "查询六经基本理论成功",
            data=data,
            meta=_meta(
                "liujing_theory",
                len(data),
                {"liujing_name": params.liujing_name},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("liujing_theory", exc)


@router.post("/api/knowledge/liujing/differentiation")
def get_liujing_differentiation(params: LiujingDifferentiationRequest):
    try:
        data = liujing.query_differentiation(params.liujing_a, params.liujing_b)
        return ok(
            "查询六经鉴别规则成功",
            data=data,
            meta=_meta(
                "liujing_differentiation",
                len(data),
                {"liujing_a": params.liujing_a, "liujing_b": params.liujing_b},
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("liujing_differentiation", exc)


@router.post("/api/knowledge/weiqiyingxue/symptom-mapping")
def get_wqyx_symptom_mapping(params: SymptomListRequest):
    try:
        data = weiqiyingxue.query_symptom_mapping(params.symptom_list)
        meta = _meta(
            weiqiyingxue.SOURCE_TABLE,
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["knowledge_mode"] = "database"
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询卫气营血症状映射证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("wqyx_symptom_mapping", exc)


@router.post("/api/knowledge/sanjiao/symptom-mapping")
def get_sj_symptom_mapping(params: SymptomListRequest):
    try:
        data = sanjiao.query_symptom_mapping(params.symptom_list)
        meta = _meta(
            sanjiao.SOURCE_TABLE,
            len(data),
            {"symptom_list": params.symptom_list},
        )
        meta["knowledge_mode"] = "database"
        meta["evidence_semantics"] = "database_record_weight_not_diagnosis"
        return ok("查询三焦症状映射证据成功", data=data, meta=meta)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("sj_symptom_mapping", exc)
