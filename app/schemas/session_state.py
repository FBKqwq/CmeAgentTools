from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

StageKey = Literal[
    "bagang",
    "zangfu",
    "etiology",
    "qixue_jinye",
    "jingluo",
    "liujing",
    "weiqi_yingxue",
    "sanjiao",
]
StageStatus = Literal["pending", "in_progress", "completed", "skipped", "blocked"]
SessionTerminalStatus = Literal[
    "completed",
    "partial",
    "insufficient",
    "safety_stopped",
    "failed",
    "cancelled",
]
Operation = Literal[
    "initialize",
    "get",
    "update_patient",
    "update_stage",
    "rollback_stage",
    "update_orchestration",
    "record_question",
    "record_answer",
    "close_session",
]

ALL_STAGE_KEYS = (
    "bagang",
    "zangfu",
    "etiology",
    "qixue_jinye",
    "jingluo",
    "liujing",
    "weiqi_yingxue",
    "sanjiao",
)
MUTATING_OPERATIONS = {
    "update_patient",
    "update_stage",
    "rollback_stage",
    "update_orchestration",
    "record_question",
    "record_answer",
    "close_session",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatientSnapshot(StrictModel):
    patient_id: int | None = Field(default=None, ge=1)
    records_id: int | None = Field(default=None, ge=1)
    chief_complaint: str | None = Field(default=None, max_length=1000)
    age: int | None = Field(default=None, ge=0, le=150)
    gender: Literal["男", "女", "其他", "未知"] | None = None
    standardized_symptoms: list[str] = Field(default_factory=list, max_length=100)
    tongue: dict[str, Any] = Field(default_factory=dict)
    pulse: dict[str, Any] = Field(default_factory=dict)
    medical_history: list[str] = Field(default_factory=list, max_length=50)
    additional_info: dict[str, Any] = Field(default_factory=dict)

    @field_validator("chief_complaint")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("standardized_symptoms", "medical_history")
    @classmethod
    def validate_text_lists(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("列表项必须是字符串")
            normalized = item.strip()
            if not normalized:
                raise ValueError("列表项不能为空")
            if len(normalized) > 128:
                raise ValueError("列表项不能超过 128 个字符")
            if normalized not in seen:
                result.append(normalized)
                seen.add(normalized)
        return result


class PatientPatch(StrictModel):
    patient_id: int | None = Field(default=None, ge=1)
    records_id: int | None = Field(default=None, ge=1)
    chief_complaint: str | None = Field(default=None, max_length=1000)
    age: int | None = Field(default=None, ge=0, le=150)
    gender: Literal["男", "女", "其他", "未知"] | None = None
    standardized_symptoms: list[str] | None = Field(default=None, max_length=100)
    tongue: dict[str, Any] | None = None
    pulse: dict[str, Any] | None = None
    medical_history: list[str] | None = Field(default=None, max_length=50)
    additional_info: dict[str, Any] | None = None

    @field_validator("chief_complaint")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("standardized_symptoms", "medical_history")
    @classmethod
    def validate_optional_text_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return PatientSnapshot.validate_text_lists(value)


class StageConfig(StrictModel):
    stage_key: StageKey
    question_limit: int = Field(ge=0, le=20)


class InitializePayload(StrictModel):
    patient: PatientSnapshot
    stages: list[StageConfig] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def validate_stages(self) -> "InitializePayload":
        keys = [item.stage_key for item in self.stages]
        if len(set(keys)) != len(keys):
            raise ValueError("阶段配置不能重复")
        if set(keys) != set(ALL_STAGE_KEYS):
            raise ValueError("必须完整配置八个语义阶段")
        if sum(item.question_limit for item in self.stages) > 100:
            raise ValueError("所有阶段提问上限总和不能超过 100")
        return self


class UpdatePatientPayload(StrictModel):
    patient_patch: PatientPatch

    @model_validator(mode="after")
    def validate_non_empty(self) -> "UpdatePatientPayload":
        if not self.patient_patch.model_fields_set:
            raise ValueError("patient_patch 不能为空")
        return self


class UpdateStagePayload(StrictModel):
    stage_key: StageKey
    status: StageStatus
    is_clear: bool | None = None
    conclusion: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=100)
    uncertainty: list[str] | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=1000)
    expert_result_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("uncertainty")
    @classmethod
    def validate_uncertainty(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return PatientSnapshot.validate_text_lists(value)

    @model_validator(mode="after")
    def validate_expert_result_context(self) -> "UpdateStagePayload":
        if self.status != "completed" and self.expert_result_id is not None:
            raise ValueError("expert_result_id 只能用于 completed 阶段提交")
        return self


class RollbackStagePayload(StrictModel):
    stage_key: StageKey
    reason: str = Field(min_length=1, max_length=1000)
    expected_commit_no: int | None = Field(default=None, ge=1)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value


class ExpertResultReference(StrictModel):
    result_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    agent: StageKey
    process_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    process_instance_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    job_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    storage_uri: str | None = Field(default=None, min_length=1, max_length=2048)
    sha256: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        pattern=r"^[A-Fa-f0-9]{64}$",
    )


class RouteDecision(StrictModel):
    decision_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    round: int = Field(ge=1, le=1000)
    route_code: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[A-Z][A-Z0-9_]+$",
    )
    target_experts: list[StageKey] = Field(default_factory=list, max_length=1)
    candidate_experts: list[StageKey] = Field(default_factory=list, max_length=8)
    reason: str = Field(min_length=1, max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value

    @field_validator("target_experts", "candidate_experts")
    @classmethod
    def validate_unique_experts(cls, value: list[StageKey]) -> list[StageKey]:
        if len(set(value)) != len(value):
            raise ValueError("专家列表不能重复")
        return value

    @field_validator("evidence_refs")
    @classmethod
    def normalize_evidence_refs(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            normalized = item.strip()
            if not normalized:
                raise ValueError("evidence_refs 不能包含空值")
            if len(normalized) > 256:
                raise ValueError("evidence_refs 单项不能超过 256 个字符")
            if normalized not in seen:
                result.append(normalized)
                seen.add(normalized)
        return result

    @model_validator(mode="after")
    def validate_targets_are_candidates(self) -> "RouteDecision":
        if self.candidate_experts and not set(self.target_experts).issubset(
            self.candidate_experts
        ):
            raise ValueError("target_experts 必须包含在 candidate_experts 中")
        return self


class AdmissionDecision(StrictModel):
    decision_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    action: Literal["ASK", "COMMIT", "ROLLBACK", "SAFETY_STOP", "FINISH"]
    stage_key: StageKey | None = None
    expert_result_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    reason: str = Field(min_length=1, max_length=1000)
    conflicts: list[str] = Field(default_factory=list, max_length=100)
    uncertainty: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason 不能为空")
        return value

    @field_validator("conflicts", "uncertainty")
    @classmethod
    def validate_text_lists(cls, value: list[str]) -> list[str]:
        return PatientSnapshot.validate_text_lists(value)

    @model_validator(mode="after")
    def validate_action_context(self) -> "AdmissionDecision":
        if self.action in {"ASK", "COMMIT", "ROLLBACK"} and self.stage_key is None:
            raise ValueError(f"{self.action} 必须提供 stage_key")
        if self.action in {"COMMIT", "ROLLBACK"} and not self.expert_result_id:
            raise ValueError(f"{self.action} 必须提供 expert_result_id")
        return self


class UpdateOrchestrationPayload(StrictModel):
    round: int | None = Field(default=None, ge=0, le=1000)
    no_progress_count: int | None = Field(default=None, ge=0, le=100)
    candidate_experts: list[StageKey] | None = Field(default=None, max_length=8)
    review_request: dict[str, Any] | None = None
    route_decision: RouteDecision | None = None
    admission_decision: AdmissionDecision | None = None
    expert_result_ref: ExpertResultReference | None = None

    @field_validator("candidate_experts")
    @classmethod
    def validate_candidate_experts(
        cls,
        value: list[StageKey] | None,
    ) -> list[StageKey] | None:
        if value is not None and len(set(value)) != len(value):
            raise ValueError("candidate_experts 不能重复")
        return value

    @model_validator(mode="after")
    def validate_non_empty(self) -> "UpdateOrchestrationPayload":
        if not self.model_fields_set:
            raise ValueError("update_orchestration payload 不能为空")
        return self


class RecordQuestionPayload(StrictModel):
    stage_key: StageKey
    question: str = Field(min_length=1, max_length=1000)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question 不能为空")
        return value


class RecordAnswerPayload(StrictModel):
    stage_key: StageKey
    question_no: int = Field(ge=1)
    answer: str = Field(min_length=1, max_length=4000)
    result: dict[str, Any] | None = None

    @field_validator("answer")
    @classmethod
    def normalize_answer(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("answer 不能为空")
        return value


class CloseSessionPayload(StrictModel):
    status: SessionTerminalStatus
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_terminal_reason(self) -> "CloseSessionPayload":
        if self.status != "completed" and not self.reason:
            raise ValueError(f"{self.status} 会话必须提供 reason")
        return self


PAYLOAD_MODELS: dict[str, type[StrictModel]] = {
    "initialize": InitializePayload,
    "update_patient": UpdatePatientPayload,
    "update_stage": UpdateStagePayload,
    "rollback_stage": RollbackStagePayload,
    "update_orchestration": UpdateOrchestrationPayload,
    "record_question": RecordQuestionPayload,
    "record_answer": RecordAnswerPayload,
    "close_session": CloseSessionPayload,
}


class SessionStateRequest(StrictModel):
    operation: Operation
    session_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    request_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    expected_version: int | None = Field(default=None, ge=1)
    payload: dict[str, Any] | None = None

    @field_validator("session_id", "request_id")
    @classmethod
    def strip_ids(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_operation_contract(self) -> "SessionStateRequest":
        if self.operation in MUTATING_OPERATIONS:
            if not self.request_id:
                raise ValueError("变更操作必须提供 request_id")
            if self.expected_version is None:
                raise ValueError("变更操作必须提供 expected_version")
        if self.operation == "get":
            if self.payload not in (None, {}):
                raise ValueError("get 操作不接受 payload")
        elif self.operation in PAYLOAD_MODELS and not isinstance(self.payload, dict):
            raise ValueError(f"{self.operation} 操作必须提供 payload")

        payload_size = len(
            json.dumps(self.payload or {}, ensure_ascii=False, default=str).encode("utf-8")
        )
        if payload_size > 256 * 1024:
            raise ValueError("payload 不能超过 256KB")
        return self
