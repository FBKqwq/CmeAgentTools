from __future__ import annotations

import logging

from fastapi import APIRouter

from app import neo4j_db
from app.response import fail, ok
from app.schemas.diagnosis import (
    DiagnosisEvidenceRequest,
    DiagnosisFinalizeRequest,
)
from app.services import diagnosis

router = APIRouter(tags=["diagnosis"])
logger = logging.getLogger(__name__)


def _dependency_error(tool_name: str, exc: Exception):
    # 不记录患者快照、图谱地址、账号、口令或依赖异常正文。
    logger.error(
        "diagnosis dependency failed: tool=%s error_type=%s",
        tool_name,
        type(exc).__name__,
    )
    return fail(
        "诊断知识服务暂时不可用",
        status_code=503,
        error_type="dependency_unavailable",
        meta={"tool": tool_name, "clinical_review_required": True},
    )


@router.get("/api/knowledge/diagnosis/health")
def diagnosis_health():
    try:
        neo4j_db.verify_connectivity()
        return ok(
            "诊断图谱只读连接正常",
            data={"status": "ok", "database": "neo4j"},
        )
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("diagnosis_health", exc)


@router.post("/api/knowledge/diagnosis/evidence")
def diagnosis_evidence_search(params: DiagnosisEvidenceRequest):
    try:
        data = diagnosis.search_evidence(
            params.case_state,
            params.snapshot_version,
        )
        return ok("诊断证据检索完成", data=data)
    except diagnosis.DiagnosisDependencyError as exc:
        return _dependency_error("diagnosis_evidence_search", exc)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("diagnosis_evidence_search", exc)


@router.post("/api/knowledge/diagnosis/finalize")
def diagnosis_finalize(params: DiagnosisFinalizeRequest):
    try:
        data = diagnosis.finalize_diagnosis(
            params.case_state,
            params.snapshot_version,
            params.selection.model_dump(),
            params.review_results,
        )
        return ok("诊断图谱终审完成", data=data)
    except diagnosis.DiagnosisDependencyError as exc:
        return _dependency_error("diagnosis_finalize", exc)
    except Exception as exc:  # noqa: BLE001
        return _dependency_error("diagnosis_finalize", exc)
