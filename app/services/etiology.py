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
        "SELECT id, etiology_name, etiology_category, nature, characteristics, "
        "typical_symptoms, tongue, pulse, trigger_clues, evidence_strength, source "
        "FROM etiology_classification ORDER BY id LIMIT 100"
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        typical_symptoms = parse_json_array(row.get("typical_symptoms"))
        matches = match_symptoms(symptom_list, typical_symptoms)
        if not matches:
            continue
        item = {
            "record_id": row.get("id"),
            "etiology_name": row.get("etiology_name"),
            "etiology_category": row.get("etiology_category"),
            "nature": row.get("nature"),
            "characteristics": row.get("characteristics"),
            "typical_symptoms": typical_symptoms,
            "tongue": row.get("tongue"),
            "pulse": row.get("pulse"),
            "trigger_clues": parse_json_array(row.get("trigger_clues")),
            "evidence_strength": row.get("evidence_strength"),
            "source": row.get("source"),
        }
        enrich_matches(item, matches)
        result.append(item)
    result.sort(key=candidate_sort_key)
    return result


def query_theory(etiology_name: str) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, etiology_name, definition, full_symptoms, tongue_detail, "
        "pulse_detail, pathogenesis, treatment_principle, variations, source "
        "FROM etiology_theory WHERE etiology_name = %s ORDER BY id LIMIT 10",
        (etiology_name,),
    )
    return [
        {
            "record_id": row.get("id"),
            "etiology_name": row.get("etiology_name"),
            "definition": row.get("definition"),
            "full_symptoms": parse_json_array(row.get("full_symptoms")),
            "tongue_detail": row.get("tongue_detail"),
            "pulse_detail": row.get("pulse_detail"),
            "pathogenesis": row.get("pathogenesis"),
            "treatment_principle": row.get("treatment_principle"),
            "variations": parse_json_array(row.get("variations")),
            "source": row.get("source"),
        }
        for row in rows
    ]


def query_differentiation(
    etiology_a: str,
    etiology_b: str,
) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, etiology_a, etiology_b, category, key_points, key_question, "
        "evidence_a, evidence_b, source FROM etiology_differentiation "
        "WHERE (etiology_a = %s AND etiology_b = %s) "
        "OR (etiology_a = %s AND etiology_b = %s) ORDER BY id LIMIT 10",
        (etiology_a, etiology_b, etiology_b, etiology_a),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        is_direct = row.get("etiology_a") == etiology_a
        result.append(
            {
                "record_id": row.get("id"),
                "etiology_a": etiology_a,
                "etiology_b": etiology_b,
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
                    "etiology_a": row.get("etiology_a"),
                    "etiology_b": row.get("etiology_b"),
                },
                "source": row.get("source"),
            }
        )
    return result
