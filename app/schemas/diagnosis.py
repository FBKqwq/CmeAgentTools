from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DiagnosisRequestBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_state: dict[str, Any]
    snapshot_version: str = Field(min_length=1, max_length=128)

    @field_validator("case_state", mode="before")
    @classmethod
    def require_case_state(cls, value: Any) -> dict[str, Any]:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("case_state JSON 字符串无法解析") from exc
        if not isinstance(value, dict) or not value:
            raise ValueError("case_state 必须是非空 JSON 对象")
        return value

    @field_validator("snapshot_version", mode="before")
    @classmethod
    def normalize_snapshot_version(cls, value: Any) -> str:
        value = str(value)
        normalized = value.strip()
        if not normalized:
            raise ValueError("snapshot_version 不能为空")
        return normalized


class DiagnosisEvidenceRequest(DiagnosisRequestBase):
    pass


class DiagnosisSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    syndrome_element_id: str = Field(min_length=1, max_length=256)
    syndrome_name: str = Field(min_length=1, max_length=200)
    diagnosis_element_id: str = Field(min_length=1, max_length=256)
    diagnosis_name: str = Field(min_length=1, max_length=200)
    pair_ref: str = Field(min_length=16, max_length=64)
    evidence_refs: list[str] = Field(min_length=1, max_length=50)

    @field_validator(
        "syndrome_element_id",
        "syndrome_name",
        "diagnosis_element_id",
        "diagnosis_name",
        "pair_ref",
    )
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("诊断候选标识不能为空")
        return normalized

    @field_validator("evidence_refs")
    @classmethod
    def normalize_evidence_refs(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("evidence_refs 必须是字符串数组")
            item = value.strip()
            if not item or len(item) > 300:
                raise ValueError("证据引用不能为空且不能超过 300 个字符")
            if item not in seen:
                normalized.append(item)
                seen.add(item)
        return normalized


class DiagnosisFinalizeRequest(DiagnosisRequestBase):
    selection: DiagnosisSelection
    review_results: list[dict[str, Any]] = Field(default_factory=list, max_length=10)

    @field_validator("selection", mode="before")
    @classmethod
    def parse_selection(cls, value: Any) -> Any:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("selection JSON 字符串无法解析") from exc
        return value

    @field_validator("review_results", mode="before")
    @classmethod
    def validate_review_results(
        cls, values: Any
    ) -> list[dict[str, Any]]:
        if isinstance(values, str):
            try:
                values = json.loads(values)
            except json.JSONDecodeError as exc:
                raise ValueError("review_results JSON 字符串无法解析") from exc
        if not isinstance(values, list):
            raise ValueError("review_results 必须是对象数组")
        for value in values:
            if not isinstance(value, dict):
                raise ValueError("review_results 必须是对象数组")
        return values
