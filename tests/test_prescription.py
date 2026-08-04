from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import prescription


CATALOG = [
    {
        "name": "太阳伤寒证",
        "aliases": ["麻黄汤证"],
        "symptoms": ["恶寒", "发热", "无汗", "头痛", "喘", "舌苔薄白", "脉浮紧"],
        "locations": ["表"],
        "natures": ["寒"],
        "trends": ["邪盛"],
    },
    {
        "name": "太阳中风证",
        "aliases": ["桂枝汤证"],
        "symptoms": ["发热", "汗出", "恶风", "脉浮缓"],
        "locations": ["表"],
        "natures": ["风"],
        "trends": ["营卫不和"],
    },
]

FORMULA_ROWS = [
    {
        "syndrome_name": "太阳伤寒证",
        "mechanism_name": "风寒束表，营卫郁滞",
        "treatment_name": "发汗解表，宣肺平喘",
        "formula_code": "600110017",
        "formula_name": "麻黄汤",
        "formula_aliases": [],
        "medicines": [
            {"name": "麻黄", "dosage_grams": 9.0, "role": "君"},
            {"name": "桂枝", "dosage_grams": 6, "role": "臣"},
        ],
        "sources": ["《伤寒论》"],
    }
]

FORMULA_DETAIL = {
    "formula_code": "600110017",
    "formula_name": "麻黄汤",
    "medicines": [
        {"name": "桂枝", "dosage_grams": 6, "role": "臣"},
        {"name": "麻黄", "dosage_grams": 9.0, "role": "君"},
    ],
    "sources": ["《伤寒论》"],
}

CASE_STATE = {
    "patient": {
        "standardized_symptoms": ["恶寒", "发热", "无汗", "头痛", "喘"],
        "tongue": ["舌苔薄白"],
        "pulse": ["脉浮紧"],
    },
    "stages": {
        "bagang": {
            "status": "completed",
            "is_clear": True,
            "conclusion": {
                "surface_interior": "表",
                "cold_heat": "寒",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
        },
        "etiology": {"conclusion": {"mechanism": "风寒束表，营卫郁滞"}},
        "zangfu": {"conclusion": {"treatment": "发汗解表，宣肺平喘"}},
    },
}

DIAGNOSIS = {
    "final_assessment": {
        "conclusion_status": "complete",
        "primary_syndrome": {"name": "太阳伤寒证"},
        "mechanism": "风寒束表，营卫郁滞",
        "treatment": "发汗解表，宣肺平喘",
    }
}


class PrescriptionPureFunctionTests(unittest.TestCase):
    def test_syndrome_name_and_alias_matching(self):
        exact = prescription.rank_syndrome_candidates(CATALOG, ["太阳伤寒证"], ["恶寒"], [])
        alias = prescription.rank_syndrome_candidates(CATALOG, ["麻黄汤证"], ["恶寒"], [])
        self.assertEqual(exact[0]["name"], "太阳伤寒证")
        self.assertEqual(exact[0]["match_mode"], "exact_name")
        self.assertEqual(alias[0]["name"], "太阳伤寒证")
        self.assertEqual(alias[0]["match_mode"], "alias")

    def test_character_tfidf_neighbor_is_constrained_to_catalog(self):
        ranked = prescription.rank_syndrome_candidates(
            CATALOG,
            ["太阳伤寒"],
            ["恶寒", "无汗", "脉浮紧"],
            ["风寒束表"],
        )
        self.assertEqual(ranked[0]["name"], "太阳伤寒证")
        self.assertTrue({item["name"] for item in ranked}.issubset({"太阳伤寒证", "太阳中风证"}))

    def test_formula_paths_are_deduplicated_by_formula_code(self):
        duplicated = FORMULA_ROWS + [
            FORMULA_ROWS[0]
            | {
                "mechanism_name": "寒邪束表",
                "treatment_name": "辛温解表",
            }
        ]
        formulas = prescription._aggregate_formula_rows(duplicated)
        self.assertEqual(len(formulas), 1)
        self.assertEqual(len(formulas[0]["paths"]), 2)

    def test_similar_case_parser_keeps_structured_fields(self):
        parsed = prescription.parse_similar_case_response(
            {
                "success": True,
                "匹配率": 0.75,
                "最佳医案": {
                    "医案名": "示例.txt",
                    "匹配率": 0.75,
                    "matched_symptoms": ["恶寒", "无汗"],
                    "医案内容": (
                        "诊断：太阳病\n辨证：太阳伤寒证\n"
                        "立法：发汗解表\n方药：麻黄汤\n"
                        "二诊：药后汗出\n随诊：诸症好转\n按语：从表论治"
                    ),
                },
            }
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["syndrome"], "太阳伤寒证")
        self.assertIn("麻黄汤", parsed["initial_formula"])
        self.assertTrue(parsed["positive_outcome"])

    def test_low_quality_similar_case_cannot_raise_formula_score(self):
        formulas = prescription._aggregate_formula_rows(FORMULA_ROWS)
        syndromes = prescription.rank_syndrome_candidates(
            CATALOG, ["太阳伤寒证"], ["恶寒", "发热"], ["发汗解表"]
        )
        scored = prescription._score_formulas(
            formulas,
            syndromes,
            ["恶寒", "发热"],
            ["发汗解表"],
            {
                "match_rate": 0.49,
                "matched_count": 2,
                "initial_formula": "麻黄汤",
                "positive_outcome": True,
            },
        )
        self.assertEqual(scored[0]["score_components"]["similar_case_support"], 0.0)


class PrescriptionScenarioTests(unittest.TestCase):
    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths", return_value=FORMULA_ROWS)
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_complete_diagnosis_returns_single_selectable_graph_formula(self, _catalog, _paths, _case):
        result = prescription.search_candidates(CASE_STATE, DIAGNOSIS)
        self.assertEqual(result["status"], "candidates")
        self.assertEqual(result["candidates"][0]["formula_code"], "600110017")
        self.assertTrue(result["candidates"][0]["selection_allowed"])
        self.assertNotIn("medicines", result["candidates"][0])

    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths", return_value=FORMULA_ROWS)
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_snapshot_fallback_requires_clear_bagang(self, _catalog, _paths, _case):
        state = {"patient": CASE_STATE["patient"], "stages": {}}
        result = prescription.search_candidates(state, {})
        self.assertEqual(result["status"], "no_prescription")
        self.assertIn("bagang_incomplete_for_snapshot_fallback", result["meta"]["abstention_reasons"])

    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths", return_value=FORMULA_ROWS)
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_snapshot_fallback_can_resolve_with_complete_expert_evidence(
        self, _catalog, _paths, _case
    ):
        state = CASE_STATE | {
            "stages": CASE_STATE["stages"]
            | {"final_review": {"conclusion": {"syndrome": "太阳伤寒证"}}}
        }
        result = prescription.search_candidates(state, {})
        self.assertEqual(result["status"], "candidates")
        self.assertEqual(result["meta"]["diagnosis_source"], "snapshot_fallback")
        self.assertGreaterEqual(result["syndrome_candidates"][0]["resolution_score"], 0.70)

    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog")
    def test_complete_diagnosis_still_abstains_on_current_conflict(self, catalog):
        state = CASE_STATE | {"conflicts": ["当前病机冲突"]}
        result = prescription.search_candidates(state, DIAGNOSIS)
        self.assertEqual(result["status"], "no_prescription")
        catalog.assert_not_called()

    def test_unresolved_expert_conflict_abstains_before_graph_query(self):
        state = CASE_STATE | {"conflicts": ["病位结论冲突"]}
        result = prescription.search_candidates(state, {})
        self.assertEqual(result["status"], "no_prescription")
        self.assertIn("unresolved_risk_or_expert_conflict", result["meta"]["abstention_reasons"])

    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths")
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_tied_formulas_without_exclusive_evidence_abstain(self, _catalog, paths, _case):
        paths.return_value = FORMULA_ROWS + [
            FORMULA_ROWS[0]
            | {
                "formula_code": "600110018",
                "formula_name": "同分方",
            }
        ]
        result = prescription.search_candidates(CASE_STATE, DIAGNOSIS)
        self.assertEqual(result["status"], "no_prescription")
        self.assertIn("formula_candidates_not_separable", result["meta"]["abstention_reasons"])

    @patch("app.services.prescription.prescription_graph.load_formula_detail", return_value=FORMULA_DETAIL)
    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths", return_value=FORMULA_ROWS)
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_finalize_requeries_graph_and_returns_canonical_medicines(
        self, _catalog, _paths, _case, detail
    ):
        candidates = prescription.search_candidates(CASE_STATE, DIAGNOSIS)
        candidate = candidates["candidates"][0]
        path = candidate["paths"][0]
        result = prescription.finalize_prescription(
            CASE_STATE,
            DIAGNOSIS,
            {
                "graph_syndrome": path["syndrome"],
                "formula_code": candidate["formula_code"],
                "path_id": path["path_id"],
                "evidence_refs": [candidate["evidence_refs"][0]],
            },
        )
        self.assertEqual(result["status"], "prescribed_for_test")
        self.assertEqual(result["prescription"]["medicines"][0]["name"], "麻黄")
        self.assertEqual(result["prescription"]["medicines"][0]["dosage_grams"], "9")
        self.assertFalse(result["meta"]["clinical_safety_evaluated"])
        detail.assert_called_once_with("600110017")

    @patch("app.services.prescription.fetch_similar_case", return_value=(None, True))
    @patch("app.services.prescription.prescription_graph.load_formula_paths", return_value=FORMULA_ROWS)
    @patch("app.services.prescription.prescription_graph.load_syndrome_catalog", return_value=CATALOG)
    def test_finalize_rejects_unknown_formula_and_path(self, _catalog, _paths, _case):
        result = prescription.finalize_prescription(
            CASE_STATE,
            DIAGNOSIS,
            {
                "graph_syndrome": "模型自造证候",
                "formula_code": "not-in-graph",
                "path_id": "fake-path",
                "evidence_refs": ["graph:path:fake-path"],
            },
        )
        self.assertEqual(result["status"], "no_prescription")
        self.assertIn("selected_formula_not_allowed", result["meta"]["abstention_reasons"])


class PrescriptionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_openapi_contains_prescription_tools(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/agent/service/api/knowledge/prescription/candidates", paths)
        self.assertIn("/agent/service/api/knowledge/prescription/finalize", paths)

    def test_finalize_rejects_llm_supplied_medicines_and_dosages(self):
        response = self.client.post(
            "/agent/service/api/knowledge/prescription/finalize",
            json={
                "case_state": CASE_STATE,
                "diagnosis": DIAGNOSIS,
                "selection": {
                    "graph_syndrome": "太阳伤寒证",
                    "formula_code": "600110017",
                    "path_id": "some-path",
                    "evidence_refs": ["graph:path:some-path"],
                    "medicines": [{"name": "附子", "dosage_grams": "30"}],
                },
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_type"], "validation_error")

    @patch("app.routers.prescription.prescription.search_candidates")
    def test_neo4j_error_is_sanitized(self, search):
        search.side_effect = prescription.PrescriptionDependencyError(
            "host=private user=neo4j password=secret"
        )
        response = self.client.post(
            "/agent/service/api/knowledge/prescription/candidates",
            json={"case_state": CASE_STATE, "diagnosis": DIAGNOSIS},
        )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("password", response.text)
        self.assertNotIn("private", response.text)
        self.assertEqual(response.json()["error_type"], "dependency_unavailable")


if __name__ == "__main__":
    unittest.main()
