"""会诊相关：对齐 Java Consultation* / DiagnosisUpdate / CompareDiagnosis / RecordSelect。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app import db
from app.config import get_settings

SUPPORTED_PARTS = ["胆", "肝", "肺", "大肠", "胃", "脾", "心脏", "小肠", "膀胱", "肾"]

DISEASE_CODE_MAP = {
    "1": "cardiovascular",
    "2": "metabolic",
    "3": "general",
}

ORGAN_KEYWORDS = {
    "脾": ["腹胀", "便溏", "食欲不振", "乏力", "肥胖", "水肿", "舌胖大"],
    "胃": ["胃痛", "胃胀", "恶心", "呕吐", "反酸", "消谷善饥"],
    "肝": ["头晕", "目眩", "烦躁", "易怒", "胁痛", "口苦", "胸闷"],
    "肾": ["腰酸", "夜尿增多", "耳鸣", "脱发", "水肿", "膏淋"],
    "肺": ["咳嗽", "气喘", "胸闷", "痰多"],
    "心脏": ["心悸", "胸闷", "气短", "失眠"],
    "胆": ["口苦", "胁痛", "黄疸"],
    "大肠": ["便秘", "腹泻", "腹痛", "大便黏滞"],
    "小肠": ["腹痛", "腹泻"],
    "膀胱": ["尿频", "尿急", "尿痛", "膏淋"],
}

COMPARISON_PROMPT_TEMPLATE = (
    "你是一位资深中医专家，请对以下 {total_count} 份中医诊断报告进行**整体对比分析**，"
    "提取每份报告在5个维度上的诊断内容。\n\n"
    "## 诊断报告列表\n"
    "{reports_text}\n\n"
    "## 对比维度\n"
    "1. 病名诊断\n"
    "2. 证型诊断（核心证型、兼证）\n"
    "3. 病机分析（病位、病性、核心病机）\n"
    "4. 治法策略（治则、标本比例）\n"
    "5. 处方用药（主方、核心药物）\n\n"
    "## 输出要求\n"
    "请严格按照以下 JSON 数组格式输出，**按报告顺序**，每个报告一个对象，不要添加任何额外文字：\n\n"
    "```json\n"
    "[\n"
    "  {{\n"
    '    "report_index": 1,\n'
    '    "diagnosis": {{\n'
    '      "病名诊断": "内容，若没有则填无",\n'
    '      "证型诊断": "内容，若没有则填无",\n'
    '      "病机分析": "内容，若没有则填无",\n'
    '      "治法策略": "内容，若没有则填无",\n'
    '      "处方用药": "内容，若没有则填无"\n'
    "    }}\n"
    "  }}\n"
    "]\n"
    "```\n"
    "请输出 JSON："
)


def _extract_symptoms_from_detail(detail: Any) -> list[str] | None:
    if detail is None:
        return None
    if isinstance(detail, dict):
        symptoms = detail.get("extracted_symptoms")
        return symptoms if isinstance(symptoms, list) else None
    if isinstance(detail, str) and detail.strip():
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, dict):
                symptoms = parsed.get("extracted_symptoms")
                return symptoms if isinstance(symptoms, list) else None
        except Exception:  # noqa: BLE001
            return None
    return None


def _extract_organs_from_symptoms(symptoms: list[str]) -> list[str]:
    text = " ".join(symptoms)
    found: list[str] = []
    for organ, keywords in ORGAN_KEYWORDS.items():
        if any(k in text for k in keywords):
            found.append(organ)
    return list(dict.fromkeys(found))


def _extract_organs_from_detail(detail: str) -> str:
    organs = [p for p in SUPPORTED_PARTS if p in detail]
    return "、".join(organs)


def _call_llm_organs(symptoms: list[str]) -> list[str]:
    settings = get_settings()
    if not settings.dashscope_api_key:
        return _extract_organs_from_symptoms(symptoms)

    prompt = (
        "任务：根据患者的症状列表，推断出可能发生病变的人体脏器。\n\n"
        "规则：\n"
        "1. 如果没有明显症状，返回空列表 []\n"
        "2. 根据中医理论，从症状推断对应的病变脏器\n"
        "3. 只返回 JSON 数组，不要其他文字和解释\n"
        "4. 只能使用给定的脏器列表中的名称\n\n"
        f"可选脏器列表：\n{SUPPORTED_PARTS}\n\n"
        f"患者症状列表：\n{symptoms}\n\n"
        "输出病变脏器列表："
    )
    payload = {
        "model": settings.dashscope_model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": "你是医学信息抽取系统。"},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.dashscope_api_key}",
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{settings.dashscope_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"].strip()
        content = content.replace("```json", "").replace("```", "").strip()
        start, end = content.find("["), content.rfind("]")
        if start >= 0 and end > start:
            return list(json.loads(content[start : end + 1]))
    except Exception:  # noqa: BLE001
        return _extract_organs_from_symptoms(symptoms)
    return []


def update_consultation(params: dict[str, Any]) -> dict[str, Any]:
    patient_id = str(params["patient_id"])
    disease_id = str(params["disease_id"])
    doctor_id = str(params["doctor_id"])

    detail_obj = params.get("consultation_detail")
    extracted = params.get("extracted_symptoms")
    consultation_detail = ""

    if isinstance(detail_obj, dict):
        if isinstance(detail_obj.get("extracted_symptoms"), list) and not extracted:
            extracted = detail_obj["extracted_symptoms"]
        consultation_detail = json.dumps(detail_obj, ensure_ascii=False)
    elif isinstance(detail_obj, str):
        consultation_detail = detail_obj
        if not extracted:
            extracted = _extract_symptoms_from_detail(detail_obj)
    else:
        consultation_detail = "" if detail_obj is None else str(detail_obj)

    organs = ""
    if isinstance(extracted, list) and extracted:
        organs = "、".join(_call_llm_organs([str(x) for x in extracted]))
    else:
        organs = _extract_organs_from_detail(consultation_detail)

    existing = db.query_list(
        "SELECT records_id FROM consultation_records "
        "WHERE patient_id = %s AND disease_id = %s LIMIT 1",
        (patient_id, disease_id),
    )
    if not existing:
        db.execute(
            "INSERT INTO consultation_records "
            "(patient_id, disease_id, consultation_detail, organs) "
            "VALUES (%s, %s, %s, %s)",
            (patient_id, disease_id, consultation_detail, organs),
        )
    else:
        db.execute(
            "UPDATE consultation_records "
            "SET consultation_detail = %s, organs = %s "
            "WHERE patient_id = %s AND disease_id = %s",
            (consultation_detail, organs, patient_id, disease_id),
        )

    after = db.query_list(
        "SELECT records_id, organs FROM consultation_records "
        "WHERE patient_id = %s AND disease_id = %s LIMIT 1",
        (patient_id, disease_id),
    )
    records_id = after[0]["records_id"] if after else None
    if records_id is not None:
        expert = db.query_list(
            "SELECT * FROM expert_consultations "
            "WHERE records_id = %s AND doctor_id = %s LIMIT 1",
            (records_id, doctor_id),
        )
        if not expert:
            db.execute(
                "INSERT INTO expert_consultations "
                "(records_id, doctor_id, consultation_detail) VALUES (%s, %s, %s)",
                (records_id, doctor_id, consultation_detail),
            )
        else:
            db.execute(
                "UPDATE expert_consultations SET consultation_detail = %s "
                "WHERE records_id = %s AND doctor_id = %s",
                (consultation_detail, records_id, doctor_id),
            )

    return {
        "organs": organs,
        "extracted_symptoms": extracted,
        "records_id": records_id,
    }


def _call_syndrome_api(symptoms: list[str], disease_code: str | None) -> dict[str, Any] | None:
    settings = get_settings()
    payload = {"symptoms": symptoms, "limit": 8, "disease": disease_code}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(settings.syndrome_match_url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except Exception:  # noqa: BLE001
        return None


def select_consultation(patient_id: str, disease_id: str, doctor_id: str) -> list[dict[str, Any]]:
    _ = doctor_id
    rows = db.query_list(
        "SELECT ec.*, cr.organs "
        "FROM expert_consultations ec "
        "LEFT JOIN consultation_records cr ON ec.records_id = cr.records_id "
        "WHERE cr.patient_id = %s AND cr.disease_id = %s",
        (patient_id, disease_id),
    )
    disease_code = DISEASE_CODE_MAP.get(disease_id)
    for item in rows:
        symptoms = _extract_symptoms_from_detail(item.get("consultation_detail"))
        if symptoms:
            api_result = _call_syndrome_api(symptoms, disease_code)
            if api_result and isinstance(api_result.get("data"), dict):
                match_results = api_result["data"].get("匹配结果") or []
                if isinstance(match_results, list):
                    match_results = sorted(
                        match_results,
                        key=lambda x: float(x.get("综合评分") or 0),
                        reverse=True,
                    )
                    names, scores = [], []
                    for syndrome in match_results:
                        name = syndrome.get("证型实例")
                        score = syndrome.get("综合评分")
                        if name is not None and score is not None:
                            names.append(name)
                            scores.append(score)
                    item.pop("consultation_detail", None)
                    item["extracted_symptoms"] = symptoms
                    item["syndrome_matching"] = {"name": names, "score": scores}

        summary = item.get("summary")
        if isinstance(summary, str) and summary.strip():
            try:
                item["summary"] = json.loads(summary)
            except Exception:  # noqa: BLE001
                pass
    return rows


def select_expert(records_id: str, doctor_id: str) -> list[dict[str, Any]]:
    rows = db.query_list(
        "SELECT consultation_detail FROM expert_consultations "
        "WHERE records_id = %s AND doctor_id = %s",
        (records_id, doctor_id),
    )
    for item in rows:
        for key in ("consultation_detail", "summary"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                try:
                    item[key] = json.loads(val)
                except Exception:  # noqa: BLE001
                    pass
    return rows


def select_records(records_id: str) -> list[dict[str, Any]]:
    return db.query_list(
        "SELECT * FROM session WHERE records_id = %s ORDER BY session_id DESC",
        (records_id,),
    )


def delete_consultation(patient_id: str, disease_id: str) -> int:
    return db.execute(
        "DELETE FROM consultation_records WHERE patient_id = %s AND disease_id = %s",
        (patient_id, disease_id),
    )


def _extract_summary_from_report(report: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, pattern in (
        ("disease_name", r"病名[：:]\s*([^\n\r]+)"),
        ("syndrome_type", r"证型[：:]\s*([^\n\r]+)"),
        ("prescription", r"处方[：:]\s*([^\n\r]+)"),
    ):
        m = re.search(pattern, report)
        if m:
            result[key] = m.group(1).strip()
    return result


def update_diagnosis(params: dict[str, Any]) -> dict[str, Any]:
    patient_id = str(params["patient_id"])
    disease_id = str(params["disease_id"])
    doctor_id = str(params["doctor_id"])
    diagnosis_report = str(params["diagnosis_report"])
    extracted = _extract_summary_from_report(diagnosis_report)
    summary = {
        "disease_name": extracted.get("disease_name", ""),
        "syndrome_type": extracted.get("syndrome_type", ""),
        "prescription": extracted.get("prescription", ""),
    }
    summary_json = json.dumps(summary, ensure_ascii=False)
    db.execute(
        "UPDATE expert_consultations ec "
        "LEFT JOIN consultation_records cr ON ec.records_id = cr.records_id "
        "SET ec.diagnosis_report = %s, ec.summary = %s "
        "WHERE cr.patient_id = %s AND cr.disease_id = %s AND ec.doctor_id = %s",
        (diagnosis_report, summary_json, patient_id, disease_id, doctor_id),
    )
    return {"summary": summary}


def compare_diagnosis(records_id: str) -> dict[str, Any]:
    reports = db.query_list(
        "SELECT e.doctor_id, p.doctor_chinese, e.diagnosis_report, e.consultation_detail "
        "FROM expert_consultations e "
        "LEFT JOIN ("
        "  SELECT doctor_id, MAX(doctor_chinese) AS doctor_chinese "
        "  FROM disease_group GROUP BY doctor_id"
        ") p ON p.doctor_id = e.doctor_id "
        "WHERE e.records_id = %s "
        "ORDER BY e.doctor_id",
        (records_id,),
    )
    if len(reports) < 2:
        return {"ok": False, "msg": "至少需要2份诊断报告"}

    settings = get_settings()
    if not settings.deepseek_api_key:
        return {"ok": False, "msg": "未配置 DEEPSEEK_API_KEY，无法对比诊断"}

    doctor_names = [str(r.get("doctor_chinese") or "未知专家") for r in reports]
    reports_text_parts: list[str] = []
    for i, r in enumerate(reports):
        content = r.get("diagnosis_report") or r.get("consultation_detail") or "无内容"
        reports_text_parts.append(
            f"\n### 报告 {i + 1} (医生: {doctor_names[i]}) 的诊断报告\n{content}\n"
        )
    prompt = COMPARISON_PROMPT_TEMPLATE.format(
        total_count=len(reports),
        reports_text="".join(reports_text_parts),
    )
    payload = {
        "model": settings.deepseek_model,
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": "你是中医专家，严格按照JSON数组格式输出，按报告顺序输出，不要编造内容。",
            },
            {"role": "user", "content": prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"].strip()

    m = re.search(r"```json\s*([\s\S]*?)\s*```", content)
    if m:
        content = m.group(1)
    else:
        start, end = content.find("["), content.rfind("]")
        if start >= 0 and end > start:
            content = content[start : end + 1]

    parsed = json.loads(content)
    if isinstance(parsed, dict):
        parsed = [parsed]
    final = []
    for i, item in enumerate(parsed):
        if i >= len(doctor_names):
            break
        final.append(
            {
                "doctor_chinese": doctor_names[i],
                "diagnosis": item.get("diagnosis"),
            }
        )
    return {
        "ok": True,
        "comparison_results": final,
        "expert_count": len(reports),
    }
