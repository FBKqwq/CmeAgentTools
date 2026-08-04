from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any, Iterable

import httpx

from app.config import get_settings
from app.services import prescription_graph

MAX_SYNDROME_CANDIDATES = 10
MAX_FORMULA_CANDIDATES = 20
MAX_PATIENT_TERMS = 50
SYNDROME_SCORE_THRESHOLD = 0.70
SYNDROME_MARGIN_THRESHOLD = 0.15
FORMULA_SCORE_THRESHOLD = 0.65
FORMULA_MARGIN_THRESHOLD = 0.10

_SPLIT_RE = re.compile(r"[、,，;；/|\n\r]+")
_NORMALIZE_RE = re.compile(r"[\s，。；;、,:：/|（）()\[\]【】《》<>_-]+")
_POSITIVE_OUTCOME_RE = re.compile(r"好转|减轻|改善|痊愈|显效|有效|稳定|正常上班")
_BLOCKING_LEVELS = {"high", "critical", "urgent", "高", "严重", "紧急", "危重"}


class PrescriptionDependencyError(RuntimeError):
    pass


def _normalize(value: Any) -> str:
    return _NORMALIZE_RE.sub("", str(value or "")).lower()


def _unique_strings(values: Iterable[Any], limit: int | None = None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            candidates = _SPLIT_RE.split(value)
        elif isinstance(value, (int, float)):
            candidates = [str(value)]
        else:
            continue
        for candidate in candidates:
            item = candidate.strip()
            key = _normalize(item)
            if not key or key in seen:
                continue
            result.append(item)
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


def extract_patient_terms(case_state: dict[str, Any]) -> list[str]:
    accepted = {
        "standardizedsymptoms",
        "symptomlist",
        "symptoms",
        "症状",
        "标准症状",
        "tongue",
        "tonguesigns",
        "舌象",
        "舌",
        "pulse",
        "pulsesigns",
        "脉象",
        "脉",
    }
    strings: list[str] = []
    for value in _values_for_keys(case_state, accepted):
        strings.extend(_walk_strings(value))
    return _unique_strings(strings, MAX_PATIENT_TERMS)


def _extract_expert_terms(case_state: dict[str, Any], diagnosis: dict[str, Any]) -> list[str]:
    accepted = {
        "conclusion",
        "finalassessment",
        "syndromecandidates",
        "primarysyndrome",
        "syndrome",
        "证候",
        "mechanism",
        "pathogenesis",
        "病机",
        "treatment",
        "treatmentprinciple",
        "治法",
        "治则",
        "bagang",
        "八纲",
    }
    strings: list[str] = []
    for root in (case_state, diagnosis):
        for value in _values_for_keys(root, accepted):
            strings.extend(_walk_strings(value))
    return _unique_strings(strings, 100)


def _extract_named_candidates(value: Any) -> list[str]:
    names: list[str] = []
    if isinstance(value, str):
        names.append(value)
    elif isinstance(value, list):
        for item in value:
            names.extend(_extract_named_candidates(item))
    elif isinstance(value, dict):
        for key in ("name", "syndrome", "syndrome_name", "证候", "证候名称"):
            if key in value:
                names.extend(_extract_named_candidates(value[key]))
                break
    return _unique_strings(names)


def extract_diagnosis_syndromes(diagnosis: dict[str, Any]) -> tuple[bool, list[str]]:
    assessment = diagnosis.get("final_assessment")
    if not isinstance(assessment, dict):
        assessment = diagnosis
    status = _normalize(
        assessment.get("conclusion_status")
        or assessment.get("status")
        or diagnosis.get("conclusion_status")
    )
    complete = status in {"complete", "completed", "完成", "已完成"}
    names: list[str] = []
    for key in (
        "primary_syndrome",
        "preferred_syndrome",
        "syndrome_candidates",
        "syndromes",
        "syndrome",
        "证候",
    ):
        if key in assessment:
            names.extend(_extract_named_candidates(assessment[key]))
    return complete, _unique_strings(names)


def _has_content(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return bool(value.strip()) and _normalize(value) not in {
            "none",
            "无",
            "否",
            "false",
            "无冲突",
            "无高风险",
            "未发现高风险",
            "已解决",
            "resolved",
        }
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return bool(value)


def _find_key_values(value: Any, key_fragments: tuple[str, ...]) -> list[Any]:
    result: list[Any] = []
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = _normalize(key)
            if any(fragment in normalized_key for fragment in key_fragments):
                result.append(item)
            # 历史审计里可能保留已经解决的冲突/风险，不能把它误判为当前阻断条件。
            if not normalized_key.endswith("history") and not normalized_key.endswith("历史"):
                result.extend(_find_key_values(item, key_fragments))
    elif isinstance(value, list):
        for item in value:
            result.extend(_find_key_values(item, key_fragments))
    return result


def has_blocking_risk_or_conflict(case_state: dict[str, Any]) -> bool:
    status_values = _find_key_values(case_state, ("sessionstatus", "conclusionstatus"))
    if any(
        _normalize(item)
        in {"safetystopped", "安全终止", "conflict", "conflicted", "诊断冲突", "冲突"}
        for item in status_values
    ):
        return True

    for value in _find_key_values(case_state, ("conflict", "冲突")):
        if _has_content(value):
            return True

    for value in _find_key_values(case_state, ("safetyflag", "riskflag", "风险标记")):
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, dict):
                if item.get("resolved") is True or item.get("active") is False:
                    continue
                level = _normalize(item.get("severity") or item.get("level") or item.get("risk_level"))
                if level in {_normalize(level_name) for level_name in _BLOCKING_LEVELS}:
                    return True
                if item.get("high_risk") is True:
                    return True
            elif _has_content(item):
                return True
    return False


def _bagang_is_complete(case_state: dict[str, Any]) -> bool:
    required = {"surfaceinterior", "coldheat", "deficiencyexcess", "yinyang"}
    candidates = _values_for_keys(case_state, {"bagang", "八纲"})
    stages = case_state.get("stages")
    if isinstance(stages, dict) and "bagang" in stages:
        candidates.append(stages["bagang"])
    elif isinstance(stages, list):
        candidates.extend(
            item
            for item in stages
            if isinstance(item, dict) and _normalize(item.get("stage_key")) == "bagang"
        )
    for item in candidates:
        if not isinstance(item, dict):
            continue
        status_complete = _normalize(item.get("status")) in {
            "complete",
            "completed",
            "完成",
            "已完成",
        }
        if not status_complete or item.get("is_clear") is not True:
            continue
        conclusion = item.get("conclusion") if isinstance(item.get("conclusion"), dict) else item
        present = {_normalize(key) for key, value in conclusion.items() if _has_content(value)}
        if required.issubset(present):
            return True
    return False


def _aliases(value: Any) -> list[str]:
    if isinstance(value, list):
        return _unique_strings(value)
    if isinstance(value, str):
        return _unique_strings([value])
    return []


def _normalize_catalog(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        catalog.append(
            {
                "name": name,
                "aliases": _aliases(row.get("aliases")),
                "symptoms": _unique_strings(row.get("symptoms") or []),
                "locations": _unique_strings(row.get("locations") or []),
                "natures": _unique_strings(row.get("natures") or []),
                "trends": _unique_strings(row.get("trends") or []),
            }
        )
    return catalog


def _char_ngrams(text: str, min_n: int = 1, max_n: int = 3) -> list[str]:
    normalized = _normalize(text)
    grams: list[str] = []
    for size in range(min_n, max_n + 1):
        grams.extend(normalized[index : index + size] for index in range(len(normalized) - size + 1))
    return grams


def _tfidf_cosines(query: str, documents: list[str]) -> list[float]:
    tokenized = [_char_ngrams(document) for document in [query, *documents]]
    if not tokenized or not tokenized[0]:
        return [0.0] * len(documents)
    doc_freq: Counter[str] = Counter()
    for tokens in tokenized:
        doc_freq.update(set(tokens))
    total_docs = len(tokenized)
    idf = {token: math.log((1 + total_docs) / (1 + freq)) + 1 for token, freq in doc_freq.items()}

    def vector(tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        total = max(sum(counts.values()), 1)
        return {token: (count / total) * idf[token] for token, count in counts.items()}

    query_vector = vector(tokenized[0])
    query_norm = math.sqrt(sum(value * value for value in query_vector.values()))
    scores: list[float] = []
    for tokens in tokenized[1:]:
        candidate_vector = vector(tokens)
        candidate_norm = math.sqrt(sum(value * value for value in candidate_vector.values()))
        if query_norm == 0 or candidate_norm == 0:
            scores.append(0.0)
            continue
        dot = sum(value * candidate_vector.get(token, 0.0) for token, value in query_vector.items())
        scores.append(dot / (query_norm * candidate_norm))
    return scores


def _term_matches(term: str, evidence: str) -> bool:
    left = _normalize(term)
    right = _normalize(evidence)
    return bool(left and right and (left == right or left in right or right in left))


def _matched_patient_terms(patient_terms: list[str], syndrome_symptoms: list[str]) -> list[str]:
    return [
        patient_term
        for patient_term in patient_terms
        if any(_term_matches(patient_term, symptom) for symptom in syndrome_symptoms)
    ]


def rank_syndrome_candidates(
    catalog: list[dict[str, Any]],
    diagnosis_names: list[str],
    patient_terms: list[str],
    expert_terms: list[str],
) -> list[dict[str, Any]]:
    direct: list[dict[str, Any]] = []
    normalized_diagnoses = [
        _normalize(name) for name in diagnosis_names if _normalize(name)
    ]
    for syndrome in catalog:
        name_key = _normalize(syndrome["name"])
        alias_keys = {_normalize(alias) for alias in syndrome["aliases"]}
        mode = None
        score = 0.0
        if name_key in normalized_diagnoses:
            index = normalized_diagnoses.index(name_key)
            mode, score = "exact_name", max(1.0 - 0.05 * index, 0.70)
        else:
            alias_indexes = [
                index
                for index, diagnosis_name in enumerate(normalized_diagnoses)
                if diagnosis_name in alias_keys
            ]
            if alias_indexes:
                mode, score = "alias", max(0.95 - 0.05 * min(alias_indexes), 0.70)
        if mode:
            direct.append(_syndrome_result(syndrome, patient_terms, mode, score))
    if direct:
        return sorted(direct, key=lambda item: (-item["resolution_score"], item["name"]))[:MAX_SYNDROME_CANDIDATES]

    query_terms = diagnosis_names or expert_terms or patient_terms
    documents = [
        " ".join(
            [
                syndrome["name"],
                *syndrome["aliases"],
                *syndrome["locations"],
                *syndrome["natures"],
            ]
        )
        for syndrome in catalog
    ]
    per_query_scores = [_tfidf_cosines(query_term, documents) for query_term in query_terms]
    lexical_scores = [
        max((scores[index] for scores in per_query_scores), default=0.0)
        for index in range(len(documents))
    ]
    candidates: list[dict[str, Any]] = []
    for syndrome, lexical_score in zip(catalog, lexical_scores):
        matched = _matched_patient_terms(patient_terms, syndrome["symptoms"])
        symptom_score = len(matched) / max(len(patient_terms), 1)
        facets = [*syndrome["locations"], *syndrome["natures"], *syndrome["trends"]]
        matched_facets = [
            facet
            for facet in facets
            if any(_term_matches(facet, expert_term) for expert_term in expert_terms)
        ]
        facet_score = len(matched_facets) / max(len(facets), 1)
        score = 0.55 * lexical_score + 0.30 * symptom_score + 0.15 * facet_score
        result = _syndrome_result(syndrome, patient_terms, "semantic_neighbor", score)
        result["score_components"] = {
            "lexical": round(lexical_score, 4),
            "symptom_support": round(symptom_score, 4),
            "facet_alignment": round(facet_score, 4),
        }
        candidates.append(result)
    return sorted(candidates, key=lambda item: (-item["resolution_score"], item["name"]))[:MAX_SYNDROME_CANDIDATES]


def _syndrome_result(
    syndrome: dict[str, Any],
    patient_terms: list[str],
    mode: str,
    score: float,
) -> dict[str, Any]:
    return {
        "name": syndrome["name"],
        "aliases": syndrome["aliases"],
        "match_mode": mode,
        "resolution_score": round(float(score), 4),
        "matched_symptoms": _matched_patient_terms(patient_terms, syndrome["symptoms"]),
        "graph_symptoms": syndrome["symptoms"],
        "locations": syndrome["locations"],
        "natures": syndrome["natures"],
        "trends": syndrome["trends"],
    }


def _resolution_is_eligible(candidates: list[dict[str, Any]], _complete_diagnosis: bool) -> bool:
    if not candidates:
        return False
    first = candidates[0]
    if first["match_mode"] in {"exact_name", "alias"}:
        return True
    if first["resolution_score"] < SYNDROME_SCORE_THRESHOLD:
        return False
    if len(candidates) > 1 and first["resolution_score"] - candidates[1]["resolution_score"] < SYNDROME_MARGIN_THRESHOLD:
        return False
    return True


def _case_rate(value: Any) -> float:
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            try:
                return float(text[:-1]) / 100
            except ValueError:
                return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number / 100 if number > 1 else number


def _extract_section(content: str, headers: str, stop_headers: str) -> str | None:
    pattern = re.compile(
        rf"(?:{headers})[：:]?\s*(.+?)(?=(?:{stop_headers})[：:]?|$)",
        re.S,
    )
    match = pattern.search(content)
    if not match:
        return None
    section = re.sub(r"\s+", " ", match.group(1)).strip()
    return section[:1000] or None


def parse_similar_case_response(body: Any) -> dict[str, Any] | None:
    if not isinstance(body, dict) or body.get("success") is False:
        return None
    best = body.get("最佳医案")
    if not isinstance(best, dict):
        return None
    matched_symptoms = _unique_strings(best.get("matched_symptoms") or [])
    rate = _case_rate(best.get("匹配率", body.get("匹配率")))
    content = str(best.get("医案内容") or "")
    if not content.strip():
        return None
    diagnosis = _extract_section(content, "诊断", "辨证|立法|治法|方药|处方|初诊|二诊|复诊|随诊|按语")
    syndrome = _extract_section(content, "辨证|证候", "立法|治法|方药|处方|初诊|二诊|复诊|随诊|按语")
    treatment = _extract_section(content, "立法|治法", "方药|处方|初诊|二诊|复诊|随诊|按语")
    initial_formula = _extract_section(content, "方药|初诊方|处方", "二诊|三诊|四诊|复诊|随诊|按语")
    follow_up = _extract_section(content, "二诊|复诊", "随诊|按语")
    outcome = _extract_section(content, "随诊|疗效|症状变化", "按语|重要提示")
    return {
        "case_name": str(best.get("医案名") or "").strip() or None,
        "match_rate": round(rate, 4),
        "matched_count": len(matched_symptoms),
        "matched_symptoms": matched_symptoms,
        "diagnosis": diagnosis,
        "syndrome": syndrome,
        "treatment": treatment,
        "initial_formula": initial_formula,
        "follow_up_modifications": follow_up,
        "outcome": outcome,
        "source": str(best.get("来源") or "").strip() or None,
        "positive_outcome": bool(_POSITIVE_OUTCOME_RE.search(outcome or content)),
        "semantic_mapping": body.get("语义匹配结果") if isinstance(body.get("语义匹配结果"), dict) else None,
        "_content": content,
    }


def fetch_similar_case(patient_terms: list[str]) -> tuple[dict[str, Any] | None, bool]:
    parsed, status = fetch_similar_case_with_status(patient_terms)
    return parsed, status != "matched"


def fetch_similar_case_with_status(
    patient_terms: list[str],
) -> tuple[dict[str, Any] | None, str]:
    """返回脱敏解析结果及 matched/no_match/invalid_response/dependency_unavailable。"""
    settings = get_settings()
    try:
        with httpx.Client(timeout=settings.similar_case_timeout) as client:
            response = client.post(
                settings.similar_case_url,
                json={"symptoms": patient_terms[:MAX_PATIENT_TERMS], "limit": 3},
            )
            response.raise_for_status()
            body = response.json()
            parsed = parse_similar_case_response(body)
        if parsed:
            return parsed, "matched"
        if isinstance(body, dict) and (
            body.get("success") is False or not body.get("最佳医案")
        ):
            return None, "no_match"
        return None, "invalid_response"
    except httpx.HTTPError:
        return None, "dependency_unavailable"
    except (ValueError, TypeError):
        return None, "invalid_response"


def _path_id(syndrome: str, mechanism: str, treatment: str, formula_code: str) -> str:
    raw = "|".join([syndrome, mechanism, treatment, formula_code])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _text_similarity(left_terms: list[str], right_terms: list[str]) -> float:
    if not left_terms or not right_terms:
        return 0.0
    for left in left_terms:
        for right in right_terms:
            normalized_left = _normalize(left)
            normalized_right = _normalize(right)
            if normalized_left == normalized_right or (
                min(len(normalized_left), len(normalized_right)) >= 2
                and (normalized_left in normalized_right or normalized_right in normalized_left)
            ):
                return 1.0
    return max(_tfidf_cosines(" ".join(left_terms), [" ".join(right_terms)]) or [0.0])


def _clean_medicines(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        dosage = str(item.get("dosage_grams") or "").strip()
        role = str(item.get("role") or "").strip()
        if not name:
            continue
        key = (name, dosage, role)
        if key not in seen:
            result.append({"name": name, "dosage_grams": dosage, "role": role})
            seen.add(key)
    role_order = {"君": 0, "臣": 1, "佐": 2, "使": 3}
    return sorted(result, key=lambda item: (role_order.get(item["role"], 9), item["name"]))


def _aggregate_formula_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formulas: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = str(row.get("formula_code") or "").strip()
        name = str(row.get("formula_name") or "").strip()
        syndrome = str(row.get("syndrome_name") or "").strip()
        mechanism = str(row.get("mechanism_name") or "").strip()
        treatment = str(row.get("treatment_name") or "").strip()
        if not all((code, name, syndrome, mechanism, treatment)):
            continue
        formula = formulas.setdefault(
            code,
            {
                "formula_code": code,
                "formula_name": name,
                "formula_aliases": _aliases(row.get("formula_aliases")),
                "paths": [],
                "medicines": _clean_medicines(row.get("medicines")),
                "sources": _unique_strings(row.get("sources") or []),
            },
        )
        path = {
            "path_id": _path_id(syndrome, mechanism, treatment, code),
            "syndrome": syndrome,
            "mechanism": mechanism,
            "treatment": treatment,
        }
        if path not in formula["paths"]:
            formula["paths"].append(path)
        formula["sources"] = _unique_strings([*formula["sources"], *(row.get("sources") or [])])
        if not formula["medicines"]:
            formula["medicines"] = _clean_medicines(row.get("medicines"))
    return list(formulas.values())


def _case_support(
    formula: dict[str, Any],
    similar_case: dict[str, Any] | None,
) -> tuple[float, list[str]]:
    if not similar_case or similar_case["match_rate"] < 0.50 or similar_case["matched_count"] < 2:
        return 0.0, []
    initial_formula = similar_case.get("initial_formula") or ""
    formula_names = [formula["formula_name"], *formula.get("formula_aliases", [])]
    mapped = any(_normalize(name) in _normalize(initial_formula) for name in formula_names if _normalize(name))
    if not mapped:
        return 0.0, []
    score = 1.0 if similar_case.get("positive_outcome") else 0.7
    case_name = similar_case.get("case_name") or "matched_case"
    return score, [f"similar_case:{case_name}"]


def _score_formulas(
    formulas: list[dict[str, Any]],
    syndrome_candidates: list[dict[str, Any]],
    patient_terms: list[str],
    expert_terms: list[str],
    similar_case: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    syndrome_map = {item["name"]: item for item in syndrome_candidates}
    scored: list[dict[str, Any]] = []
    for formula in formulas:
        valid_paths = [path for path in formula["paths"] if path["syndrome"] in syndrome_map]
        if not valid_paths:
            continue
        path_scores = [
            _text_similarity(expert_terms, [path["mechanism"], path["treatment"]])
            for path in valid_paths
        ]
        path_alignment = max(path_scores or [0.0])
        matching_path_indexes = [index for index, score in enumerate(path_scores) if score == path_alignment]
        best_paths = [valid_paths[index] for index in matching_path_indexes] or valid_paths[:1]
        symptom_support = max(
            len(syndrome_map[path["syndrome"]]["matched_symptoms"]) / max(len(patient_terms), 1)
            for path in valid_paths
        )
        case_support, case_refs = _case_support(formula, similar_case)
        path_complete = 1.0 if all(path.values() for path in valid_paths) else 0.0
        medicine_complete = 1.0 if formula["medicines"] and all(
            medicine["name"] and medicine["dosage_grams"] and medicine["role"]
            for medicine in formula["medicines"]
        ) else 0.0
        source_complete = 1.0 if formula["sources"] else 0.0
        provenance = 0.4 * path_complete + 0.3 * medicine_complete + 0.3 * source_complete
        score = 0.45 * path_alignment + 0.25 * symptom_support + 0.20 * case_support + 0.10 * provenance

        symptom_refs: list[str] = []
        for path in valid_paths:
            symptom_refs.extend(
                f"patient:symptom:{symptom}"
                for symptom in syndrome_map[path["syndrome"]]["matched_symptoms"]
            )
        evidence_refs = _unique_strings(
            [*(f"graph:path:{path['path_id']}" for path in best_paths), *symptom_refs, *case_refs],
            20,
        )
        scored.append(
            {
                "formula_code": formula["formula_code"],
                "formula_name": formula["formula_name"],
                "score": round(score, 4),
                "score_components": {
                    "path_alignment": round(path_alignment, 4),
                    "symptom_support": round(symptom_support, 4),
                    "similar_case_support": round(case_support, 4),
                    "provenance_completeness": round(provenance, 4),
                },
                "paths": valid_paths,
                "sources": formula["sources"],
                "evidence_refs": evidence_refs,
                "_medicines": formula["medicines"],
            }
        )
    return sorted(scored, key=lambda item: (-item["score"], item["formula_code"]))[:MAX_FORMULA_CANDIDATES]


def _has_exclusive_evidence(first: dict[str, Any], second: dict[str, Any]) -> bool:
    first_parts = first["score_components"]
    second_parts = second["score_components"]
    return (
        first_parts["similar_case_support"] > second_parts["similar_case_support"]
        or first_parts["path_alignment"] - second_parts["path_alignment"] >= 0.15
    )


def _base_meta(diagnosis_source: str) -> dict[str, Any]:
    return {
        "usage_scope": "internal_test_only",
        "clinical_safety_evaluated": False,
        "diagnosis_source": diagnosis_source,
        "graph_snapshot": "neo4j",
    }


def _public_syndromes(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            key: value
            for key, value in candidate.items()
            if key != "graph_symptoms"
        }
        | {"graph_symptom_count": len(candidate.get("graph_symptoms") or [])}
        for candidate in candidates
    ]


def _abstain(reasons: list[str], diagnosis_source: str = "snapshot_fallback") -> dict[str, Any]:
    return {
        "status": "no_prescription",
        "prescription": None,
        "meta": {
            **_base_meta(diagnosis_source),
            "abstention_reasons": _unique_strings(reasons),
        },
    }


def search_candidates(
    case_state: dict[str, Any],
    diagnosis: dict[str, Any],
) -> dict[str, Any]:
    complete_diagnosis, diagnosis_names = extract_diagnosis_syndromes(diagnosis)
    diagnosis_source = "final_assessment" if complete_diagnosis and diagnosis_names else "snapshot_fallback"
    if has_blocking_risk_or_conflict(case_state) or has_blocking_risk_or_conflict(diagnosis):
        return _abstain(["unresolved_risk_or_expert_conflict"], diagnosis_source)
    if diagnosis_source == "snapshot_fallback":
        if not _bagang_is_complete(case_state):
            return _abstain(["bagang_incomplete_for_snapshot_fallback"], diagnosis_source)

    patient_terms = extract_patient_terms(case_state)
    if not patient_terms:
        return _abstain(["patient_symptoms_missing"], diagnosis_source)
    expert_terms = _extract_expert_terms(case_state, diagnosis)

    try:
        catalog = _normalize_catalog(prescription_graph.load_syndrome_catalog())
    except Exception as exc:  # noqa: BLE001
        raise PrescriptionDependencyError("neo4j_catalog_unavailable") from exc
    if not catalog:
        return _abstain(["graph_syndrome_catalog_empty"], diagnosis_source)

    syndrome_candidates = rank_syndrome_candidates(
        catalog,
        diagnosis_names,
        patient_terms,
        expert_terms,
    )
    if not _resolution_is_eligible(syndrome_candidates, complete_diagnosis):
        reasons = ["syndrome_resolution_below_threshold"]
        if len(syndrome_candidates) > 1:
            margin = syndrome_candidates[0]["resolution_score"] - syndrome_candidates[1]["resolution_score"]
            if margin < SYNDROME_MARGIN_THRESHOLD:
                reasons.append("syndrome_candidates_not_separable")
        result = _abstain(reasons, diagnosis_source)
        result["meta"]["syndrome_candidates"] = _public_syndromes(syndrome_candidates)
        return result

    selected_syndromes = [item["name"] for item in syndrome_candidates]
    try:
        path_rows = prescription_graph.load_formula_paths(selected_syndromes)
    except Exception as exc:  # noqa: BLE001
        raise PrescriptionDependencyError("neo4j_formula_paths_unavailable") from exc
    formulas = _aggregate_formula_rows(path_rows)
    if not formulas:
        result = _abstain(["no_formula_path_for_resolved_syndrome"], diagnosis_source)
        result["meta"]["syndrome_candidates"] = _public_syndromes(syndrome_candidates)
        return result

    similar_case, similar_case_unavailable = fetch_similar_case(patient_terms)
    candidates = _score_formulas(
        formulas,
        syndrome_candidates,
        patient_terms,
        expert_terms,
        similar_case,
    )
    if not candidates or candidates[0]["score"] < FORMULA_SCORE_THRESHOLD:
        result = _abstain(["formula_score_below_threshold"], diagnosis_source)
        result["meta"].update(
            {
                "syndrome_candidates": _public_syndromes(syndrome_candidates),
                "candidate_count": len(candidates),
                "similar_case_unavailable": similar_case_unavailable,
            }
        )
        return result

    if len(candidates) > 1 and candidates[0]["score"] - candidates[1]["score"] < FORMULA_MARGIN_THRESHOLD:
        if not _has_exclusive_evidence(candidates[0], candidates[1]):
            result = _abstain(["formula_candidates_not_separable"], diagnosis_source)
            result["meta"].update(
                {
                    "syndrome_candidates": _public_syndromes(syndrome_candidates),
                    "candidate_count": len(candidates),
                    "similar_case_unavailable": similar_case_unavailable,
                }
            )
            return result

    public_candidates: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        public_candidate = {
            key: value
            for key, value in candidate.items()
            if key not in {"_medicines", "paths"}
        }
        public_candidate["paths"] = [
            path
            | {
                "selection_allowed": (
                    f"graph:path:{path['path_id']}" in candidate["evidence_refs"]
                )
            }
            for path in candidate["paths"]
        ]
        public_candidate["selection_allowed"] = index == 0
        public_candidates.append(public_candidate)
    case_reference = None
    if similar_case and similar_case["match_rate"] >= 0.50 and similar_case["matched_count"] >= 2:
        case_reference = {key: value for key, value in similar_case.items() if not key.startswith("_")}
    return {
        "status": "candidates",
        "syndrome_candidates": _public_syndromes(syndrome_candidates),
        "candidates": public_candidates,
        "meta": {
            **_base_meta(diagnosis_source),
            "candidate_count": len(public_candidates),
            "similar_case_reference": case_reference,
            "similar_case_unavailable": similar_case_unavailable,
            "selection_rule": "select_only_selection_allowed_candidate",
        },
    }


def _format_dosage(value: Any) -> str:
    text = str(value or "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def finalize_prescription(
    case_state: dict[str, Any],
    diagnosis: dict[str, Any],
    selection: dict[str, Any],
) -> dict[str, Any]:
    result = search_candidates(case_state, diagnosis)
    if result.get("status") != "candidates":
        return result
    diagnosis_source = result["meta"]["diagnosis_source"]
    selected_code = str(selection.get("formula_code") or "").strip()
    selected_syndrome = str(selection.get("graph_syndrome") or "").strip()
    selected_path = str(selection.get("path_id") or "").strip()
    evidence_refs = selection.get("evidence_refs") or []

    candidate = next(
        (
            item
            for item in result["candidates"]
            if item["formula_code"] == selected_code and item.get("selection_allowed") is True
        ),
        None,
    )
    if candidate is None:
        return _abstain(["selected_formula_not_allowed"], diagnosis_source)
    path = next(
        (
            item
            for item in candidate["paths"]
            if item["path_id"] == selected_path and item["syndrome"] == selected_syndrome
        ),
        None,
    )
    if path is None:
        return _abstain(["selected_syndrome_or_path_not_in_candidate"], diagnosis_source)
    if candidate["score"] < FORMULA_SCORE_THRESHOLD:
        return _abstain(["selected_formula_score_below_threshold"], diagnosis_source)
    required_path_ref = f"graph:path:{selected_path}"
    if (
        not evidence_refs
        or required_path_ref not in evidence_refs
        or not set(evidence_refs).issubset(set(candidate["evidence_refs"]))
    ):
        return _abstain(["invalid_or_missing_evidence_reference"], diagnosis_source)

    try:
        detail = prescription_graph.load_formula_detail(selected_code)
    except Exception as exc:  # noqa: BLE001
        raise PrescriptionDependencyError("neo4j_formula_detail_unavailable") from exc
    if not detail or str(detail.get("formula_code") or "").strip() != selected_code:
        return _abstain(["selected_formula_missing_during_finalization"], diagnosis_source)
    medicines = _clean_medicines(detail.get("medicines"))
    if not medicines or any(
        not item["name"] or not item["dosage_grams"] or not item["role"] for item in medicines
    ):
        return _abstain(["graph_prescription_incomplete"], diagnosis_source)
    if len({item["name"] for item in medicines}) != len(medicines):
        return _abstain(["graph_prescription_conflicting_medicine_records"], diagnosis_source)
    sources = _unique_strings(detail.get("sources") or [])
    if not sources:
        return _abstain(["graph_prescription_source_missing"], diagnosis_source)
    medicines = [
        {
            "name": item["name"],
            "dosage_grams": _format_dosage(item["dosage_grams"]),
            "role": item["role"],
        }
        for item in medicines
    ]
    matched_syndrome = next(
        item for item in result["syndrome_candidates"] if item["name"] == selected_syndrome
    )
    return {
        "status": "prescribed_for_test",
        "prescription": {
            "formula_code": selected_code,
            "formula_name": str(detail.get("formula_name") or candidate["formula_name"]),
            "medicines": medicines,
            "sources": sources,
        },
        "meta": {
            **_base_meta(diagnosis_source),
            "matched_syndrome": matched_syndrome,
            "evidence_paths": [path],
            "similar_case_reference": result["meta"].get("similar_case_reference"),
            "candidate_count": result["meta"]["candidate_count"],
        },
    }
