from __future__ import annotations

import re
from typing import Any

from app import db
from app.services.knowledge_common import (
    candidate_sort_key,
    enrich_matches,
    match_symptoms,
)

KNOWLEDGE_MODE = "database"
ALIASES = {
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


def canonicalize_name(name: str) -> str:
    return ALIASES.get(name, name)


def _aliases_for(canonical_name: str) -> list[str]:
    return [alias for alias, target in ALIASES.items() if target == canonical_name]


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return []
    return [part.strip() for part in re.split(r"[、，,；;]+", value) if part.strip()]


def query_symptom_mapping(symptom_list: list[str]) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, symptom, jingluo, subtype, evidence_score, source_text, create_time "
        "FROM jingluo_symptom_mapping ORDER BY id LIMIT 200"
    )
    grouped: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for row in rows:
        jingluo_name = row.get("jingluo")
        if not isinstance(jingluo_name, str) or not jingluo_name.strip():
            continue
        subtype = row.get("subtype")
        key = (jingluo_name.strip(), subtype if isinstance(subtype, str) else None)
        grouped.setdefault(key, []).append(row)

    result: list[dict[str, Any]] = []
    for (jingluo_name, subtype), group_rows in grouped.items():
        knowledge_symptoms = [
            str(row["symptom"]).strip()
            for row in group_rows
            if isinstance(row.get("symptom"), str) and str(row["symptom"]).strip()
        ]
        matches = match_symptoms(symptom_list, knowledge_symptoms)
        if not matches:
            continue

        matched_knowledge = {match["knowledge_symptom"] for match in matches}
        evidence_records = [
            {
                "record_id": row.get("id"),
                "symptom": row.get("symptom"),
                "evidence_strength": row.get("evidence_score"),
                "source_text": row.get("source_text"),
                "create_time": row.get("create_time"),
            }
            for row in group_rows
            if row.get("symptom") in matched_knowledge
        ]
        raw_scores = [
            record["evidence_strength"]
            for record in evidence_records
            if isinstance(record.get("evidence_strength"), (int, float))
        ]
        matched_record_ids = [record["record_id"] for record in evidence_records]
        item = {
            "record_id": min(matched_record_ids) if matched_record_ids else None,
            "record_ids": matched_record_ids,
            "jingluo_name": jingluo_name,
            "subtype": subtype,
            "typical_symptoms": knowledge_symptoms,
            "evidence_strength": max(raw_scores) if raw_scores else None,
            "evidence_strength_aggregation": "max_of_matched_database_records",
            "evidence_records": evidence_records,
            "source_table": "jingluo_symptom_mapping",
            "knowledge_mode": KNOWLEDGE_MODE,
        }
        enrich_matches(item, matches)
        result.append(item)
    result.sort(key=candidate_sort_key)
    return result


def query_theory(jingluo_name: str) -> list[dict[str, Any]]:
    canonical_name = canonicalize_name(jingluo_name)
    rows = db.query_list_readonly(
        "SELECT id, jingluo, zangfu, route, core_features, shi_dong_bing, "
        "suo_sheng_bing, cardiovascular_association, create_time "
        "FROM jingluo_theory "
        "WHERE jingluo = %s ORDER BY id LIMIT 10",
        (canonical_name,),
    )
    return [
        {
            "record_id": row.get("id"),
            "queried_name": jingluo_name,
            "jingluo_name": row.get("jingluo"),
            "aliases": _aliases_for(str(row.get("jingluo") or "")),
            "zangfu": row.get("zangfu"),
            "route": row.get("route"),
            "core_features": row.get("core_features"),
            "shi_dong_bing": row.get("shi_dong_bing"),
            "suo_sheng_bing": row.get("suo_sheng_bing"),
            "cardiovascular_association": row.get("cardiovascular_association"),
            "create_time": row.get("create_time"),
            # 兼容上一版工具字段，同时保留数据库原始文本字段。
            "circulation": row.get("route"),
            "zangfu_relation": row.get("cardiovascular_association"),
            "typical_symptoms": _text_list(row.get("core_features")),
            "shi_dong_symptoms": _text_list(row.get("shi_dong_bing")),
            "suo_sheng_symptoms": _text_list(row.get("suo_sheng_bing")),
            "evidence_strength": None,
            "evidence_source": "missing",
            "source": None,
            "source_table": "jingluo_theory",
            "knowledge_mode": KNOWLEDGE_MODE,
        }
        for row in rows
    ]


def query_differentiation(jingluo_a: str, jingluo_b: str) -> list[dict[str, Any]]:
    canonical_a = canonicalize_name(jingluo_a)
    canonical_b = canonicalize_name(jingluo_b)
    direct_pair = f"{canonical_a} vs {canonical_b}"
    reverse_pair = f"{canonical_b} vs {canonical_a}"
    rows = db.query_list_readonly(
        "SELECT id, differentiation_pair, key_points, key_questions, scenario, "
        "create_time FROM jingluo_differentiation WHERE differentiation_pair = %s "
        "OR differentiation_pair = %s ORDER BY id LIMIT 10",
        (direct_pair, reverse_pair),
    )
    return [
        {
            "record_id": row.get("id"),
            "jingluo_a": jingluo_a,
            "jingluo_b": jingluo_b,
            "canonical_a": canonical_a,
            "canonical_b": canonical_b,
            "stored_pair": row.get("differentiation_pair"),
            "key_points": row.get("key_points"),
            "key_question": row.get("key_questions"),
            "key_questions": row.get("key_questions"),
            "scenario": row.get("scenario"),
            "create_time": row.get("create_time"),
            "rule_type": "database_rule",
            "evidence_strength": None,
            "evidence_source": "missing",
            "source": None,
            "source_table": "jingluo_differentiation",
            "knowledge_mode": KNOWLEDGE_MODE,
        }
        for row in rows
    ]
