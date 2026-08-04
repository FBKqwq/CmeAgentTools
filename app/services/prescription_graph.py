from __future__ import annotations

from typing import Any

from app import neo4j_db


SYNDROME_CATALOG_CYPHER = """
MATCH (syndrome:`证候`)
OPTIONAL MATCH (symptom:`症状`)-[:`四诊审证`]->(syndrome)
WITH syndrome, collect(DISTINCT symptom.name)[0..200] AS symptoms
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(location:`病位`)
WITH syndrome, symptoms, collect(DISTINCT location.name) AS locations
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(nature:`病性`)
WITH syndrome, symptoms, locations, collect(DISTINCT nature.name) AS natures
OPTIONAL MATCH (syndrome)-[:`四诊审证`]->(trend:`病势`)
RETURN syndrome.name AS name,
       syndrome.aliases AS aliases,
       symptoms,
       locations,
       natures,
       collect(DISTINCT trend.name) AS trends
ORDER BY syndrome.name
LIMIT $limit
"""


FORMULA_PATHS_CYPHER = """
MATCH (syndrome:`证候`)-[:`求因明机`]->(mechanism:`病机`)
      -[:`明机立法`]->(treatment:`治法`)
      -[:`立法组方`]->(formula:`方剂`)
WHERE syndrome.name IN $syndrome_names
CALL (formula) {
  OPTIONAL MATCH (formula)-[usage:`组方用药`]->(medicine:`药物`)
  RETURN collect(DISTINCT {
    name: medicine.name,
    dosage_grams: usage.`用量（克）`,
    role: usage.`君臣佐使`
  }) AS medicines
}
CALL (formula) {
  OPTIONAL MATCH (formula)-[:`来源`]->(source:`来源`)
  RETURN collect(DISTINCT source.name) AS sources
}
RETURN syndrome.name AS syndrome_name,
       mechanism.name AS mechanism_name,
       treatment.name AS treatment_name,
       toString(formula.code) AS formula_code,
       formula.name AS formula_name,
       formula.aliases AS formula_aliases,
       medicines,
       sources
ORDER BY syndrome.name, formula.code, mechanism.name, treatment.name
LIMIT $limit
"""


FORMULA_DETAIL_CYPHER = """
MATCH (formula:`方剂`)
WHERE toString(formula.code) = $formula_code
CALL (formula) {
  OPTIONAL MATCH (formula)-[usage:`组方用药`]->(medicine:`药物`)
  RETURN collect(DISTINCT {
    name: medicine.name,
    dosage_grams: usage.`用量（克）`,
    role: usage.`君臣佐使`
  }) AS medicines
}
CALL (formula) {
  OPTIONAL MATCH (formula)-[:`来源`]->(source:`来源`)
  RETURN collect(DISTINCT source.name) AS sources
}
RETURN toString(formula.code) AS formula_code,
       formula.name AS formula_name,
       medicines,
       sources
LIMIT 1
"""


def load_syndrome_catalog(limit: int = 5000) -> list[dict[str, Any]]:
    return neo4j_db.query_readonly(
        SYNDROME_CATALOG_CYPHER,
        {"limit": min(max(int(limit), 1), 5000)},
    )


def load_formula_paths(
    syndrome_names: list[str],
    limit: int = 500,
) -> list[dict[str, Any]]:
    names = list(dict.fromkeys(str(item).strip() for item in syndrome_names if str(item).strip()))
    if not names:
        return []
    return neo4j_db.query_readonly(
        FORMULA_PATHS_CYPHER,
        {
            "syndrome_names": names[:10],
            "limit": min(max(int(limit), 1), 500),
        },
    )


def load_formula_detail(formula_code: str) -> dict[str, Any] | None:
    rows = neo4j_db.query_readonly(
        FORMULA_DETAIL_CYPHER,
        {"formula_code": str(formula_code).strip()},
    )
    return rows[0] if rows else None
