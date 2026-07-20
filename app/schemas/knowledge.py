from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class KnowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SymptomListRequest(KnowledgeRequest):
    symptom_list: list[str] = Field(min_length=1, max_length=50)

    @field_validator("symptom_list", mode="before")
    @classmethod
    def normalize_symptoms(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            raise ValueError("symptom_list 必须是数组")

        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("症状必须是字符串")
            symptom = item.strip()
            if not symptom:
                raise ValueError("症状不能为空字符串")
            if len(symptom) > 64:
                raise ValueError("单个症状不能超过 64 个字符")
            if symptom not in seen:
                normalized.append(symptom)
                seen.add(symptom)
        if not normalized:
            raise ValueError("symptom_list 不能为空")
        if len(normalized) > 50:
            raise ValueError("symptom_list 不能超过 50 项")
        return normalized


class EtiologyTheoryRequest(KnowledgeRequest):
    etiology_name: str = Field(min_length=1, max_length=30)

    @field_validator("etiology_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("etiology_name 不能为空")
        return value


class EtiologyDifferentiationRequest(KnowledgeRequest):
    etiology_a: str = Field(min_length=1, max_length=30)
    etiology_b: str = Field(min_length=1, max_length=30)

    @field_validator("etiology_a", "etiology_b")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待鉴别病因不能为空")
        return value

    @model_validator(mode="after")
    def validate_pair(self) -> "EtiologyDifferentiationRequest":
        if self.etiology_a == self.etiology_b:
            raise ValueError("两个待鉴别病因不能相同")
        return self


class QixueTheoryRequest(KnowledgeRequest):
    factor_name: str = Field(min_length=1, max_length=30)

    @field_validator("factor_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("factor_name 不能为空")
        return value


class QixueDifferentiationRequest(KnowledgeRequest):
    factor_a: str = Field(min_length=1, max_length=30)
    factor_b: str = Field(min_length=1, max_length=30)

    @field_validator("factor_a", "factor_b")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待鉴别病理因素不能为空")
        return value

    @model_validator(mode="after")
    def validate_pair(self) -> "QixueDifferentiationRequest":
        if self.factor_a == self.factor_b:
            raise ValueError("两个待鉴别病理因素不能相同")
        return self


class ZangfuTheoryRequest(KnowledgeRequest):
    zangfu_name: str = Field(min_length=1, max_length=30)

    @field_validator("zangfu_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("zangfu_name 不能为空")
        return value


class ZangfuDifferentiationRequest(KnowledgeRequest):
    zangfu_a: str = Field(min_length=1, max_length=30)
    zangfu_b: str = Field(min_length=1, max_length=30)

    @field_validator("zangfu_a", "zangfu_b")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待鉴别脏腑证候不能为空")
        return value

    @model_validator(mode="after")
    def validate_pair(self) -> "ZangfuDifferentiationRequest":
        if self.zangfu_a == self.zangfu_b:
            raise ValueError("两个待鉴别脏腑证候不能相同")
        return self


class JingluoTheoryRequest(KnowledgeRequest):
    jingluo_name: str = Field(min_length=1, max_length=30)

    @field_validator("jingluo_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("jingluo_name 不能为空")
        return value


class JingluoDifferentiationRequest(KnowledgeRequest):
    jingluo_a: str = Field(min_length=1, max_length=30)
    jingluo_b: str = Field(min_length=1, max_length=30)

    @field_validator("jingluo_a", "jingluo_b")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待鉴别经络不能为空")
        return value

    @model_validator(mode="after")
    def validate_pair(self) -> "JingluoDifferentiationRequest":
        aliases = {
            "肺经": "手太阴肺经",
            "大肠经": "手阳明大肠经",
            "胃经": "足阳明胃经",
            "脾经": "足太阴脾经",
            "心经": "手少阴心经",
            "小肠经": "手太阳小肠经",
            "膀胱经": "足太阳膀胱经",
            "肾经": "足少阴肾经",
            "心包经": "手厥阴心包经",
            "三焦经": "手少阳三焦经",
            "胆经": "足少阳胆经",
            "肝经": "足厥阴肝经",
        }
        canonical_a = aliases.get(self.jingluo_a, self.jingluo_a)
        canonical_b = aliases.get(self.jingluo_b, self.jingluo_b)
        if canonical_a == canonical_b:
            raise ValueError("两个待鉴别经络不能相同")
        return self


class LiujingTheoryRequest(KnowledgeRequest):
    liujing_name: str = Field(min_length=1, max_length=30)

    @field_validator("liujing_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("liujing_name 不能为空")
        return value


class LiujingDifferentiationRequest(KnowledgeRequest):
    liujing_a: str = Field(min_length=1, max_length=30)
    liujing_b: str = Field(min_length=1, max_length=30)

    @field_validator("liujing_a", "liujing_b")
    @classmethod
    def strip_names(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待鉴别六经证候不能为空")
        return value

    @model_validator(mode="after")
    def validate_pair(self) -> "LiujingDifferentiationRequest":
        if self.liujing_a == self.liujing_b:
            raise ValueError("两个待鉴别六经证候不能相同")
        return self
