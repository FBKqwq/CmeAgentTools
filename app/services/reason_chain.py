"""推理链：对齐 Java ReasonChain。"""

from __future__ import annotations

from typing import Any

import httpx

from app.config import get_settings
from app.services.symptom_normalize import get_symptom_normalize


def reason(symptom_list: list[str]) -> dict[str, Any]:
    settings = get_settings()
    normalize = get_symptom_normalize()

    normalized_symptoms: list[str] = []
    match_details: list[dict[str, Any]] = []

    for symptom in symptom_list:
        detail = normalize.normalize_with_detail(symptom)
        if detail:
            matched = str(detail[0]["symptom"])
            normalized_symptoms.append(matched)
            match_details.append(
                {
                    "original": symptom,
                    "normalized": matched,
                    "similarity": detail[0].get("similarity"),
                    "matchType": detail[0].get("matchType"),
                }
            )
        else:
            normalized_symptoms.append(symptom)
            match_details.append(
                {
                    "original": symptom,
                    "normalized": symptom,
                    "similarity": 0.0,
                    "matchType": "none",
                }
            )

    payload = {
        "rescatalog_id": settings.tcm_rescatalog_id,
        "symptom_list": normalized_symptoms,
    }
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(settings.tcm_diagnosis_url, json=payload)
        resp.raise_for_status()
        tcm_result = resp.json()

    return {
        "original_symptoms": symptom_list,
        "normalized_symptoms": normalized_symptoms,
        "match_details": match_details,
        "diagnosis": tcm_result,
    }
