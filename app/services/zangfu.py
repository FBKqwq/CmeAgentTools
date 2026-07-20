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
        "SELECT id, zangfu_name, category, typical_symptoms, tongue, pulse, "
        "evidence_strength, source FROM zangfu_symptom_mapping ORDER BY id LIMIT 100"
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        typical_symptoms = parse_json_array(row.get("typical_symptoms"))
        matches = match_symptoms(symptom_list, typical_symptoms)
        if not matches:
            continue
        item = {
            "record_id": row.get("id"),
            "zangfu_name": row.get("zangfu_name"),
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


def query_theory(zangfu_name: str) -> list[dict[str, Any]]:
    organ_names = {
        "心",
        "肝",
        "脾",
        "肺",
        "肾",
        "胃",
        "胆",
        "小肠",
        "大肠",
        "膀胱",
        "三焦",
        "心包",
    }
    if zangfu_name in organ_names:
        rows = db.query_list_readonly(
            "SELECT id, zangfu_name, definition, full_symptoms, tongue_detail, "
            "pulse_detail, pathogenesis, common_syndromes, source FROM zangfu_theory "
            "WHERE zangfu_name LIKE %s ORDER BY id LIMIT 20",
            (f"{zangfu_name}%",),
        )
    else:
        rows = db.query_list_readonly(
            "SELECT id, zangfu_name, definition, full_symptoms, tongue_detail, "
            "pulse_detail, pathogenesis, common_syndromes, source FROM zangfu_theory "
            "WHERE zangfu_name = %s ORDER BY id LIMIT 10",
            (zangfu_name,),
        )
    return [
        {
            "record_id": row.get("id"),
            "zangfu_name": row.get("zangfu_name"),
            "definition": row.get("definition"),
            "full_symptoms": parse_json_array(row.get("full_symptoms")),
            "tongue_detail": row.get("tongue_detail"),
            "pulse_detail": row.get("pulse_detail"),
            "pathogenesis": row.get("pathogenesis"),
            "common_syndromes": parse_json_array(row.get("common_syndromes")),
            "queried_name": zangfu_name,
            "name_match_type": (
                "exact" if row.get("zangfu_name") == zangfu_name else "organ_prefix"
            ),
            "source": row.get("source"),
        }
        for row in rows
    ]


def query_differentiation(zangfu_a: str, zangfu_b: str) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, zangfu_a, zangfu_b, category, key_points, key_question, "
        "evidence_a, evidence_b, source FROM zangfu_differentiation "
        "WHERE (zangfu_a = %s AND zangfu_b = %s) "
        "OR (zangfu_a = %s AND zangfu_b = %s) ORDER BY id LIMIT 10",
        (zangfu_a, zangfu_b, zangfu_b, zangfu_a),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        is_direct = row.get("zangfu_a") == zangfu_a
        result.append(
            {
                "record_id": row.get("id"),
                "zangfu_a": zangfu_a,
                "zangfu_b": zangfu_b,
                "category": row.get("category"),
                "key_points": row.get("key_points"),
                "key_question": row.get("key_question"),
                "evidence_a": parse_json_array(
                    row.get("evidence_a" if is_direct else "evidence_b")
                ),
                "evidence_b": parse_json_array(
                    row.get("evidence_b" if is_direct else "evidence_a")
                ),
                "stored_pair": {
                    "zangfu_a": row.get("zangfu_a"),
                    "zangfu_b": row.get("zangfu_b"),
                },
                "source": row.get("source"),
            }
        )
    return result
