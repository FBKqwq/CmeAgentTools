from __future__ import annotations

import logging

from fastapi import APIRouter

from app import neo4j_db
from app.response import fail, ok
from app.schemas.prescription import (
    PrescriptionCandidateRequest,
    PrescriptionFinalizeRequest,
)
from app.services import prescription

router = APIRouter(tags=["prescription"])
logger = logging.getLogger(__name__)


def _dependency_error(tool_name: str, exc: Exception):
    # 严禁记录患者快照、连接串、账号、口令和依赖异常正文。
    logger.error(
        "prescription dependency failed: tool=%s error_type=%s",
        tool_name,
        type(exc).__name__,
    )
    return fail(
        "开方知识服务暂时不可用",
        status_code=503,
        error_type="dependency_unavailable",
        meta={"tool": tool_name, "usage_scope": "internal_test_only"},
    )


@router.get("/api/knowledge/prescription/health")
def prescription_health():
    try:
        neo4j_db.verify_connectivity()
        return ok(
            "Neo4j 只读连接正常",
            data={"status": "ok", "database": "neo4j"},
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("prescription_health", exc)


@router.post("/api/knowledge/prescription/candidates")
def prescription_candidate_search(params: PrescriptionCandidateRequest):
    try:
        data = prescription.search_candidates(params.case_state, params.diagnosis)
        return ok("开方候选检索完成", data=data)
    except prescription.PrescriptionDependencyError as exc:
        return _dependency_error("prescription_candidate_search", exc)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("prescription_candidate_search", exc)


@router.post("/api/knowledge/prescription/finalize")
def prescription_finalize(params: PrescriptionFinalizeRequest):
    try:
        data = prescription.finalize_prescription(
            params.case_state,
            params.diagnosis,
            params.selection.model_dump(),
        )
        return ok("开方终审完成", data=data)
    except prescription.PrescriptionDependencyError as exc:
        return _dependency_error("prescription_finalize", exc)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("prescription_finalize", exc)
