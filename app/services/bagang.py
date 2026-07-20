"""八纲知识查询：对齐 Java BaGangSelect + SQL 映射。"""

from __future__ import annotations

from typing import Any

from app import db


def query_theory(dimensions: list[str] | None = None) -> list[dict[str, Any]]:
    if dimensions:
        result: list[dict[str, Any]] = []
        sql = (
            "SELECT id, dimension, definition, formation_causes, key_symptoms, "
            "tongue, pulse, treatment_principle, keywords "
            "FROM bagang_theory WHERE dimension = %s"
        )
        for dim in dimensions:
            result.extend(db.query_list(sql, (dim,)))
        return result

    return db.query_list(
        "SELECT id, dimension, definition, formation_causes, key_symptoms, "
        "tongue, pulse, treatment_principle, keywords FROM bagang_theory"
    )


def query_symptom_mapping(symptom_list: list[str]) -> list[dict[str, Any]]:
    if not symptom_list:
        return []
    placeholders = ", ".join(["%s"] * len(symptom_list))
    sql = (
        "SELECT symptom_keyword, bagang_dimension, evidence_strength, mechanism "
        f"FROM bagang_symptom_mapping WHERE symptom_keyword IN ({placeholders})"
    )
    rows = db.query_list(sql, tuple(symptom_list))
    rows.sort(key=lambda x: int(x.get("evidence_strength") or 0), reverse=True)
    return rows


def query_differentiation(dimensions: list[str] | None = None) -> list[dict[str, Any]]:
    if dimensions:
        result: list[dict[str, Any]] = []
        sql = (
            "SELECT id, dimension, condition_a, condition_b, differentiation_points, key_question "
            "FROM bagang_differentiation WHERE dimension = %s"
        )
        for dim in dimensions:
            result.extend(db.query_list(sql, (dim,)))
        return result

    # Java 无 dimensions 时 dataId 为 BagangDifferentiation.Select，此处查全表
    return db.query_list(
        "SELECT id, dimension, condition_a, condition_b, differentiation_points, key_question "
        "FROM bagang_differentiation"
    )


def query_transformation(
    dimension: str | None = None,
    from_state: str | None = None,
) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, dimension, from_state, to_state, transform_condition, example "
        "FROM bagang_transformation WHERE 1=1"
    )
    params: list[Any] = []
    if dimension:
        sql += " AND dimension = %s"
        params.append(dimension)
    if from_state:
        sql += " AND from_state = %s"
        params.append(from_state)
    return db.query_list(sql, params)
