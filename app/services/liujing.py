from __future__ import annotations

from typing import Any

from app import db
from app.services.knowledge_common import (
    candidate_sort_key,
    enrich_matches,
    match_symptoms,
    parse_json_array,
)


def query_symptom_mapping(symptom_list: list[str]) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, liujing_name, category, typical_symptoms, tongue, pulse, "
        "evidence_strength, source FROM liujing_symptom_mapping ORDER BY id LIMIT 100"
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        typical_symptoms = parse_json_array(row.get("typical_symptoms"))
        matches = match_symptoms(symptom_list, typical_symptoms)
        if not matches:
            continue
        item = {
            "record_id": row.get("id"),
            "liujing_name": row.get("liujing_name"),
            "category": row.get("category"),
            "typical_symptoms": typical_symptoms,
            "tongue": row.get("tongue"),
            "pulse": row.get("pulse"),
            "evidence_strength": row.get("evidence_strength"),
            "source": row.get("source"),
        }
        enrich_matches(item, matches)
        result.append(item)
    result.sort(key=candidate_sort_key)
    return result


def query_theory(liujing_name: str) -> list[dict[str, Any]]:
    stages = {"太阳", "阳明", "少阳", "太阴", "少阴", "厥阴"}
    stage_name = liujing_name[:-1] if liujing_name.endswith("病") else liujing_name
    if stage_name in stages:
        rows = db.query_list_readonly(
            "SELECT id, liujing_name, definition, core_symptoms, tongue_detail, "
            "pulse_detail, outline_syndrome, transmission_path, source "
            "FROM liujing_theory WHERE liujing_name LIKE %s ORDER BY id LIMIT 20",
            (f"{stage_name}%",),
        )
    else:
        rows = db.query_list_readonly(
            "SELECT id, liujing_name, definition, core_symptoms, tongue_detail, "
            "pulse_detail, outline_syndrome, transmission_path, source "
            "FROM liujing_theory WHERE liujing_name = %s ORDER BY id LIMIT 10",
            (liujing_name,),
        )
    return [
        {
            "record_id": row.get("id"),
            "liujing_name": row.get("liujing_name"),
            "definition": row.get("definition"),
            "core_symptoms": parse_json_array(row.get("core_symptoms")),
            "tongue_detail": row.get("tongue_detail"),
            "pulse_detail": row.get("pulse_detail"),
            "outline_syndrome": row.get("outline_syndrome"),
            "transmission_path": row.get("transmission_path"),
            "queried_name": liujing_name,
            "name_match_type": (
                "exact" if row.get("liujing_name") == liujing_name else "stage_prefix"
            ),
            "source": row.get("source"),
        }
        for row in rows
    ]


def query_differentiation(liujing_a: str, liujing_b: str) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, liujing_a, liujing_b, key_points, key_question, evidence_a, "
        "evidence_b, source FROM liujing_differentiation "
        "WHERE (liujing_a = %s AND liujing_b = %s) "
        "OR (liujing_a = %s AND liujing_b = %s) ORDER BY id LIMIT 10",
        (liujing_a, liujing_b, liujing_b, liujing_a),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        is_direct = row.get("liujing_a") == liujing_a
        result.append(
            {
                "record_id": row.get("id"),
                "liujing_a": liujing_a,
                "liujing_b": liujing_b,
                "key_points": row.get("key_points"),
                "key_question": row.get("key_question"),
                "evidence_a": parse_json_array(
                    row.get("evidence_a" if is_direct else "evidence_b")
                ),
                "evidence_b": parse_json_array(
                    row.get("evidence_b" if is_direct else "evidence_a")
                ),
                "stored_pair": {
                    "liujing_a": row.get("liujing_a"),
                    "liujing_b": row.get("liujing_b"),
                },
                "source": row.get("source"),
            }
        )
    return result
