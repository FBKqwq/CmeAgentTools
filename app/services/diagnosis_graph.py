from __future__ import annotations

from typing import Any

from app import neo4j_db


# 当前图谱没有“疾病→证候”直接关系。诊断候选必须通过患者命中的共享症状桥接，
# 不能把这条两跳路径伪装成图谱中的疾病—证候原生关系。
DIAGNOSIS_BRIDGE_CYPHER = """
UNWIND $symptom_names AS patient_symptom
MATCH (symptom:`症状` {name: patient_symptom})
MATCH (disease:`疾病`)-[:`包含症状`]->(symptom)-[:`四诊审证`]->(syndrome:`证候`)
WITH disease,
     syndrome,
     collect(DISTINCT {
       name: symptom.name,
       four_diagnostics: symptom.`四诊`
     }) AS matched_symptoms
ORDER BY size(matched_symptoms) DESC, disease.name, syndrome.name
LIMIT $limit
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(location:`病位`)
WITH disease, syndrome, matched_symptoms,
     collect(DISTINCT {name: location.name, aliases: location.aliases}) AS locations
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(nature:`病性`)
WITH disease, syndrome, matched_symptoms, locations,
     collect(DISTINCT {name: nature.name, aliases: nature.aliases}) AS natures
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(trend:`病势`)
RETURN elementId(disease) AS diagnosis_element_id,
       disease.name AS diagnosis_name,
       disease.aliases AS diagnosis_aliases,
       disease.code AS diagnosis_code,
       disease.number AS diagnosis_number,
       elementId(syndrome) AS syndrome_element_id,
       syndrome.name AS syndrome_name,
       syndrome.aliases AS syndrome_aliases,
       syndrome.code AS syndrome_code,
       syndrome.number AS syndrome_number,
       matched_symptoms,
       locations,
       natures,
       collect(DISTINCT {name: trend.name, aliases: trend.aliases}) AS trends
ORDER BY size(matched_symptoms) DESC, diagnosis_name, syndrome_name
"""


VERIFY_DIAGNOSIS_PAIR_CYPHER = """
MATCH (disease:`疾病`)
WHERE elementId(disease) = $diagnosis_element_id
  AND disease.name = $diagnosis_name
MATCH (syndrome:`证候`)
WHERE elementId(syndrome) = $syndrome_element_id
  AND syndrome.name = $syndrome_name
OPTIONAL MATCH (disease)-[:`包含症状`]->(symptom:`症状`)-[:`四诊审证`]->(syndrome)
WHERE symptom.name IN $symptom_names
WITH disease, syndrome,
     collect(DISTINCT {
       name: symptom.name,
       four_diagnostics: symptom.`四诊`
     }) AS matched_symptoms
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(location:`病位`)
WITH disease, syndrome, matched_symptoms,
     collect(DISTINCT {name: location.name, aliases: location.aliases}) AS locations
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(nature:`病性`)
WITH disease, syndrome, matched_symptoms, locations,
     collect(DISTINCT {name: nature.name, aliases: nature.aliases}) AS natures
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(trend:`病势`)
RETURN elementId(disease) AS diagnosis_element_id,
       disease.name AS diagnosis_name,
       disease.aliases AS diagnosis_aliases,
       disease.code AS diagnosis_code,
       disease.number AS diagnosis_number,
       elementId(syndrome) AS syndrome_element_id,
       syndrome.name AS syndrome_name,
       syndrome.aliases AS syndrome_aliases,
       syndrome.code AS syndrome_code,
       syndrome.number AS syndrome_number,
       matched_symptoms,
       locations,
       natures,
       collect(DISTINCT {name: trend.name, aliases: trend.aliases}) AS trends
LIMIT 1
"""


def load_bridge_candidates(
    symptom_names: list[str],
    *,
    limit: int = 200,
) -> list[dict[str, Any]]:
    names = list(
        dict.fromkeys(
            str(item).strip() for item in symptom_names if str(item).strip()
        )
    )[:50]
    if not names:
        return []
    return neo4j_db.query_readonly(
        DIAGNOSIS_BRIDGE_CYPHER,
        {
            "symptom_names": names,
            "limit": min(max(int(limit), 1), 500),
        },
    )


def verify_diagnosis_pair(
    *,
    diagnosis_element_id: str,
    diagnosis_name: str,
    syndrome_element_id: str,
    syndrome_name: str,
    symptom_names: list[str],
) -> dict[str, Any] | None:
    rows = neo4j_db.query_readonly(
        VERIFY_DIAGNOSIS_PAIR_CYPHER,
        {
            "diagnosis_element_id": diagnosis_element_id,
            "diagnosis_name": diagnosis_name,
            "syndrome_element_id": syndrome_element_id,
            "syndrome_name": syndrome_name,
            "symptom_names": list(dict.fromkeys(symptom_names))[:50],
        },
    )
    return rows[0] if rows else None

