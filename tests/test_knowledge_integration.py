from __future__ import annotations

import os
import unittest

from fastapi.testclient import TestClient

from app.main import app


@unittest.skipUnless(
    os.getenv("CMEAGENT_RUN_DB_TESTS") == "1",
    "set CMEAGENT_RUN_DB_TESTS=1 to run live read-only database tests",
)
class LiveKnowledgeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def post(self, path: str, payload: dict):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["code"], 0)
        return body

    def test_etiology_tools(self):
        classification = self.post(
            "/agent/service/api/knowledge/etiology/classification",
            {"symptom_list": ["头痛", "无汗"]},
        )
        names = {item["etiology_name"] for item in classification["data"]}
        self.assertIn("寒邪", names)

        theory = self.post(
            "/agent/service/api/knowledge/etiology/theory",
            {"etiology_name": "寒邪"},
        )
        self.assertEqual(theory["data"][0]["etiology_name"], "寒邪")

        differentiation = self.post(
            "/agent/service/api/knowledge/etiology/differentiation",
            {"etiology_a": "风邪", "etiology_b": "寒邪"},
        )
        self.assertEqual(differentiation["data"][0]["etiology_a"], "风邪")

    def test_qixue_tools(self):
        classification = self.post(
            "/agent/service/api/knowledge/qixue/classification",
            {"symptom_list": ["神疲乏力", "心悸失眠"]},
        )
        names = {item["factor_name"] for item in classification["data"]}
        self.assertIn("气虚", names)

        theory = self.post(
            "/agent/service/api/knowledge/qixue/theory",
            {"factor_name": "气虚"},
        )
        self.assertEqual(theory["data"][0]["factor_name"], "气虚")

        differentiation = self.post(
            "/agent/service/api/knowledge/qixue/differentiation",
            {"factor_a": "痰浊", "factor_b": "血瘀"},
        )
        self.assertEqual(differentiation["data"][0]["factor_a"], "痰浊")

    def test_zangfu_tools(self):
        classification = self.post(
            "/agent/service/api/knowledge/zangfu/symptom-mapping",
            {"symptom_list": ["心悸", "气短"]},
        )
        self.assertGreater(len(classification["data"]), 0)

        candidate = classification["data"][0]["zangfu_name"]
        theory = self.post(
            "/agent/service/api/knowledge/zangfu/theory",
            {"zangfu_name": candidate},
        )
        self.assertEqual(theory["data"][0]["zangfu_name"], candidate)

        organ_theory = self.post(
            "/agent/service/api/knowledge/zangfu/theory",
            {"zangfu_name": "心"},
        )
        self.assertGreater(len(organ_theory["data"]), 0)
        self.assertEqual(organ_theory["data"][0]["name_match_type"], "organ_prefix")

        differentiation = self.post(
            "/agent/service/api/knowledge/zangfu/differentiation",
            {"zangfu_a": "心血虚", "zangfu_b": "心阴虚"},
        )
        self.assertEqual(differentiation["data"][0]["zangfu_a"], "心血虚")

    def test_liujing_tools(self):
        classification = self.post(
            "/agent/service/api/knowledge/liujing/symptom-mapping",
            {"symptom_list": ["恶寒", "无汗"]},
        )
        self.assertGreater(len(classification["data"]), 0)

        candidate = classification["data"][0]["liujing_name"]
        theory = self.post(
            "/agent/service/api/knowledge/liujing/theory",
            {"liujing_name": candidate},
        )
        self.assertEqual(theory["data"][0]["liujing_name"], candidate)

        stage_theory = self.post(
            "/agent/service/api/knowledge/liujing/theory",
            {"liujing_name": "太阳病"},
        )
        self.assertGreater(len(stage_theory["data"]), 0)
        self.assertEqual(stage_theory["data"][0]["name_match_type"], "stage_prefix")

        differentiation = self.post(
            "/agent/service/api/knowledge/liujing/differentiation",
            {"liujing_a": "少阴热化", "liujing_b": "少阴寒化"},
        )
        self.assertEqual(differentiation["data"][0]["liujing_a"], "少阴热化")

    def test_jingluo_database_tools(self):
        classification = self.post(
            "/agent/service/api/knowledge/jingluo/symptom-mapping",
            {"symptom_list": ["腰骶脊背痛", "项背强直"]},
        )
        self.assertEqual(classification["meta"]["knowledge_mode"], "database")
        self.assertEqual(classification["data"][0]["jingluo_name"], "督脉")
        self.assertEqual(classification["data"][0]["evidence_source"], "database")
        self.assertGreater(classification["data"][0]["evidence_strength"], 0)

        theory = self.post(
            "/agent/service/api/knowledge/jingluo/theory",
            {"jingluo_name": "心经"},
        )
        self.assertEqual(theory["data"][0]["jingluo_name"], "手少阴心经")
        self.assertEqual(theory["data"][0]["source_table"], "jingluo_theory")

        differentiation = self.post(
            "/agent/service/api/knowledge/jingluo/differentiation",
            {"jingluo_a": "心包经", "jingluo_b": "心经"},
        )
        self.assertEqual(differentiation["data"][0]["rule_type"], "database_rule")
        self.assertEqual(
            differentiation["data"][0]["stored_pair"],
            "手少阴心经 vs 手厥阴心包经",
        )

    def test_wqyx_symptom_mapping(self):
        mapping = self.post(
            "/agent/service/api/knowledge/weiqiyingxue/symptom-mapping",
            {"symptom_list": ["发热与恶寒并见", "咳嗽", "脉浮数"]},
        )
        self.assertEqual(mapping["meta"]["source_table"], "weiqiyingxue_symptom_mapping")
        self.assertEqual(mapping["meta"]["knowledge_mode"], "database")
        self.assertEqual(mapping["data"][0]["stage"], "卫分")
        self.assertEqual(mapping["data"][0]["matched_count"], 3)
        self.assertGreater(mapping["data"][0]["evidence_strength"], 0)

    def test_sj_symptom_mapping(self):
        mapping = self.post(
            "/agent/service/api/knowledge/sanjiao/symptom-mapping",
            {"symptom_list": ["微恶风寒", "咳嗽", "脉浮数"]},
        )
        self.assertEqual(mapping["meta"]["source_table"], "sanjiao_symptom_mapping")
        self.assertEqual(mapping["meta"]["knowledge_mode"], "database")
        self.assertEqual(mapping["data"][0]["jiao"], "上焦")
        self.assertEqual(mapping["data"][0]["subtype"], "肺卫受邪")
        self.assertEqual(mapping["data"][0]["matched_count"], 3)


if __name__ == "__main__":
    unittest.main()
