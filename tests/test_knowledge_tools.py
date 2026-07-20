from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import (
    etiology,
    jingluo,
    liujing,
    qixue,
    sanjiao,
    weiqiyingxue,
    zangfu,
)
from app.services.knowledge_common import match_symptoms, parse_json_array


class KnowledgeCommonTests(unittest.TestCase):
    def test_parse_json_array(self):
        self.assertEqual(parse_json_array('["头痛", "无汗"]'), ["头痛", "无汗"])
        self.assertEqual(parse_json_array("not-json"), [])
        self.assertEqual(parse_json_array(None), [])

    def test_exact_and_contains_match_are_separate(self):
        matches = match_symptoms(["头痛", "咳嗽"], ["头痛", "咳嗽喘息"])
        self.assertEqual(matches[0]["match_type"], "exact")
        self.assertEqual(matches[0]["match_confidence"], 1.0)
        self.assertEqual(matches[1]["match_type"], "contains")
        self.assertEqual(matches[1]["match_confidence"], 0.7)


class ServiceTests(unittest.TestCase):
    @patch("app.services.etiology.db.query_list_readonly")
    def test_etiology_classification_sorts_by_matched_count(self, query):
        query.return_value = [
            {
                "id": 1,
                "etiology_name": "风邪",
                "etiology_category": "六淫",
                "typical_symptoms": '["头痛"]',
                "trigger_clues": "[]",
                "evidence_strength": 5,
            },
            {
                "id": 2,
                "etiology_name": "寒邪",
                "etiology_category": "六淫",
                "typical_symptoms": '["头痛", "无汗"]',
                "trigger_clues": '["受凉"]',
                "evidence_strength": 5,
            },
        ]
        data = etiology.query_classification(["头痛", "无汗"])
        self.assertEqual(data[0]["etiology_name"], "寒邪")
        self.assertEqual(data[0]["matched_count"], 2)
        self.assertEqual(data[0]["evidence_source"], "database")

    @patch("app.services.qixue.db.query_list_readonly")
    def test_missing_evidence_is_not_fabricated(self, query):
        query.return_value = [
            {
                "id": 1,
                "factor_name": "气虚",
                "category": "气病",
                "typical_symptoms": '["神疲乏力"]',
                "evidence_strength": None,
            }
        ]
        data = qixue.query_classification(["乏力"])
        self.assertIsNone(data[0]["evidence_strength"])
        self.assertEqual(data[0]["evidence_source"], "missing")
        self.assertEqual(data[0]["best_match_confidence"], 0.7)

    @patch("app.services.etiology.db.query_list_readonly")
    def test_reverse_differentiation_remaps_evidence(self, query):
        query.return_value = [
            {
                "id": 1,
                "etiology_a": "寒邪",
                "etiology_b": "风邪",
                "evidence_a": '["无汗"]',
                "evidence_b": '["汗出"]',
                "key_points": "鉴别点",
                "key_question": "关键追问",
            }
        ]
        data = etiology.query_differentiation("风邪", "寒邪")
        self.assertEqual(data[0]["etiology_a"], "风邪")
        self.assertEqual(data[0]["evidence_a"], ["汗出"])
        self.assertEqual(data[0]["evidence_b"], ["无汗"])

    @patch("app.services.zangfu.db.query_list_readonly")
    def test_zangfu_mapping_parses_json_and_sorts(self, query):
        query.return_value = [
            {
                "id": 1,
                "zangfu_name": "心气虚",
                "category": "心系证候",
                "typical_symptoms": '["心悸", "气短"]',
                "evidence_strength": 4,
            },
            {
                "id": 2,
                "zangfu_name": "心血虚",
                "category": "心系证候",
                "typical_symptoms": '["心悸"]',
                "evidence_strength": 5,
            },
        ]
        data = zangfu.query_symptom_mapping(["心悸", "气短"])
        self.assertEqual(data[0]["zangfu_name"], "心气虚")
        self.assertEqual(data[0]["typical_symptoms"], ["心悸", "气短"])
        self.assertEqual(data[0]["matched_count"], 2)

    @patch("app.services.liujing.db.query_list_readonly")
    def test_liujing_reverse_differentiation_remaps_evidence(self, query):
        query.return_value = [
            {
                "id": 1,
                "liujing_a": "少阴寒化",
                "liujing_b": "少阴热化",
                "evidence_a": '["畏寒"]',
                "evidence_b": '["心烦"]',
                "key_points": "寒热属性不同",
                "key_question": "畏寒还是心烦？",
            }
        ]
        data = liujing.query_differentiation("少阴热化", "少阴寒化")
        self.assertEqual(data[0]["liujing_a"], "少阴热化")
        self.assertEqual(data[0]["evidence_a"], ["心烦"])
        self.assertEqual(data[0]["evidence_b"], ["畏寒"])

    @patch("app.services.jingluo.db.query_list_readonly")
    def test_jingluo_mapping_groups_records_and_preserves_raw_evidence(self, query):
        query.return_value = [
            {
                "id": 1,
                "symptom": "腰骶脊背痛",
                "jingluo": "督脉",
                "subtype": None,
                "evidence_score": 5,
                "source_text": "督脉起于会阴，并于脊里",
            },
            {
                "id": 2,
                "symptom": "项背强直",
                "jingluo": "督脉",
                "subtype": None,
                "evidence_score": 4,
                "source_text": "督脉上项入脑",
            },
        ]
        data = jingluo.query_symptom_mapping(["腰骶脊背痛", "项背强直"])
        self.assertEqual(data[0]["jingluo_name"], "督脉")
        self.assertEqual(data[0]["evidence_strength"], 5)
        self.assertEqual(data[0]["record_ids"], [1, 2])
        self.assertEqual(data[0]["evidence_records"][1]["evidence_strength"], 4)
        self.assertEqual(data[0]["knowledge_mode"], "database")

    @patch("app.services.weiqiyingxue.db.query_list_readonly")
    def test_wqyx_mapping_groups_stage_and_preserves_raw_evidence(self, query):
        query.return_value = [
            {
                "id": 1,
                "symptom": "发热与恶寒并见",
                "stage": "卫分",
                "subtype": None,
                "evidence_score": 5,
                "source_text": "卫分证基本特征",
            },
            {
                "id": 2,
                "symptom": "咳嗽",
                "stage": "卫分",
                "subtype": None,
                "evidence_score": 4,
                "source_text": "风温伤肺",
            },
            {
                "id": 3,
                "symptom": "身热夜甚",
                "stage": "营分",
                "subtype": None,
                "evidence_score": 5,
                "source_text": "热入营分",
            },
        ]
        data = weiqiyingxue.query_symptom_mapping(["发热与恶寒并见", "咳嗽"])
        self.assertEqual(data[0]["stage"], "卫分")
        self.assertEqual(data[0]["matched_count"], 2)
        self.assertEqual(data[0]["evidence_strength"], 5)
        self.assertEqual(data[0]["record_ids"], [1, 2])
        self.assertEqual(
            data[0]["evidence_records"][1]["source_text"],
            "风温伤肺",
        )
        self.assertEqual(data[0]["source_table"], "weiqiyingxue_symptom_mapping")

    @patch("app.services.sanjiao.db.query_list_readonly")
    def test_sj_mapping_groups_jiao_and_subtype(self, query):
        query.return_value = [
            {
                "id": 1,
                "symptom": "微恶风寒",
                "jiao": "上焦",
                "subtype": "肺卫受邪",
                "evidence_score": 5,
                "source_text": "邪犯上焦",
            },
            {
                "id": 2,
                "symptom": "咳嗽",
                "jiao": "上焦",
                "subtype": "肺卫受邪",
                "evidence_score": 5,
                "source_text": "肺气不宣",
            },
            {
                "id": 3,
                "symptom": "神昏谵语",
                "jiao": "上焦",
                "subtype": "逆传心包",
                "evidence_score": 5,
                "source_text": "热迫心神",
            },
        ]
        data = sanjiao.query_symptom_mapping(["微恶风寒", "咳嗽", "神昏谵语"])
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["jiao"], "上焦")
        self.assertEqual(data[0]["subtype"], "肺卫受邪")
        self.assertEqual(data[0]["matched_count"], 2)
        self.assertEqual(data[1]["subtype"], "逆传心包")
        self.assertEqual(data[1]["record_ids"], [3])
        self.assertEqual(data[1]["source_table"], "sanjiao_symptom_mapping")

    @patch("app.services.jingluo.db.query_list_readonly")
    def test_jingluo_theory_supports_short_alias(self, query):
        query.return_value = [
            {
                "id": 5,
                "jingluo": "手少阴心经",
                "zangfu": "心",
                "route": "起于心中",
                "core_features": "心痛、心烦",
                "shi_dong_bing": "心痛、咽干",
                "suo_sheng_bing": "目黄、胁痛",
                "cardiovascular_association": "心经本经",
            }
        ]
        data = jingluo.query_theory("心经")
        self.assertEqual(data[0]["jingluo_name"], "手少阴心经")
        self.assertEqual(data[0]["queried_name"], "心经")
        self.assertEqual(data[0]["typical_symptoms"], ["心痛", "心烦"])
        self.assertEqual(query.call_args.args[1], ("手少阴心经",))

    @patch("app.services.jingluo.db.query_list_readonly")
    def test_jingluo_differentiation_uses_database_rule_and_reverse_pair(self, query):
        query.return_value = [
            {
                "id": 1,
                "differentiation_pair": "手少阴心经 vs 手厥阴心包经",
                "key_points": "心经与心包经鉴别",
                "key_questions": "疼痛是否放射？",
                "scenario": "心脑血管核心鉴别",
            }
        ]
        data = jingluo.query_differentiation("心包经", "心经")
        self.assertEqual(data[0]["rule_type"], "database_rule")
        self.assertEqual(data[0]["canonical_a"], "手厥阴心包经")
        self.assertEqual(data[0]["key_question"], "疼痛是否放射？")
        self.assertEqual(
            query.call_args.args[1],
            (
                "手厥阴心包经 vs 手少阴心经",
                "手少阴心经 vs 手厥阴心包经",
            ),
        )

    @patch("app.services.zangfu.db.query_list_readonly")
    def test_zangfu_theory_supports_organ_prefix(self, query):
        query.return_value = []
        zangfu.query_theory("心")
        self.assertIn("LIKE %s", query.call_args.args[0])
        self.assertEqual(query.call_args.args[1], ("心%",))

    @patch("app.services.liujing.db.query_list_readonly")
    def test_liujing_theory_supports_stage_name(self, query):
        query.return_value = []
        liujing.query_theory("太阳病")
        self.assertIn("LIKE %s", query.call_args.args[0])
        self.assertEqual(query.call_args.args[1], ("太阳%",))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_openapi_contains_all_eighteen_agent_tool_paths(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        expected = {
            "/agent/service/api/knowledge/etiology/classification",
            "/agent/service/api/knowledge/etiology/theory",
            "/agent/service/api/knowledge/etiology/differentiation",
            "/agent/service/api/knowledge/qixue/classification",
            "/agent/service/api/knowledge/qixue/theory",
            "/agent/service/api/knowledge/qixue/differentiation",
            "/agent/service/api/knowledge/zangfu/symptom-mapping",
            "/agent/service/api/knowledge/zangfu/theory",
            "/agent/service/api/knowledge/zangfu/differentiation",
            "/agent/service/api/knowledge/jingluo/symptom-mapping",
            "/agent/service/api/knowledge/jingluo/theory",
            "/agent/service/api/knowledge/jingluo/differentiation",
            "/agent/service/api/knowledge/liujing/symptom-mapping",
            "/agent/service/api/knowledge/liujing/theory",
            "/agent/service/api/knowledge/liujing/differentiation",
            "/agent/service/api/knowledge/weiqiyingxue/symptom-mapping",
            "/agent/service/api/knowledge/sanjiao/symptom-mapping",
            "/agent/service/api/session/state",
        }
        self.assertTrue(expected.issubset(paths))

    @patch("app.routers.knowledge.weiqiyingxue.query_symptom_mapping")
    def test_wqyx_api_exposes_database_provenance(self, query):
        query.return_value = [
            {
                "record_id": 1,
                "stage": "卫分",
                "knowledge_mode": "database",
            }
        ]
        response = self.client.post(
            "/agent/service/api/knowledge/weiqiyingxue/symptom-mapping",
            json={"symptom_list": ["咳嗽"]},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["data"][0]["stage"], "卫分")
        self.assertEqual(body["meta"]["source_table"], "weiqiyingxue_symptom_mapping")
        self.assertEqual(body["meta"]["knowledge_mode"], "database")

    @patch("app.routers.knowledge.sanjiao.query_symptom_mapping")
    def test_sj_api_exposes_database_provenance(self, query):
        query.return_value = [
            {
                "record_id": 1,
                "jiao": "上焦",
                "knowledge_mode": "database",
            }
        ]
        response = self.client.post(
            "/agent/service/api/knowledge/sanjiao/symptom-mapping",
            json={"symptom_list": ["咳嗽"]},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["data"][0]["jiao"], "上焦")
        self.assertEqual(body["meta"]["source_table"], "sanjiao_symptom_mapping")
        self.assertEqual(body["meta"]["knowledge_mode"], "database")

    @patch("app.routers.knowledge.jingluo.query_theory")
    def test_jingluo_api_exposes_database_provenance(self, query):
        query.return_value = [
            {
                "record_id": 13,
                "jingluo_name": "督脉",
                "knowledge_mode": "database",
            }
        ]
        response = self.client.post(
            "/agent/service/api/knowledge/jingluo/theory",
            json={"jingluo_name": "督脉"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["data"][0]["knowledge_mode"], "database")
        self.assertEqual(body["meta"]["source_table"], "jingluo_theory")
        self.assertEqual(body["meta"]["knowledge_mode"], "database")

    def test_jingluo_aliases_of_same_channel_are_rejected(self):
        response = self.client.post(
            "/agent/service/api/knowledge/jingluo/differentiation",
            json={"jingluo_a": "心经", "jingluo_b": "手少阴心经"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_type"], "validation_error")

    def test_validation_uses_common_error_shape(self):
        response = self.client.post(
            "/agent/service/api/knowledge/qixue/differentiation",
            json={"factor_a": "气虚", "factor_b": "气虚"},
        )
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["code"], 1)
        self.assertEqual(body["error_type"], "validation_error")

    @patch("app.routers.knowledge.etiology.query_theory")
    def test_dependency_error_is_sanitized(self, query):
        query.side_effect = RuntimeError("database host and credential details")
        response = self.client.post(
            "/agent/service/api/knowledge/etiology/theory",
            json={"etiology_name": "寒邪"},
        )
        self.assertEqual(response.status_code, 503)
        text = response.text
        self.assertNotIn("credential", text)
        self.assertNotIn("database host", text)
        self.assertEqual(response.json()["error_type"], "dependency_unavailable")


if __name__ == "__main__":
    unittest.main()
