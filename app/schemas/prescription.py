from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PrescriptionRequestBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_state: dict[str, Any]
    diagnosis: dict[str, Any]

    @field_validator("case_state", "diagnosis")
    @classmethod
    def require_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("必须是 JSON 对象")
        return value


class PrescriptionCandidateRequest(PrescriptionRequestBase):
    pass


class PrescriptionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph_syndrome: str = Field(min_length=1, max_length=100)
    formula_code: str = Field(min_length=1, max_length=100)
    path_id: str = Field(min_length=1, max_length=64)
    evidence_refs: list[str] = Field(min_length=1, max_length=20)

    @field_validator("graph_syndrome", "formula_code", "path_id")
    @classmethod
    def strip_identifier(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("候选标识不能为空")
        return value

    @field_validator("evidence_refs")
    @classmethod
    def validate_evidence_refs(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("evidence_refs 必须是字符串数组")
            item = value.strip()
            if not item or len(item) > 200:
                raise ValueError("证据引用不能为空且不能超过 200 个字符")
            if item not in seen:
                normalized.append(item)
                seen.add(item)
        return normalized


class PrescriptionFinalizeRequest(PrescriptionRequestBase):
    selection: PrescriptionSelection
