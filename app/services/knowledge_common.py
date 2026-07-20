from __future__ import annotations

import json
from typing import Any


def parse_json_array(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def match_symptoms(
    input_symptoms: list[str],
    knowledge_symptoms: list[Any],
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for input_symptom in input_symptoms:
        for raw_knowledge_symptom in knowledge_symptoms:
            if not isinstance(raw_knowledge_symptom, str):
                continue
            knowledge_symptom = raw_knowledge_symptom.strip()
            if not knowledge_symptom:
                continue

            match_type: str | None = None
            confidence = 0.0
            if input_symptom == knowledge_symptom:
                match_type = "exact"
                confidence = 1.0
            elif (
                len(input_symptom) >= 2
                and len(knowledge_symptom) >= 2
                and (
                    input_symptom in knowledge_symptom
                    or knowledge_symptom in input_symptom
                )
            ):
                match_type = "contains"
                confidence = 0.7

            key = (input_symptom, knowledge_symptom)
            if match_type and key not in seen:
                matches.append(
                    {
                        "input_symptom": input_symptom,
                        "knowledge_symptom": knowledge_symptom,
                        "match_type": match_type,
                        "match_confidence": confidence,
                    }
                )
                seen.add(key)
    return matches


def enrich_matches(item: dict[str, Any], matches: list[dict[str, Any]]) -> None:
    item["matched_symptoms"] = matches
    item["matched_count"] = len({m["input_symptom"] for m in matches})
    item["best_match_confidence"] = max(
        (float(m["match_confidence"]) for m in matches),
        default=0.0,
    )
    item["evidence_source"] = (
        "database" if item.get("evidence_strength") is not None else "missing"
    )


def candidate_sort_key(item: dict[str, Any]) -> tuple[float, float, float, int]:
    evidence = item.get("evidence_strength")
    evidence_value = float(evidence) if isinstance(evidence, (int, float)) else -1.0
    return (
        -float(item.get("matched_count") or 0),
        -float(item.get("best_match_confidence") or 0),
        -evidence_value,
        int(item.get("record_id") or 0),
    )


def group_row_symptom_mapping(
    rows: list[dict[str, Any]],
    symptom_list: list[str],
    *,
    dimension_field: str,
    output_field: str,
    source_table: str,
) -> list[dict[str, Any]]:
    """聚合“一条症状证据一行”的知识表，并保留命中的原始记录。"""
    grouped: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for row in rows:
        raw_dimension = row.get(dimension_field)
        if not isinstance(raw_dimension, str) or not raw_dimension.strip():
            continue
        raw_subtype = row.get("subtype")
        subtype = (
            raw_subtype.strip()
            if isinstance(raw_subtype, str) and raw_subtype.strip()
            else None
        )
        grouped.setdefault((raw_dimension.strip(), subtype), []).append(row)

    result: list[dict[str, Any]] = []
    for (dimension, subtype), group_rows in grouped.items():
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
        matched_record_ids = [
            record["record_id"]
            for record in evidence_records
            if record.get("record_id") is not None
        ]
        item = {
            "record_id": min(matched_record_ids) if matched_record_ids else None,
            "record_ids": matched_record_ids,
            output_field: dimension,
            "subtype": subtype,
            "typical_symptoms": knowledge_symptoms,
            "evidence_strength": max(raw_scores) if raw_scores else None,
            "evidence_strength_aggregation": "max_of_matched_database_records",
            "evidence_records": evidence_records,
            "source_table": source_table,
            "knowledge_mode": "database",
        }
        enrich_matches(item, matches)
        result.append(item)

    result.sort(key=candidate_sort_key)
    return result
