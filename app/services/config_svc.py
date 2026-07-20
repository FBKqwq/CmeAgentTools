"""配置查询：对齐 Java ConfigSelect / DiseaseGroup。"""

from __future__ import annotations

import json
from typing import Any

from app import db


def select_config(disease_id: str, doctor_id: str, type_: str) -> list[dict[str, Any]]:
    rows = db.query_list(
        "SELECT * FROM process_config "
        "WHERE disease_id = %s AND doctor_id = %s AND type = %s",
        (disease_id, doctor_id, type_),
    )
    for item in rows:
        variables = item.get("variables")
        if isinstance(variables, str) and variables.strip():
            text = variables.strip()
            try:
                if text.startswith("[") or text.startswith("{"):
                    item["variables"] = json.loads(text)
            except Exception:  # noqa: BLE001
                pass
    return rows


def select_disease_group() -> list[dict[str, Any]]:
    return db.query_list("SELECT * FROM disease_group")
