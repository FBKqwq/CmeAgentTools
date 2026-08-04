from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from pymysql.err import IntegrityError

from app import db
from app.schemas.session_state import (
    ALL_STAGE_KEYS,
    PAYLOAD_MODELS,
    CloseSessionPayload,
    InitializePayload,
    PatientPatch,
    RecordAnswerPayload,
    RecordQuestionPayload,
    RollbackStagePayload,
    SessionStateRequest,
    UpdateOrchestrationPayload,
    UpdatePatientPayload,
    UpdateStagePayload,
)

MAX_STATE_BYTES = 1024 * 1024
MAX_STAGE_COMMIT_HISTORY = 20
ROW_COLUMNS = (
    "session_id, patient_id, records_id, current_stage, status, state_json, "
    "version, created_at, updated_at"
)


@dataclass
class SessionStateError(Exception):
    status_code: int
    error_type: str
    message: str
    meta: dict[str, Any] | None = None

    def __str__(self) -> str:
        return self.message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _decode_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("invalid state_json")


def _orchestration_defaults() -> dict[str, Any]:
    return {
        "round": 0,
        "no_progress_count": 0,
        "last_route": None,
        "candidate_experts": [],
        "review_request": None,
        "route_history": [],
        "admission_history": [],
        "review_history": [],
        "expert_result_refs": [],
    }


def _ensure_state_defaults(state: dict[str, Any]) -> dict[str, Any]:
    orchestration = state.setdefault("orchestration", {})
    for key, value in _orchestration_defaults().items():
        orchestration.setdefault(key, copy.deepcopy(value))

    for stage in state.get("stages", {}).values():
        if not isinstance(stage, dict):
            continue
        stage.setdefault("commit_no", 0)
        stage.setdefault("commit_history", [])
        stage.setdefault("rollback_history", [])
    return state


def _persisted_state(state: dict[str, Any]) -> dict[str, Any]:
    _ensure_state_defaults(state)
    persisted = {
        "patient": state["patient"],
        "stage_order": state["stage_order"],
        "stages": state["stages"],
        "total_question_count": state["total_question_count"],
        "orchestration": state["orchestration"],
    }
    for key in ("closed_at", "close_reason", "close_details"):
        if key in state:
            persisted[key] = state[key]
    return persisted


def _serialize_state(state: dict[str, Any]) -> str:
    serialized = json.dumps(
        _persisted_state(state),
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    if len(serialized.encode("utf-8")) > MAX_STATE_BYTES:
        raise SessionStateError(
            422,
            "state_too_large",
            "会话状态不能超过 1MB",
        )
    return serialized


def _row_to_state(row: dict[str, Any]) -> dict[str, Any]:
    state = _ensure_state_defaults(_decode_json(row.get("state_json")))
    state.update(
        {
            "session_id": row.get("session_id"),
            "patient_id": row.get("patient_id"),
            "records_id": row.get("records_id"),
            "current_stage": row.get("current_stage"),
            "status": row.get("status"),
            "version": int(row.get("version") or 0),
            "created_at": _iso(row.get("created_at")),
            "updated_at": _iso(row.get("updated_at")),
        }
    )
    return state


def _fetch_row(cur, session_id: str, *, for_update: bool) -> dict[str, Any] | None:
    suffix = " FOR UPDATE" if for_update else ""
    cur.execute(
        f"SELECT {ROW_COLUMNS} FROM agent_session_state "
        f"WHERE session_id = %s LIMIT 1{suffix}",
        (session_id,),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def _validate_payload(operation: str, payload: dict[str, Any] | None):
    model = PAYLOAD_MODELS.get(operation)
    if model is None:
        return None
    try:
        return model.model_validate(payload or {})
    except ValidationError as exc:
        errors = [
            {
                "loc": list(item.get("loc", ())),
                "msg": item.get("msg"),
                "type": item.get("type"),
            }
            for item in exc.errors(include_input=False)
        ]
        raise SessionStateError(
            422,
            "validation_error",
            "操作参数校验失败",
            {"errors": errors},
        ) from None


def _initial_state(payload: InitializePayload, now: str) -> dict[str, Any]:
    limits = {item.stage_key: item.question_limit for item in payload.stages}
    stages: dict[str, dict[str, Any]] = {}
    for stage_key in ALL_STAGE_KEYS:
        is_bagang = stage_key == "bagang"
        stages[stage_key] = {
            "stage_key": stage_key,
            "status": "in_progress" if is_bagang else "pending",
            "question_limit": limits[stage_key],
            "asked_count": 0,
            "questions": [],
            "is_clear": False,
            "conclusion": None,
            "evidence": [],
            "uncertainty": [],
            "revision": 1,
            "conclusion_history": [],
            "commit_no": 0,
            "commit_history": [],
            "rollback_history": [],
            "started_at": now if is_bagang else None,
            "completed_at": None,
            "updated_at": now,
        }
    return {
        "patient": payload.patient.model_dump(mode="json"),
        "stage_order": list(ALL_STAGE_KEYS),
        "stages": stages,
        "total_question_count": 0,
        "orchestration": _orchestration_defaults(),
        "current_stage": "bagang",
        "status": "active",
    }


def _stage(state: dict[str, Any], stage_key: str) -> dict[str, Any]:
    stage = state.get("stages", {}).get(stage_key)
    if not isinstance(stage, dict):
        raise SessionStateError(422, "unknown_stage", "阶段不存在")
    return stage


def _has_pending_question(stage: dict[str, Any]) -> bool:
    return any(item.get("status") == "pending" for item in stage.get("questions", []))


def _update_patient(
    state: dict[str, Any],
    payload: UpdatePatientPayload,
    _now_value: str,
) -> tuple[str | None, int | None, list[str], int | None]:
    patient = state["patient"]
    patch: PatientPatch = payload.patient_patch
    changes = patch.model_dump(mode="json", exclude_unset=True)
    for key, value in changes.items():
        patient[key] = value
    return None, None, [f"patient.{key}" for key in changes], None


def _record_question(
    state: dict[str, Any],
    payload: RecordQuestionPayload,
    now: str,
) -> tuple[str, int, list[str], int]:
    stage = _stage(state, payload.stage_key)
    if stage.get("status") != "in_progress" or state.get("current_stage") != payload.stage_key:
        raise SessionStateError(409, "stage_not_active", "只能在当前进行中的阶段提问")
    if _has_pending_question(stage):
        raise SessionStateError(409, "pending_question_exists", "当前阶段仍有待回答问题")
    asked_count = int(stage.get("asked_count") or 0)
    question_limit = int(stage.get("question_limit") or 0)
    if asked_count >= question_limit:
        raise SessionStateError(
            409,
            "question_limit_reached",
            "当前阶段已达到提问上限",
            {"stage_key": payload.stage_key, "question_limit": question_limit},
        )
    question_no = asked_count + 1
    stage.setdefault("questions", []).append(
        {
            "question_no": question_no,
            "question": payload.question,
            "answer": None,
            "result": None,
            "status": "pending",
            "asked_at": now,
            "answered_at": None,
        }
    )
    stage["asked_count"] = question_no
    stage["updated_at"] = now
    state["total_question_count"] = int(state.get("total_question_count") or 0) + 1
    return (
        payload.stage_key,
        question_no,
        [
            f"stages.{payload.stage_key}.questions",
            f"stages.{payload.stage_key}.asked_count",
            "total_question_count",
        ],
        question_no,
    )


def _record_answer(
    state: dict[str, Any],
    payload: RecordAnswerPayload,
    now: str,
) -> tuple[str, int, list[str], int]:
    stage = _stage(state, payload.stage_key)
    question = next(
        (
            item
            for item in stage.get("questions", [])
            if int(item.get("question_no") or 0) == payload.question_no
        ),
        None,
    )
    if question is None:
        raise SessionStateError(404, "question_not_found", "未找到对应问题")
    if question.get("status") != "pending":
        raise SessionStateError(409, "question_already_answered", "该问题已经回答")
    question.update(
        {
            "answer": payload.answer,
            "result": payload.result,
            "status": "answered",
            "answered_at": now,
        }
    )
    stage["updated_at"] = now
    return (
        payload.stage_key,
        payload.question_no,
        [f"stages.{payload.stage_key}.questions.{payload.question_no}"],
        payload.question_no,
    )


def _validate_conclusion(stage_key: str, payload: UpdateStagePayload) -> None:
    if payload.is_clear is None:
        raise SessionStateError(422, "clarity_required", "完成阶段必须提供 is_clear")
    if payload.is_clear:
        if not isinstance(payload.conclusion, dict) or not payload.conclusion:
            raise SessionStateError(422, "conclusion_required", "明确阶段必须提供结构化结论")
        if stage_key == "bagang":
            required = {
                "surface_interior",
                "cold_heat",
                "deficiency_excess",
                "yin_yang",
            }
            missing = [key for key in required if not payload.conclusion.get(key)]
            if missing:
                raise SessionStateError(
                    422,
                    "incomplete_bagang_conclusion",
                    "八纲结论缺少必填维度",
                    {"missing_fields": sorted(missing)},
                )
    else:
        if payload.conclusion is not None:
            raise SessionStateError(422, "conclusion_not_allowed", "未明确时 conclusion 必须为 null")
        if not payload.uncertainty:
            raise SessionStateError(422, "uncertainty_required", "未明确完成时必须记录 uncertainty")


def _find_expert_result_ref(
    state: dict[str, Any],
    result_id: str,
) -> dict[str, Any] | None:
    orchestration = _ensure_state_defaults(state)["orchestration"]
    return next(
        (
            item
            for item in orchestration.get("expert_result_refs", [])
            if item.get("result_id") == result_id
        ),
        None,
    )


def _capture_stage_checkpoint(
    stage: dict[str, Any],
    *,
    now: str,
    expert_result_id: str | None,
) -> dict[str, Any]:
    stage_before = copy.deepcopy(stage)
    stage_before.pop("commit_history", None)
    stage_before.pop("rollback_history", None)
    commit_no = int(stage.get("commit_no") or 0) + 1
    checkpoint = {
        "commit_no": commit_no,
        "committed_at": now,
        "expert_result_id": expert_result_id,
        "stage_before": stage_before,
    }
    history = stage.setdefault("commit_history", [])
    history.append(checkpoint)
    if len(history) > MAX_STAGE_COMMIT_HISTORY:
        del history[:-MAX_STAGE_COMMIT_HISTORY]
    stage["commit_no"] = commit_no
    return checkpoint


def _update_stage(
    state: dict[str, Any],
    payload: UpdateStagePayload,
    now: str,
) -> tuple[str, int | None, list[str], int | None]:
    stage = _stage(state, payload.stage_key)
    old_status = str(stage.get("status"))
    new_status = payload.status
    allowed = {
        "pending": {"pending", "in_progress", "completed", "skipped", "blocked"},
        "in_progress": {"in_progress", "completed", "skipped", "blocked"},
        "blocked": {"blocked", "in_progress", "skipped"},
        "completed": {"in_progress"},
        "skipped": {"in_progress"},
    }
    if new_status not in allowed.get(old_status, set()):
        raise SessionStateError(
            409,
            "invalid_stage_transition",
            "阶段状态流转不合法",
            {"from": old_status, "to": new_status},
        )

    if new_status == "in_progress":
        if payload.is_clear not in (None, False) or payload.conclusion is not None:
            raise SessionStateError(422, "conclusion_not_allowed", "进行中阶段不能填写结论")
        current_stage = state.get("current_stage")
        if current_stage not in (None, payload.stage_key):
            raise SessionStateError(
                409,
                "another_stage_in_progress",
                "已有其他阶段正在进行",
                {"current_stage": current_stage},
            )
        if old_status in {"completed", "skipped"}:
            if not payload.reason:
                raise SessionStateError(422, "reopen_reason_required", "重新进入阶段必须提供 reason")
            stage.setdefault("conclusion_history", []).append(
                {
                    "revision": stage.get("revision"),
                    "status": old_status,
                    "is_clear": stage.get("is_clear"),
                    "conclusion": stage.get("conclusion"),
                    "evidence": stage.get("evidence", []),
                    "uncertainty": stage.get("uncertainty", []),
                    "completed_at": stage.get("completed_at"),
                    "reopen_reason": payload.reason,
                }
            )
            stage["revision"] = int(stage.get("revision") or 1) + 1
            stage["is_clear"] = False
            stage["conclusion"] = None
            stage["expert_result_id"] = None
            stage["uncertainty"] = []
            stage["completed_at"] = None
        elif old_status == "blocked" and not payload.reason:
            raise SessionStateError(422, "resume_reason_required", "恢复阻塞阶段必须提供 reason")
        stage["status"] = "in_progress"
        stage["started_at"] = now
        state["current_stage"] = payload.stage_key

    elif new_status == "completed":
        if state.get("current_stage") not in (None, payload.stage_key):
            raise SessionStateError(409, "stage_not_active", "不能完成非当前阶段")
        if _has_pending_question(stage):
            raise SessionStateError(409, "pending_question_exists", "存在待回答问题，不能完成阶段")
        _validate_conclusion(payload.stage_key, payload)
        if payload.expert_result_id:
            result_ref = _find_expert_result_ref(state, payload.expert_result_id)
            if result_ref is None:
                raise SessionStateError(
                    409,
                    "expert_result_not_found",
                    "专家原始结果引用尚未登记",
                    {"expert_result_id": payload.expert_result_id},
                )
            if result_ref.get("agent") != payload.stage_key:
                raise SessionStateError(
                    409,
                    "expert_result_stage_mismatch",
                    "专家原始结果所属专家与提交阶段不一致",
                    {
                        "expert_result_id": payload.expert_result_id,
                        "result_agent": result_ref.get("agent"),
                        "stage_key": payload.stage_key,
                    },
                )
        _capture_stage_checkpoint(
            stage,
            now=now,
            expert_result_id=payload.expert_result_id,
        )
        stage["status"] = "completed"
        stage["is_clear"] = bool(payload.is_clear)
        stage["conclusion"] = payload.conclusion
        stage["expert_result_id"] = payload.expert_result_id
        stage["completed_at"] = now
        if state.get("current_stage") == payload.stage_key:
            state["current_stage"] = None

    elif new_status in {"skipped", "blocked"}:
        if not payload.reason:
            raise SessionStateError(422, "stage_reason_required", "跳过或阻塞阶段必须提供 reason")
        if new_status == "skipped" and _has_pending_question(stage):
            raise SessionStateError(409, "pending_question_exists", "存在待回答问题，不能跳过阶段")
        if payload.is_clear not in (None, False) or payload.conclusion is not None:
            raise SessionStateError(422, "conclusion_not_allowed", "非完成阶段不能填写结论")
        stage["status"] = new_status
        stage["is_clear"] = False
        stage["conclusion"] = None
        stage["last_reason"] = payload.reason
        if state.get("current_stage") == payload.stage_key:
            state["current_stage"] = None

    else:
        if payload.is_clear not in (None, False) or payload.conclusion is not None:
            raise SessionStateError(422, "conclusion_not_allowed", "待处理阶段不能填写结论")
        stage["status"] = "pending"

    if payload.evidence is not None:
        stage["evidence"] = payload.evidence
    if payload.uncertainty is not None:
        stage["uncertainty"] = payload.uncertainty

    stage["updated_at"] = now
    return (
        payload.stage_key,
        None,
        [
            f"stages.{payload.stage_key}.status",
            f"stages.{payload.stage_key}.conclusion",
            "current_stage",
        ],
        None,
    )


def _rollback_stage(
    state: dict[str, Any],
    payload: RollbackStagePayload,
    now: str,
) -> tuple[str, int | None, list[str], int | None]:
    stage = _stage(state, payload.stage_key)
    if stage.get("status") != "completed":
        raise SessionStateError(
            409,
            "stage_not_committed",
            "只能回滚已经提交完成的阶段",
            {"stage_key": payload.stage_key, "status": stage.get("status")},
        )
    current_stage = state.get("current_stage")
    if current_stage not in (None, payload.stage_key):
        raise SessionStateError(
            409,
            "another_stage_in_progress",
            "其他阶段正在进行，不能回滚已提交阶段",
            {"current_stage": current_stage},
        )

    commit_history = copy.deepcopy(stage.get("commit_history") or [])
    checkpoint = next(
        (
            item
            for item in reversed(commit_history)
            if not item.get("rolled_back_at")
        ),
        None,
    )
    if checkpoint is None or not isinstance(checkpoint.get("stage_before"), dict):
        raise SessionStateError(
            409,
            "rollback_checkpoint_not_found",
            "未找到可回滚的阶段提交检查点",
            {"stage_key": payload.stage_key},
        )

    commit_no = int(checkpoint.get("commit_no") or 0)
    if (
        payload.expected_commit_no is not None
        and payload.expected_commit_no != commit_no
    ):
        raise SessionStateError(
            409,
            "commit_conflict",
            "阶段提交序号冲突，请重新读取快照后再回滚",
            {"current_commit_no": commit_no},
        )

    checkpoint["rolled_back_at"] = now
    checkpoint["rollback_reason"] = payload.reason
    restored = copy.deepcopy(checkpoint["stage_before"])
    prior_rollbacks = copy.deepcopy(stage.get("rollback_history") or [])
    prior_rollbacks.append(
        {
            "commit_no": commit_no,
            "rolled_back_at": now,
            "reason": payload.reason,
            "expert_result_id": checkpoint.get("expert_result_id"),
            "restored_status": restored.get("status"),
        }
    )
    if len(prior_rollbacks) > MAX_STAGE_COMMIT_HISTORY:
        del prior_rollbacks[:-MAX_STAGE_COMMIT_HISTORY]

    restored["commit_no"] = max(int(stage.get("commit_no") or 0), commit_no)
    restored["commit_history"] = commit_history[-MAX_STAGE_COMMIT_HISTORY:]
    restored["rollback_history"] = prior_rollbacks
    restored["revision"] = max(
        int(stage.get("revision") or 1),
        int(restored.get("revision") or 1),
    ) + 1
    restored["last_reason"] = payload.reason
    restored["updated_at"] = now
    state["stages"][payload.stage_key] = restored
    state["current_stage"] = (
        payload.stage_key if restored.get("status") == "in_progress" else None
    )
    return (
        payload.stage_key,
        None,
        [
            f"stages.{payload.stage_key}",
            f"stages.{payload.stage_key}.commit_history",
            f"stages.{payload.stage_key}.rollback_history",
            "current_stage",
        ],
        None,
    )


def _append_history(items: list[dict[str, Any]], item: dict[str, Any]) -> None:
    items.append(item)


def _update_orchestration(
    state: dict[str, Any],
    payload: UpdateOrchestrationPayload,
    now: str,
) -> tuple[str | None, int | None, list[str], int | None]:
    orchestration = _ensure_state_defaults(state)["orchestration"]
    current_round = int(orchestration.get("round") or 0)
    if payload.round is not None and payload.round < current_round:
        raise SessionStateError(
            409,
            "orchestration_round_conflict",
            "编排轮次不能回退",
            {"current_round": current_round},
        )
    if (
        payload.round is not None
        and payload.route_decision is not None
        and payload.round != payload.route_decision.round
    ):
        raise SessionStateError(
            422,
            "orchestration_round_mismatch",
            "round 与 route_decision.round 必须一致",
        )
    if (
        payload.candidate_experts is not None
        and payload.route_decision is not None
        and payload.candidate_experts != payload.route_decision.candidate_experts
    ):
        raise SessionStateError(
            422,
            "candidate_experts_mismatch",
            "candidate_experts 与路由决策中的候选专家必须一致",
        )

    change_keys: list[str] = []
    if payload.expert_result_ref is not None:
        result_ref = payload.expert_result_ref.model_dump(mode="json")
        refs = orchestration["expert_result_refs"]
        existing = next(
            (
                item
                for item in refs
                if item.get("result_id") == result_ref["result_id"]
            ),
            None,
        )
        if existing is not None:
            comparable = {key: value for key, value in existing.items() if key != "recorded_at"}
            if comparable != result_ref:
                raise SessionStateError(
                    409,
                    "expert_result_ref_conflict",
                    "同一 result_id 已关联不同的专家结果引用",
                    {"result_id": result_ref["result_id"]},
                )
        else:
            result_ref["recorded_at"] = now
            _append_history(refs, result_ref)
            change_keys.append("orchestration.expert_result_refs")

    route = payload.route_decision
    if route is not None:
        if route.round < current_round:
            raise SessionStateError(
                409,
                "orchestration_round_conflict",
                "路由决策轮次不能回退",
                {"current_round": current_round},
            )
        route_history = orchestration["route_history"]
        if any(item.get("decision_id") == route.decision_id for item in route_history):
            raise SessionStateError(
                409,
                "route_decision_conflict",
                "route decision_id 已存在，请使用原 request_id 重放",
                {"decision_id": route.decision_id},
            )
        route_record = route.model_dump(mode="json")
        route_record["recorded_at"] = now
        _append_history(route_history, route_record)
        orchestration["last_route"] = route_record
        orchestration["round"] = route.round
        orchestration["candidate_experts"] = list(route.candidate_experts)
        current_round = route.round
        change_keys.extend(
            [
                "orchestration.route_history",
                "orchestration.last_route",
                "orchestration.round",
                "orchestration.candidate_experts",
            ]
        )
    else:
        if payload.round is not None:
            orchestration["round"] = payload.round
            current_round = payload.round
            change_keys.append("orchestration.round")
        if payload.candidate_experts is not None:
            orchestration["candidate_experts"] = list(payload.candidate_experts)
            change_keys.append("orchestration.candidate_experts")

    if payload.no_progress_count is not None:
        orchestration["no_progress_count"] = payload.no_progress_count
        change_keys.append("orchestration.no_progress_count")

    if "review_request" in payload.model_fields_set:
        orchestration["review_request"] = copy.deepcopy(payload.review_request)
        change_keys.append("orchestration.review_request")
        if payload.review_request is not None:
            review_record = {
                "round": current_round,
                "review_request": copy.deepcopy(payload.review_request),
                "recorded_at": now,
            }
            _append_history(orchestration["review_history"], review_record)
            change_keys.append("orchestration.review_history")

    admission = payload.admission_decision
    if admission is not None:
        admission_history = orchestration["admission_history"]
        if any(
            item.get("decision_id") == admission.decision_id
            for item in admission_history
        ):
            raise SessionStateError(
                409,
                "admission_decision_conflict",
                "admission decision_id 已存在，请使用原 request_id 重放",
                {"decision_id": admission.decision_id},
            )
        if admission.expert_result_id:
            result_ref = _find_expert_result_ref(state, admission.expert_result_id)
            if result_ref is None:
                raise SessionStateError(
                    409,
                    "expert_result_not_found",
                    "准入决策引用的专家原始结果尚未登记",
                    {"expert_result_id": admission.expert_result_id},
                )
            if (
                admission.stage_key is not None
                and result_ref.get("agent") != admission.stage_key
            ):
                raise SessionStateError(
                    409,
                    "expert_result_stage_mismatch",
                    "准入决策阶段与专家原始结果所属专家不一致",
                    {
                        "expert_result_id": admission.expert_result_id,
                        "result_agent": result_ref.get("agent"),
                        "stage_key": admission.stage_key,
                    },
                )
        admission_record = admission.model_dump(mode="json")
        admission_record["round"] = current_round
        admission_record["recorded_at"] = now
        _append_history(admission_history, admission_record)
        change_keys.append("orchestration.admission_history")

    return None, None, change_keys, None


def _close_session(
    state: dict[str, Any],
    payload: CloseSessionPayload,
    now: str,
) -> tuple[str | None, int | None, list[str], int | None]:
    stages = state["stages"]
    cancelled_question_count = 0
    if payload.status == "completed":
        if state.get("current_stage") is not None:
            raise SessionStateError(409, "stage_in_progress", "仍有阶段正在进行")
        if any(_has_pending_question(stage) for stage in stages.values()):
            raise SessionStateError(409, "pending_question_exists", "仍有待回答问题")
        non_terminal = [
            key
            for key, stage in stages.items()
            if stage.get("status") not in {"completed", "skipped"}
        ]
        if non_terminal:
            raise SessionStateError(
                409,
                "stages_not_finished",
                "仍有未完成阶段",
                {"stage_keys": non_terminal},
            )
        bagang = stages["bagang"]
        if bagang.get("status") != "completed" or not bagang.get("is_clear"):
            raise SessionStateError(409, "bagang_not_clear", "八纲未明确，不能完成会话")
    else:
        for stage in stages.values():
            for question in stage.get("questions", []):
                if question.get("status") == "pending":
                    question["status"] = "cancelled"
                    question["cancelled_at"] = now
                    question["cancel_reason"] = payload.reason
                    cancelled_question_count += 1
        current_stage = state.get("current_stage")
        if current_stage:
            stage = stages[current_stage]
            stage["status"] = "blocked"
            stage["last_reason"] = payload.reason
            stage["updated_at"] = now
        state["current_stage"] = None
    state["close_details"] = {
        "terminal_status": payload.status,
        "unresolved_stage_keys": [
            key
            for key, stage in stages.items()
            if stage.get("status") not in {"completed", "skipped"}
        ],
        "cancelled_question_count": cancelled_question_count,
    }
    state["status"] = payload.status
    state["closed_at"] = now
    state["close_reason"] = payload.reason
    return (
        None,
        None,
        ["status", "current_stage", "closed_at", "close_reason", "close_details"],
        None,
    )


def apply_mutation(
    state: dict[str, Any],
    operation: str,
    payload_model: Any,
    *,
    now: str | None = None,
) -> tuple[str | None, int | None, list[str], int | None]:
    now_value = now or _now()
    handlers = {
        "update_patient": _update_patient,
        "record_question": _record_question,
        "record_answer": _record_answer,
        "update_stage": _update_stage,
        "rollback_stage": _rollback_stage,
        "update_orchestration": _update_orchestration,
        "close_session": _close_session,
    }
    handler = handlers.get(operation)
    if handler is None:
        raise SessionStateError(422, "unsupported_operation", "不支持的状态变更操作")
    return handler(state, payload_model, now_value)


def _insert_event(
    cur,
    *,
    session_id: str,
    request_id: str,
    operation: str,
    stage_key: str | None,
    question_no: int | None,
    change_keys: list[str],
    state_version: int,
) -> None:
    cur.execute(
        "INSERT INTO agent_session_state_event "
        "(session_id, request_id, operation, stage_key, question_no, change_keys, "
        "state_version) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            session_id,
            request_id,
            operation,
            stage_key,
            question_no,
            json.dumps(change_keys, ensure_ascii=False),
            state_version,
        ),
    )


def _initialize(request: SessionStateRequest, payload: InitializePayload) -> dict[str, Any]:
    now = _now()
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            existing = _fetch_row(cur, request.session_id, for_update=True)
            if existing:
                current = _row_to_state(existing)
                incoming_patient = payload.patient
                for key in ("patient_id", "records_id"):
                    stored = current.get("patient", {}).get(key)
                    incoming = getattr(incoming_patient, key)
                    if stored is not None and incoming is not None and int(stored) != int(incoming):
                        raise SessionStateError(
                            409,
                            "session_identity_conflict",
                            "会话已关联其他患者或会诊记录",
                        )
                return {
                    "state": current,
                    "meta": {"already_initialized": True, "replayed": False},
                }

            state = _initial_state(payload, now)
            serialized = _serialize_state(state)
            patient = state["patient"]
            cur.execute(
                "INSERT INTO agent_session_state "
                "(session_id, patient_id, records_id, current_stage, status, state_json, version) "
                "VALUES (%s, %s, %s, %s, %s, %s, 1)",
                (
                    request.session_id,
                    patient.get("patient_id"),
                    patient.get("records_id"),
                    "bagang",
                    "active",
                    serialized,
                ),
            )
            if request.request_id:
                _insert_event(
                    cur,
                    session_id=request.session_id,
                    request_id=request.request_id,
                    operation="initialize",
                    stage_key="bagang",
                    question_no=None,
                    change_keys=["patient", "stages", "current_stage"],
                    state_version=1,
                )
            row = _fetch_row(cur, request.session_id, for_update=False)
            return {
                "state": _row_to_state(row or {}),
                "meta": {"already_initialized": False, "replayed": False},
            }


def _initialize_after_race(
    request: SessionStateRequest,
    payload: InitializePayload,
) -> dict[str, Any]:
    try:
        return _initialize(request, payload)
    except IntegrityError:
        state = get_state(request.session_id)
        incoming = payload.patient
        for key in ("patient_id", "records_id"):
            stored = state.get("patient", {}).get(key)
            value = getattr(incoming, key)
            if stored is not None and value is not None and int(stored) != int(value):
                raise SessionStateError(
                    409,
                    "session_identity_conflict",
                    "会话已关联其他患者或会诊记录",
                ) from None
        return {"state": state, "meta": {"already_initialized": True, "replayed": False}}


def get_state(session_id: str) -> dict[str, Any]:
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            row = _fetch_row(cur, session_id, for_update=False)
    if row is None:
        raise SessionStateError(404, "session_not_found", "会话状态不存在")
    return _row_to_state(row)


def _mutate(request: SessionStateRequest, payload_model: Any) -> dict[str, Any]:
    assert request.request_id is not None
    assert request.expected_version is not None
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            row = _fetch_row(cur, request.session_id, for_update=True)
            if row is None:
                raise SessionStateError(404, "session_not_found", "会话状态不存在")
            cur.execute(
                "SELECT operation, state_version FROM agent_session_state_event "
                "WHERE session_id = %s AND request_id = %s LIMIT 1",
                (request.session_id, request.request_id),
            )
            event = cur.fetchone()
            if event:
                if event.get("operation") != request.operation:
                    raise SessionStateError(
                        409,
                        "request_id_conflict",
                        "request_id 已被其他操作使用",
                    )
                return {
                    "state": _row_to_state(row),
                    "meta": {
                        "replayed": True,
                        "original_state_version": int(event.get("state_version") or 0),
                    },
                }

            current_version = int(row.get("version") or 0)
            if request.expected_version != current_version:
                raise SessionStateError(
                    409,
                    "version_conflict",
                    "会话状态版本冲突，请重新读取后再更新",
                    {"current_version": current_version},
                )
            if row.get("status") != "active":
                raise SessionStateError(
                    409,
                    "session_closed",
                    "会话已关闭，只允许读取",
                    {"status": row.get("status")},
                )

            state = _row_to_state(row)
            stage_key, question_no, change_keys, _ = apply_mutation(
                state,
                request.operation,
                payload_model,
            )
            new_version = current_version + 1
            patient = state["patient"]
            serialized = _serialize_state(state)
            cur.execute(
                "UPDATE agent_session_state SET patient_id = %s, records_id = %s, "
                "current_stage = %s, status = %s, state_json = %s, version = %s "
                "WHERE session_id = %s AND version = %s",
                (
                    patient.get("patient_id"),
                    patient.get("records_id"),
                    state.get("current_stage"),
                    state.get("status"),
                    serialized,
                    new_version,
                    request.session_id,
                    current_version,
                ),
            )
            if cur.rowcount != 1:
                raise SessionStateError(
                    409,
                    "version_conflict",
                    "会话状态版本冲突，请重新读取后再更新",
                )
            _insert_event(
                cur,
                session_id=request.session_id,
                request_id=request.request_id,
                operation=request.operation,
                stage_key=stage_key,
                question_no=question_no,
                change_keys=change_keys,
                state_version=new_version,
            )
            updated = _fetch_row(cur, request.session_id, for_update=False)
            return {
                "state": _row_to_state(updated or {}),
                "meta": {"replayed": False},
            }


def manage(request: SessionStateRequest) -> dict[str, Any]:
    payload_model = _validate_payload(request.operation, request.payload)
    if request.operation == "get":
        return {"state": get_state(request.session_id), "meta": {"replayed": False}}
    if request.operation == "initialize":
        assert isinstance(payload_model, InitializePayload)
        return _initialize_after_race(request, payload_model)
    return _mutate(request, payload_model)
