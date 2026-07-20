from __future__ import annotations

from typing import Any

from app import db
from app.services.knowledge_common import group_row_symptom_mapping

SOURCE_TABLE = "sanjiao_symptom_mapping"


def query_symptom_mapping(symptom_list: list[str]) -> list[dict[str, Any]]:
    rows = db.query_list_readonly(
        "SELECT id, symptom, jiao, subtype, evidence_score, source_text, "
        "create_time FROM sanjiao_symptom_mapping ORDER BY id LIMIT 200"
    )
    return group_row_symptom_mapping(
        rows,
        symptom_list,
        dimension_field="jiao",
        output_field="jiao",
        source_table=SOURCE_TABLE,
    )
