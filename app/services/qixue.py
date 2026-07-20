from __future__ import annotations

from typing import Any

from app import db
from app.services.knowledge_common import (
    candidate_sort_key,
    enrich_matches,
    match_symptoms,
    parse_json_array,
)


def query_classification(symptom_list: list[str]) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, factor_name, category, typical_symptoms, tongue, pulse, "
        "evidence_strength, source FROM qixue_symptom_mapping ORDER BY id LIMIT 100"
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        typical_symptoms = parse_json_array(row.get("typical_symptoms"))
        matches = match_symptoms(symptom_list, typical_symptoms)
        if not matches:
            continue
        item = {
            "record_id": row.get("id"),
            "factor_name": row.get("factor_name"),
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


def query_theory(factor_name: str) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, factor_name, definition, full_symptoms, tongue_detail, "
        "pulse_detail, pathogenesis, common_syndromes, source FROM qixue_theory "
        "WHERE factor_name = %s ORDER BY id LIMIT 10",
        (factor_name,),
    )
    return [
        {
            "record_id": row.get("id"),
            "factor_name": row.get("factor_name"),
            "definition": row.get("definition"),
            "full_symptoms": parse_json_array(row.get("full_symptoms")),
            "tongue_detail": row.get("tongue_detail"),
            "pulse_detail": row.get("pulse_detail"),
            "pathogenesis": row.get("pathogenesis"),
            "common_syndromes": parse_json_array(row.get("common_syndromes")),
            "source": row.get("source"),
        }
        for row in rows
    ]


def query_differentiation(
    factor_a: str,
    factor_b: str,
) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, factor_a, factor_b, key_points, key_question, evidence_a, "
        "evidence_b, source FROM qixue_differentiation "
        "WHERE (factor_a = %s AND factor_b = %s) "
        "OR (factor_a = %s AND factor_b = %s) ORDER BY id LIMIT 10",
        (factor_a, factor_b, factor_b, factor_a),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        is_direct = row.get("factor_a") == factor_a
        result.append(
            {
                "record_id": row.get("id"),
                "factor_a": factor_a,
                "factor_b": factor_b,
                "key_points": row.get("key_points"),
                "key_question": row.get("key_question"),
                "evidence_a": parse_json_array(
                    row.get("evidence_a" if is_direct else "evidence_b")
                ),
                "evidence_b": parse_json_array(
                    row.get("evidence_b" if is_direct else "evidence_a")
                ),
                "stored_pair": {
                    "factor_a": row.get("factor_a"),
                    "factor_b": row.get("factor_b"),
                },
                "source": row.get("source"),
            }
        )
    return result
