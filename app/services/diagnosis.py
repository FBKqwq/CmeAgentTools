from __future__ import annotations

import hashlib
import json
import re
from difflib import SequenceMatcher
from typing import Any, Iterable

from app.services import diagnosis_graph, prescription

# 诊断主专家需要逐候选审计。过宽的症状桥接召回会同时放大噪声和模型
# 输出规模；保留前 8 个候选，既覆盖主要鉴别项，也避免结构化裁决被截断。
MAX_GRAPH_CANDIDATES = 8
GRAPH_QUERY_LIMIT = 200
MIN_NEIGHBOR_SIMILARITY = 0.45
MAX_FALLBACK_EVIDENCE_ITEMS = 100

_NORMALIZE_RE = re.compile(r"[\s，。；;、,:：/|（）()\[\]【】《》<>_-]+")
_ASSERTION_SPLIT_RE = re.compile(r"[，,。；;！？!?\n\r]+")
_NEGATED_ASSERTION_RE = re.compile(
    r"^(?:我|患者|平时|目前|倒|也|并|且|就是|只是|有时|偶尔|\s)*"
    r"(?:无|没有|没|未见|未诉|否认|不伴|并无|不怎么|不太|不觉(?:得)?|不喜欢|不想)"
)
_OPPOSITES = {
    "表": "里",
    "里": "表",
    "寒": "热",
    "热": "寒",
    "虚": "实",
    "实": "虚",
    "阴": "阳",
    "阳": "阴",
}
_MATCH_MODE_RANK = {
    "exact_name": 4,
    "alias": 3,
    "graph_node_neighbor": 2,
    "symptom_bridge": 1,
}


class DiagnosisDependencyError(RuntimeError):
    pass


def _normalize(value: Any) -> str:
    return _NORMALIZE_RE.sub("", str(value or "")).lower()


def _unique_strings(values: Iterable[Any], limit: int | None = None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value is None:
            continue
        items = value if isinstance(value, list) else [value]
        for item in items:
            if not isinstance(item, (str, int, float)):
                continue
            text = str(item).strip()
            key = _normalize(text)
            if not key or key in seen:
                continue
            result.append(text)
            seen.add(key)
            if limit is not None and len(result) >= limit:
                return result
    return result


def _walk_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            result.extend(_walk_strings(item))
        return result
    if isinstance(value, dict):
        result = []
        for item in value.values():
            result.extend(_walk_strings(item))
        return result
    return []


def _values_for_keys(value: Any, accepted_keys: set[str]) -> list[Any]:
    result: list[Any] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if _normalize(key) in accepted_keys:
                result.append(item)
            result.extend(_values_for_keys(item, accepted_keys))
    elif isinstance(value, list):
        for item in value:
            result.extend(_values_for_keys(item, accepted_keys))
    return result


def extract_expert_terms(case_state: dict[str, Any]) -> list[str]:
    accepted = {
        "conclusion",
        "finalassessment",
        "primarysyndrome",
        "syndromecandidates",
        "syndrome",
        "syndromename",
        "证候",
        "证型",
        "diseasename",
        "diagnosisname",
        "疾病",
        "病名",
        "bagang",
        "八纲",
        "mechanism",
        "pathogenesis",
        "病机",
    }
    strings: list[str] = []
    for value in _values_for_keys(case_state, accepted):
        strings.extend(_walk_strings(value))
    return _unique_strings(strings, 100)


def _snapshot_audit_fields(case_state: dict[str, Any]) -> dict[str, list[str]]:
    def collect(keys: set[str]) -> list[str]:
        strings: list[str] = []
        for value in _values_for_keys(case_state, keys):
            strings.extend(_walk_strings(value))
        return _unique_strings(strings, 50)

    return {
        "excluded_directions": collect(
            {"excludeddirections", "excluded", "排除方向", "已排除方向"}
        ),
        "conflicts": collect({"conflicts", "conflict", "冲突"}),
        "remaining_uncertainty": collect(
            {
                "unresolveddimensions",
                "uncertainty",
                "uncertainties",
                "未决维度",
                "不确定性",
            }
        ),
    }


def _clean_aliases(value: Any) -> list[str]:
    if isinstance(value, list):
        return _unique_strings(value)
    if isinstance(value, str):
        return _unique_strings(re.split(r"[、,，;；/|]", value))
    return []


def _clean_facets(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            if name:
                names.append(name)
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())
    return _unique_strings(names)


def _clean_matched_symptoms(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        key = _normalize(name)
        if not key or key in seen:
            continue
        result.append(
            {
                "type": "graph_symptom_bridge",
                "value": name,
                "four_diagnostics": item.get("four_diagnostics"),
            }
        )
        seen.add(key)
    return sorted(result, key=lambda item: item["value"])


def _split_positive_assertions(value: Any) -> list[str]:
    """保守保留患者阳性事实片段，过滤明确否认和排除陈述。"""
    if not isinstance(value, str):
        return []
    result: list[str] = []
    for part in _ASSERTION_SPLIT_RE.split(value):
        text = part.strip()
        if len(text) < 2 or "排除" in text or _NEGATED_ASSERTION_RE.search(text):
            continue
        # 阶段证据常用“患者事实→辨证解释”；召回症状时只保留箭头前事实。
        text = text.split("→", 1)[0].strip()
        if len(text) >= 2:
            result.append(text[:300])
    return result


def _fallback_snapshot_evidence(case_state: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(value: Any, source_ref: str) -> None:
        for text in _split_positive_assertions(value):
            key = (text, source_ref)
            if key in seen:
                continue
            items.append({"text": text, "source_ref": f"snapshot:{source_ref}"})
            seen.add(key)

    patient = case_state.get("patient")
    if isinstance(patient, dict):
        add(patient.get("chief_complaint"), "patient.chief_complaint")

    stages = case_state.get("stages")
    if isinstance(stages, dict):
        for stage_key, stage in stages.items():
            if not isinstance(stage, dict):
                continue
            questions = stage.get("questions")
            if isinstance(questions, list):
                for index, question in enumerate(questions):
                    if not isinstance(question, dict) or question.get("status") != "answered":
                        continue
                    question_no = question.get("question_no", index + 1)
                    add(
                        question.get("answer"),
                        f"stages.{stage_key}.questions.{question_no}.answer",
                    )
            evidence = stage.get("evidence")
            if isinstance(evidence, list):
                for index, record in enumerate(evidence):
                    statement = (
                        record.get("statement") if isinstance(record, dict) else record
                    )
                    add(statement, f"stages.{stage_key}.evidence.{index}.statement")
            if len(items) >= MAX_FALLBACK_EVIDENCE_ITEMS:
                return items[:MAX_FALLBACK_EVIDENCE_ITEMS]
    return items[:MAX_FALLBACK_EVIDENCE_ITEMS]


def _patient_terms_with_provenance(
    case_state: dict[str, Any],
) -> tuple[list[str], list[dict[str, Any]], str]:
    explicit_terms = prescription.extract_patient_terms(case_state)
    if explicit_terms:
        return (
            explicit_terms,
            [
                {
                    "value": term,
                    "source_refs": ["snapshot:patient.structured_four_diagnostics"],
                }
                for term in explicit_terms
            ],
            "structured_patient_fields",
        )

    evidence_items = _fallback_snapshot_evidence(case_state)
    if not evidence_items:
        return [], [], "missing"
    try:
        rows = diagnosis_graph.resolve_symptom_terms(
            evidence_items,
            limit=100,
        )
    except Exception as exc:  # noqa: BLE001
        raise DiagnosisDependencyError("diagnosis symptom resolution failed") from exc
    provenance: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        provenance.append(
            {
                "value": name,
                "source_refs": _unique_strings(row.get("source_refs") or [], 20),
            }
        )
    terms = _unique_strings((item["value"] for item in provenance), 50)
    return terms, provenance, "snapshot_evidence_fallback"


def _extract_bagang(case_state: dict[str, Any]) -> dict[str, str]:
    candidates: list[Any] = []
    stages = case_state.get("stages")
    if isinstance(stages, dict):
        candidates.append(stages.get("bagang"))
    candidates.extend(_values_for_keys(case_state, {"bagang", "八纲"}))
    key_map = {
        "surfaceinterior": "surface_interior",
        "表里": "surface_interior",
        "coldheat": "cold_heat",
        "寒热": "cold_heat",
        "deficiencyexcess": "deficiency_excess",
        "虚实": "deficiency_excess",
        "yinyang": "yin_yang",
        "阴阳": "yin_yang",
    }
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        conclusion = (
            candidate.get("conclusion")
            if isinstance(candidate.get("conclusion"), dict)
            else candidate
        )
        result: dict[str, str] = {}
        for key, value in conclusion.items():
            mapped = key_map.get(_normalize(key))
            if mapped and isinstance(value, str) and value.strip():
                result[mapped] = value.strip()
        if result:
            return result
    return {}


def _bagang_alignment(
    bagang: dict[str, str],
    locations: list[str],
    natures: list[str],
) -> dict[str, Any]:
    graph_facets = {_normalize(item): item for item in [*locations, *natures]}
    details: list[dict[str, str]] = []
    conflicts: list[dict[str, str]] = []
    for dimension, patient_value in bagang.items():
        normalized_value = _normalize(patient_value)
        if normalized_value in graph_facets:
            details.append(
                {
                    "dimension": dimension,
                    "patient_value": patient_value,
                    "graph_value": graph_facets[normalized_value],
                }
            )
        opposite = _normalize(_OPPOSITES.get(patient_value, ""))
        if opposite and opposite in graph_facets:
            conflicts.append(
                {
                    "dimension": dimension,
                    "patient_value": patient_value,
                    "graph_value": graph_facets[opposite],
                }
            )
    if conflicts:
        status = "conflicted"
    elif details:
        status = "aligned"
    else:
        status = "unknown"
    return {"status": status, "details": details, "conflicts": conflicts}


def _name_match(name: str, aliases: list[str], terms: list[str]) -> tuple[str, float]:
    name_key = _normalize(name)
    alias_keys = {_normalize(item) for item in aliases}
    term_keys = [_normalize(item) for item in terms if _normalize(item)]
    if name_key and name_key in term_keys:
        return "exact_name", 1.0
    if alias_keys.intersection(term_keys):
        return "alias", 0.9
    best = max(
        (
            SequenceMatcher(None, term_key, candidate).ratio()
            for term_key in term_keys
            for candidate in [name_key, *alias_keys]
            if candidate
        ),
        default=0.0,
    )
    if best >= MIN_NEIGHBOR_SIMILARITY:
        return "graph_node_neighbor", round(best, 4)
    return "symptom_bridge", 0.0


def _pair_ref(
    snapshot_version: str,
    snapshot_digest: str,
    diagnosis_element_id: str,
    syndrome_element_id: str,
    matched_symptom_names: list[str],
) -> str:
    raw = "|".join(
        [
            snapshot_version,
            snapshot_digest,
            diagnosis_element_id,
            syndrome_element_id,
            *sorted(_normalize(item) for item in matched_symptom_names),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _public_similar_case(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if not value:
        return None
    case_identity = "|".join(
        [str(value.get("case_name") or ""), str(value.get("source") or "")]
    )
    return {
        "case_ref": (
            "similar_case:"
            + hashlib.sha256(case_identity.encode("utf-8")).hexdigest()[:16]
        ),
        "match_rate": value.get("match_rate"),
        "matched_count": value.get("matched_count"),
        "matched_symptoms": value.get("matched_symptoms") or [],
        "diagnosis": value.get("diagnosis"),
        "syndrome": value.get("syndrome"),
        "source": value.get("source"),
        "evidence_semantics": "similar_case_support_not_patient_fact_or_final_diagnosis",
    }


def _candidate_from_row(
    row: dict[str, Any],
    *,
    snapshot_version: str,
    snapshot_digest: str,
    patient_terms: list[str],
    expert_terms: list[str],
    bagang: dict[str, str],
    similar_case: dict[str, Any] | None,
    patient_term_provenance: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    diagnosis_name = str(row.get("diagnosis_name") or "").strip()
    syndrome_name = str(row.get("syndrome_name") or "").strip()
    diagnosis_element_id = str(row.get("diagnosis_element_id") or "").strip()
    syndrome_element_id = str(row.get("syndrome_element_id") or "").strip()
    if not all(
        [
            diagnosis_name,
            syndrome_name,
            diagnosis_element_id,
            syndrome_element_id,
        ]
    ):
        return None

    diagnosis_aliases = _clean_aliases(row.get("diagnosis_aliases"))
    syndrome_aliases = _clean_aliases(row.get("syndrome_aliases"))
    matched_evidence = _clean_matched_symptoms(row.get("matched_symptoms"))
    matched_names = [item["value"] for item in matched_evidence]
    locations = _clean_facets(row.get("locations"))
    natures = _clean_facets(row.get("natures"))
    trends = _clean_facets(row.get("trends"))
    etiologies = _clean_facets(row.get("etiologies"))
    mechanisms = _clean_facets(row.get("mechanisms"))
    alignment = _bagang_alignment(bagang, locations, natures)

    provenance_by_term = {
        _normalize(item.get("value")): list(item.get("source_refs") or [])
        for item in (patient_term_provenance or [])
        if isinstance(item, dict) and _normalize(item.get("value"))
    }
    for item in matched_evidence:
        item["snapshot_refs"] = provenance_by_term.get(_normalize(item["value"]), [])

    similar_terms = []
    if similar_case:
        similar_terms = _unique_strings(
            [similar_case.get("diagnosis"), similar_case.get("syndrome")]
        )
    # 疾病名可以与患者已规范化的主症同名（如“心悸”）。该信号只用于
    # 召回排序，不等价于确诊；最终仍须通过候选守卫与图谱终审。
    diagnosis_mode, diagnosis_match = _name_match(
        diagnosis_name,
        diagnosis_aliases,
        [*patient_terms, *expert_terms, *similar_terms],
    )
    syndrome_mode, syndrome_match = _name_match(
        syndrome_name, syndrome_aliases, [*expert_terms, *similar_terms]
    )

    symptom_strength = min(len(matched_names) / 4.0, 1.0)
    symptom_coverage = len(matched_names) / max(len(patient_terms), 1)
    bagang_score = {"aligned": 1.0, "unknown": 0.5, "conflicted": 0.0}[
        alignment["status"]
    ]
    expert_score = max(diagnosis_match, syndrome_match)
    similar_score = 0.0
    if similar_terms:
        similar_score = max(
            _name_match(diagnosis_name, diagnosis_aliases, similar_terms)[1],
            _name_match(syndrome_name, syndrome_aliases, similar_terms)[1],
        )
    ranking_score = (
        0.35 * symptom_strength
        + 0.15 * symptom_coverage
        + 0.25 * bagang_score
        + 0.15 * expert_score
        + 0.10 * similar_score
    )
    pair_ref = _pair_ref(
        snapshot_version,
        snapshot_digest,
        diagnosis_element_id,
        syndrome_element_id,
        matched_names,
    )
    evidence_refs = [
        f"graph:disease:{diagnosis_element_id}",
        f"graph:syndrome:{syndrome_element_id}",
        *[
            "graph:bridge:"
            + hashlib.sha256(
                f"{diagnosis_element_id}|{item}|{syndrome_element_id}".encode("utf-8")
            ).hexdigest()[:24]
            for item in matched_names
        ],
    ]
    evidence_refs.extend(
        ref
        for item in matched_evidence
        for ref in item.get("snapshot_refs", [])
        if isinstance(ref, str) and ref.strip()
    )
    evidence_refs = _unique_strings(evidence_refs, 100)
    return {
        "pair_ref": pair_ref,
        "association_mode": "shared_patient_symptom_bridge",
        "direct_disease_syndrome_relation": False,
        "diagnosis": {
            "element_id": diagnosis_element_id,
            "name": diagnosis_name,
            "aliases": diagnosis_aliases,
            "code": row.get("diagnosis_code"),
            "number": row.get("diagnosis_number"),
            "match_mode": diagnosis_mode,
        },
        "syndrome": {
            "element_id": syndrome_element_id,
            "name": syndrome_name,
            "aliases": syndrome_aliases,
            "code": row.get("syndrome_code"),
            "number": row.get("syndrome_number"),
            "match_mode": syndrome_mode,
        },
        "matched_patient_evidence": matched_evidence,
        "locations": locations,
        "natures": natures,
        "trends": trends,
        "etiologies": etiologies,
        "mechanisms": mechanisms,
        "bagang_alignment": alignment,
        "ranking_score": round(ranking_score, 4),
        "score_components": {
            "shared_symptom_strength": round(symptom_strength, 4),
            "patient_term_coverage": round(symptom_coverage, 4),
            "bagang_alignment": round(bagang_score, 4),
            "snapshot_expert_name_match": round(expert_score, 4),
            "similar_case_name_support": round(similar_score, 4),
        },
        "score_semantics": "retrieval_ranking_not_diagnosis_probability",
        "node_match_priority": (
            _MATCH_MODE_RANK[diagnosis_mode]
            + _MATCH_MODE_RANK[syndrome_mode]
        ),
        "evidence_refs": evidence_refs,
    }


def _candidate_differences(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(candidates) < 2:
        return []
    first = candidates[0]
    result: list[dict[str, Any]] = []
    first_symptoms = {
        item["value"] for item in first.get("matched_patient_evidence", [])
    }
    for other in candidates[1:5]:
        other_symptoms = {
            item["value"] for item in other.get("matched_patient_evidence", [])
        }
        first_locations = set(first.get("locations") or [])
        other_locations = set(other.get("locations") or [])
        first_natures = set(first.get("natures") or [])
        other_natures = set(other.get("natures") or [])
        first_trends = set(first.get("trends") or [])
        other_trends = set(other.get("trends") or [])
        first_etiologies = set(first.get("etiologies") or [])
        other_etiologies = set(other.get("etiologies") or [])
        first_mechanisms = set(first.get("mechanisms") or [])
        other_mechanisms = set(other.get("mechanisms") or [])
        discriminating_dimensions: list[str] = []
        if first["bagang_alignment"]["status"] != other["bagang_alignment"]["status"]:
            discriminating_dimensions.append("八纲一致性")
        if first_locations != other_locations:
            discriminating_dimensions.append("病位")
        if first_natures != other_natures:
            discriminating_dimensions.append("病性与邪正")
        if first_etiologies != other_etiologies:
            discriminating_dimensions.append("病因")
        if first_mechanisms != other_mechanisms:
            discriminating_dimensions.append("病机")
        if first_trends != other_trends:
            discriminating_dimensions.append("病势")
        if first_symptoms != other_symptoms:
            discriminating_dimensions.append("患者症状证据")
        result.append(
            {
                "candidate_refs": [first["pair_ref"], other["pair_ref"]],
                "different_diagnosis": (
                    first["diagnosis"]["name"] != other["diagnosis"]["name"]
                ),
                "different_syndrome": (
                    first["syndrome"]["name"] != other["syndrome"]["name"]
                ),
                "only_first_symptoms": sorted(first_symptoms - other_symptoms),
                "only_other_symptoms": sorted(other_symptoms - first_symptoms),
                "only_first_locations": sorted(first_locations - other_locations),
                "only_other_locations": sorted(other_locations - first_locations),
                "only_first_natures": sorted(first_natures - other_natures),
                "only_other_natures": sorted(other_natures - first_natures),
                "only_first_etiologies": sorted(first_etiologies - other_etiologies),
                "only_other_etiologies": sorted(other_etiologies - first_etiologies),
                "only_first_mechanisms": sorted(first_mechanisms - other_mechanisms),
                "only_other_mechanisms": sorted(other_mechanisms - first_mechanisms),
                "only_first_trends": sorted(first_trends - other_trends),
                "only_other_trends": sorted(other_trends - first_trends),
                "discriminating_dimensions": discriminating_dimensions,
                "bagang_statuses": [
                    first["bagang_alignment"]["status"],
                    other["bagang_alignment"]["status"],
                ],
                "ranking_gap": round(
                    first["ranking_score"] - other["ranking_score"], 4
                ),
            }
        )
    return result


def search_evidence(
    case_state: dict[str, Any],
    snapshot_version: str,
) -> dict[str, Any]:
    snapshot_digest = _snapshot_digest(case_state)
    audit_fields = _snapshot_audit_fields(case_state)
    patient_terms, patient_term_provenance, patient_term_source = (
        _patient_terms_with_provenance(case_state)
    )
    bagang = _extract_bagang(case_state)
    if prescription.has_blocking_risk_or_conflict(case_state):
        return {
            "status": "insufficient",
            "snapshot_version": snapshot_version,
            "snapshot_digest": snapshot_digest,
            "similar_cases": [],
            "graph_candidates": [],
            "candidate_differences": [],
            "evidence_gaps": ["unresolved_risk_or_expert_conflict"],
            "bagang": bagang,
            **audit_fields,
            "meta": {
                "similar_case_unavailable": False,
                "similar_case_status": "not_queried",
                "similar_case_not_found": False,
                "graph_unavailable": False,
                "raw_score_is_probability": False,
            },
        }
    if not patient_terms:
        return {
            "status": "insufficient",
            "snapshot_version": snapshot_version,
            "snapshot_digest": snapshot_digest,
            "similar_cases": [],
            "graph_candidates": [],
            "candidate_differences": [],
            "evidence_gaps": ["patient_standardized_symptoms_tongue_pulse_missing"],
            "patient_term_source": patient_term_source,
            "patient_term_evidence": patient_term_provenance,
            "bagang": bagang,
            **audit_fields,
            "meta": {
                "similar_case_unavailable": False,
                "similar_case_status": "not_queried",
                "similar_case_not_found": False,
                "graph_unavailable": False,
                "raw_score_is_probability": False,
            },
        }

    similar_case, similar_case_status = prescription.fetch_similar_case_with_status(
        patient_terms
    )
    try:
        rows = diagnosis_graph.load_bridge_candidates(
            patient_terms, limit=GRAPH_QUERY_LIMIT
        )
    except Exception as exc:  # noqa: BLE001
        raise DiagnosisDependencyError("diagnosis graph query failed") from exc

    expert_terms = extract_expert_terms(case_state)
    candidates = [
        candidate
        for row in rows
        if (
            candidate := _candidate_from_row(
                row,
                snapshot_version=snapshot_version,
                snapshot_digest=snapshot_digest,
                patient_terms=patient_terms,
                expert_terms=expert_terms,
                bagang=bagang,
                similar_case=similar_case,
                patient_term_provenance=patient_term_provenance,
            )
        )
        is not None
    ]
    candidates.sort(
        key=lambda item: (
            item["bagang_alignment"]["status"] == "conflicted",
            -item["node_match_priority"],
            -item["ranking_score"],
            -len(item["matched_patient_evidence"]),
            item["diagnosis"]["name"],
            item["syndrome"]["name"],
        )
    )
    candidates = candidates[:MAX_GRAPH_CANDIDATES]

    for index, candidate in enumerate(candidates):
        guard_reasons: list[str] = []
        if len(bagang) < 4:
            guard_reasons.append("bagang_dimensions_incomplete")
        if len(candidate["matched_patient_evidence"]) < 2:
            guard_reasons.append("less_than_two_shared_patient_symptoms")
        if candidate["bagang_alignment"]["status"] == "conflicted":
            guard_reasons.append("candidate_conflicts_with_bagang")
        if candidate["ranking_score"] < 0.55:
            guard_reasons.append("candidate_ranking_below_finalize_threshold")
        if index > 0:
            guard_reasons.append("candidate_is_not_top_ranked")
        elif (
            len(candidates) > 1
            and candidate["ranking_score"] - candidates[1]["ranking_score"] < 0.08
        ):
            guard_reasons.append("top_candidates_not_separable")
        candidate["finalization_guard"] = {
            "base_eligible": not guard_reasons,
            "reasons": guard_reasons,
            "expert_review_may_resolve": bool(guard_reasons)
            and all(
                reason
                in {
                    "top_candidates_not_separable",
                    "candidate_is_not_top_ranked",
                }
                for reason in guard_reasons
            ),
        }

    gaps: list[str] = []
    if len(bagang) < 4:
        gaps.append("bagang_dimensions_incomplete")
    if not candidates:
        gaps.append("no_disease_symptom_syndrome_bridge_hit")
    else:
        if len(candidates[0]["matched_patient_evidence"]) < 2:
            gaps.append("top_candidate_has_less_than_two_shared_symptoms")
        if candidates[0]["bagang_alignment"]["status"] == "conflicted":
            gaps.append("top_candidate_conflicts_with_bagang")
        if (
            len(candidates) > 1
            and candidates[0]["ranking_score"] - candidates[1]["ranking_score"]
            < 0.08
        ):
            gaps.append("top_candidates_not_separable_by_retrieval_evidence")

    public_case = _public_similar_case(similar_case)
    return {
        "status": "evidence_ready" if candidates else "insufficient",
        "snapshot_version": snapshot_version,
        "snapshot_digest": snapshot_digest,
        "patient_term_count": len(patient_terms),
        "patient_term_source": patient_term_source,
        "patient_term_evidence": patient_term_provenance,
        "bagang": bagang,
        **audit_fields,
        "similar_cases": [public_case] if public_case else [],
        "graph_candidates": candidates,
        "candidate_differences": _candidate_differences(candidates),
        "evidence_gaps": gaps,
        "meta": {
            "similar_case_unavailable": similar_case_status
            in {"dependency_unavailable", "invalid_response"},
            "similar_case_status": similar_case_status,
            "similar_case_not_found": similar_case_status == "no_match",
            "graph_unavailable": False,
            "raw_score_is_probability": False,
            "disease_syndrome_direct_relation_exists": False,
            "association_semantics": "shared_patient_symptom_bridge_not_native_relation",
            "graph_query_limit": GRAPH_QUERY_LIMIT,
        },
    }


def _not_confirmed(
    snapshot_version: str,
    reasons: list[str],
    snapshot_digest: str | None = None,
) -> dict[str, Any]:
    return {
        "status": "not_confirmed",
        "snapshot_version": snapshot_version,
        "snapshot_digest": snapshot_digest,
        "exact_syndrome": None,
        "confirmed_diagnosis": None,
        "pair_ref": None,
        "evidence_refs": [],
        "rejection_reasons": reasons,
        "clinical_review_required": True,
    }


def finalize_diagnosis(
    case_state: dict[str, Any],
    snapshot_version: str,
    selection: dict[str, Any],
    review_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    snapshot_digest = _snapshot_digest(case_state)
    if any(
        not isinstance(result, dict)
        or result.get("mode") != "diagnostic_review"
        or result.get("state_delta") != {}
        or result.get("next_question") is not None
        for result in (review_results or [])
    ):
        return _not_confirmed(
            snapshot_version,
            ["invalid_diagnostic_review_contract"],
            snapshot_digest,
        )
    patient_terms, _patient_term_provenance, _patient_term_source = (
        _patient_terms_with_provenance(case_state)
    )
    if prescription.has_blocking_risk_or_conflict(case_state):
        return _not_confirmed(
            snapshot_version,
            ["unresolved_risk_or_expert_conflict"],
            snapshot_digest,
        )
    if not patient_terms:
        return _not_confirmed(
            snapshot_version,
            ["patient_standardized_symptoms_tongue_pulse_missing"],
            snapshot_digest,
        )
    if len(_extract_bagang(case_state)) < 4:
        return _not_confirmed(
            snapshot_version,
            ["bagang_dimensions_incomplete"],
            snapshot_digest,
        )

    evidence_result = search_evidence(case_state, snapshot_version)
    current_candidates = evidence_result.get("graph_candidates") or []
    selected_candidate = next(
        (
            item
            for item in current_candidates
            if item.get("pair_ref") == selection.get("pair_ref")
            and item.get("diagnosis", {}).get("element_id")
            == selection.get("diagnosis_element_id")
            and item.get("syndrome", {}).get("element_id")
            == selection.get("syndrome_element_id")
        ),
        None,
    )
    if selected_candidate is None:
        return _not_confirmed(
            snapshot_version,
            ["selected_candidate_not_in_fresh_evidence_result"],
            snapshot_digest,
        )
    guard = selected_candidate.get("finalization_guard") or {}
    if not guard.get("base_eligible"):
        reasons = list(guard.get("reasons") or [])
        resolvable = {
            "top_candidates_not_separable",
            "candidate_is_not_top_ranked",
        }
        hard_reasons = [reason for reason in reasons if reason not in resolvable]
        competing_refs = [
            item["pair_ref"]
            for item in current_candidates
            if item["pair_ref"] != selected_candidate["pair_ref"]
            and item["ranking_score"]
            >= selected_candidate["ranking_score"] - 0.08
        ]
        if hard_reasons or not _review_supports_selection(
            review_results or [],
            selected_candidate["pair_ref"],
            competing_refs,
        ):
            return _not_confirmed(
                snapshot_version,
                reasons or ["candidate_not_eligible_for_finalization"],
                snapshot_digest,
            )
    try:
        row = diagnosis_graph.verify_diagnosis_pair(
            diagnosis_element_id=str(selection["diagnosis_element_id"]),
            diagnosis_name=str(selection["diagnosis_name"]),
            syndrome_element_id=str(selection["syndrome_element_id"]),
            syndrome_name=str(selection["syndrome_name"]),
            symptom_names=patient_terms,
        )
    except Exception as exc:  # noqa: BLE001
        raise DiagnosisDependencyError("diagnosis graph finalization failed") from exc
    if not row:
        return _not_confirmed(
            snapshot_version,
            ["selected_graph_nodes_missing_or_changed"],
            snapshot_digest,
        )

    candidate = _candidate_from_row(
        row,
        snapshot_version=snapshot_version,
        snapshot_digest=snapshot_digest,
        patient_terms=patient_terms,
        expert_terms=extract_expert_terms(case_state),
        bagang=_extract_bagang(case_state),
        similar_case=None,
        patient_term_provenance=_patient_term_provenance,
    )
    if not candidate or not candidate["matched_patient_evidence"]:
        return _not_confirmed(
            snapshot_version,
            ["selected_nodes_lack_current_patient_symptom_bridge"],
            snapshot_digest,
        )
    if candidate["pair_ref"] != selection["pair_ref"]:
        return _not_confirmed(
            snapshot_version,
            ["pair_reference_mismatch_or_snapshot_changed"],
            snapshot_digest,
        )
    if candidate["bagang_alignment"]["status"] == "conflicted":
        return _not_confirmed(
            snapshot_version,
            ["selected_candidate_conflicts_with_bagang"],
            snapshot_digest,
        )
    supplied_refs = set(selection.get("evidence_refs") or [])
    current_refs = set(candidate["evidence_refs"])
    if not supplied_refs or not supplied_refs.issubset(current_refs):
        return _not_confirmed(
            snapshot_version,
            ["invalid_or_stale_evidence_reference"],
            snapshot_digest,
        )

    return {
        "status": "confirmed",
        "snapshot_version": snapshot_version,
        "snapshot_digest": snapshot_digest,
        "exact_syndrome": {
            "element_id": candidate["syndrome"]["element_id"],
            "name": candidate["syndrome"]["name"],
            "code": candidate["syndrome"].get("code"),
            "number": candidate["syndrome"].get("number"),
        },
        "confirmed_diagnosis": {
            "element_id": candidate["diagnosis"]["element_id"],
            "name": candidate["diagnosis"]["name"],
            "code": candidate["diagnosis"].get("code"),
            "number": candidate["diagnosis"].get("number"),
        },
        "pair_ref": candidate["pair_ref"],
        "association_mode": candidate["association_mode"],
        "direct_disease_syndrome_relation": False,
        "match_mode": {
            "diagnosis": selected_candidate["diagnosis"]["match_mode"],
            "syndrome": selected_candidate["syndrome"]["match_mode"],
        },
        "matched_patient_evidence": candidate["matched_patient_evidence"],
        "evidence_refs": sorted(supplied_refs),
        "bagang": _extract_bagang(case_state),
        "bagang_alignment": candidate["bagang_alignment"],
        **_snapshot_audit_fields(case_state),
        "clinical_review_required": True,
        "diagnostic_claim_scope": "clinical_decision_support",
    }


def _review_supports_selection(
    review_results: list[dict[str, Any]],
    selected_pair_ref: str,
    competing_candidate_refs: list[str],
) -> bool:
    for result in review_results:
        if not isinstance(result, dict):
            continue
        if result.get("mode") != "diagnostic_review":
            continue
        if result.get("state_delta") != {} or result.get("next_question") is not None:
            continue
        supported = set(result.get("supported_candidate_refs") or [])
        weakened = set(result.get("weakened_candidate_refs") or [])
        if selected_pair_ref not in supported:
            continue
        if not result.get("evidence"):
            continue
        if result.get("conflicts"):
            continue
        if not set(competing_candidate_refs).issubset(weakened):
            continue
        return True
    return False


def _snapshot_digest(case_state: dict[str, Any]) -> str:
    canonical = json.dumps(
        case_state,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
