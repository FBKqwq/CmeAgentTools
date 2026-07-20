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
Operation = Literal[
    "initialize",
    "get",
    "update_patient",
    "update_stage",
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
    status: Literal["completed", "cancelled"]
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_cancel_reason(self) -> "CloseSessionPayload":
        if self.status == "cancelled" and not self.reason:
            raise ValueError("取消会话必须提供 reason")
        return self


PAYLOAD_MODELS: dict[str, type[StrictModel]] = {
    "initialize": InitializePayload,
    "update_patient": UpdatePatientPayload,
    "update_stage": UpdateStagePayload,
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
