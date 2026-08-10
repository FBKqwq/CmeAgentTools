from __future__ import annotations

import copy
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import diagnosis


CASE_STATE = {
    "patient": {
        "standardized_symptoms": ["恶寒", "发热", "无汗", "头痛"],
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
        "final_review": {
            "conclusion": {
                "syndrome_name": "太阳伤寒证",
                "diagnosis_name": "太阳病",
            }
        },
    },
    "conflicts": [],
    "safety_flags": [],
}


BRIDGE_ROW = {
    "diagnosis_element_id": "4:disease:1",
    "diagnosis_name": "太阳病",
    "diagnosis_aliases": ["太阳证"],
    "diagnosis_code": "D001",
    "diagnosis_number": 1,
    "syndrome_element_id": "4:syndrome:1",
    "syndrome_name": "太阳伤寒证",
    "syndrome_aliases": ["麻黄汤证"],
    "syndrome_code": None,
    "syndrome_number": None,
    "matched_symptoms": [
        {"name": "恶寒", "four_diagnostics": "问诊"},
        {"name": "无汗", "four_diagnostics": "问诊"},
        {"name": "脉浮紧", "four_diagnostics": "切诊"},
    ],
    "locations": [{"name": "表", "aliases": []}],
    "natures": [
        {"name": "寒", "aliases": []},
        {"name": "实", "aliases": []},
    ],
    "trends": [{"name": "邪盛", "aliases": []}],
}


SECOND_ROW = {
    **BRIDGE_ROW,
    "diagnosis_element_id": "4:disease:2",
    "diagnosis_name": "感冒",
    "diagnosis_code": "D002",
    "syndrome_element_id": "4:syndrome:2",
    "syndrome_name": "风寒束表证",
    "matched_symptoms": [
        {"name": "恶寒", "four_diagnostics": "问诊"},
        {"name": "头痛", "four_diagnostics": "问诊"},
    ],
}

DIMENSION_ROW = {
    **SECOND_ROW,
    "locations": [{"name": "肺卫", "aliases": []}],
    "natures": [{"name": "风寒", "aliases": []}],
    "trends": [{"name": "由表入里", "aliases": []}],
    "etiologies": [{"name": "外感风寒", "aliases": []}],
    "mechanisms": [{"name": "风寒束表，肺卫失宣", "aliases": []}],
}

TIED_ROW = {
    **SECOND_ROW,
    "matched_symptoms": BRIDGE_ROW["matched_symptoms"],
}


SIMILAR_CASE = {
    "case_name": "脱敏医案",
    "match_rate": 0.75,
    "matched_count": 2,
    "matched_symptoms": ["恶寒", "无汗"],
    "diagnosis": "太阳病",
    "syndrome": "太阳伤寒证",
    "initial_formula": "不得进入诊断结果",
    "source": "测试来源",
}


class DiagnosisServiceTests(unittest.TestCase):
    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW],
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.resolve_symptom_terms",
        return_value=[
            {
                "name": "脉浮紧",
                "source_refs": ["snapshot:stages.zangfu.evidence.1.statement"],
            },
            {
                "name": "舌红",
                "source_refs": ["snapshot:stages.bagang.evidence.2.statement"],
            },
        ],
    )
    def test_evidence_falls_back_to_positive_snapshot_evidence(
        self, resolver, _graph, _case
    ):
        state = copy.deepcopy(CASE_STATE)
        state["patient"]["standardized_symptoms"] = []
        state["patient"]["tongue"] = {}
        state["patient"]["pulse"] = {}
        state["patient"]["chief_complaint"] = "心慌头晕"
        state["stages"]["zangfu"] = {
            "status": "completed",
            "is_clear": True,
            "evidence": [
                {"statement": "无恶寒发热→排除外感"},
                {"statement": "脉滑如珠滚盘→支持痰湿"},
            ],
        }

        result = diagnosis.search_evidence(state, "snapshot-fallback")

        self.assertEqual(result["status"], "evidence_ready")
        self.assertEqual(result["patient_term_source"], "snapshot_evidence_fallback")
        sent_items = resolver.call_args.args[0]
        self.assertFalse(any("无恶寒发热" in item["text"] for item in sent_items))
        self.assertIn("snapshot:stages.zangfu.evidence.1.statement", result["graph_candidates"][0]["evidence_refs"])

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW, DIMENSION_ROW],
    )
    def test_candidate_differences_include_diagnostic_dimensions(self, _graph, _case):
        result = diagnosis.search_evidence(CASE_STATE, "snapshot-dimensions")
        difference = result["candidate_differences"][0]
        self.assertIn("病位", difference["discriminating_dimensions"])
        self.assertIn("病性与邪正", difference["discriminating_dimensions"])
        self.assertIn("病因", difference["discriminating_dimensions"])
        self.assertIn("病机", difference["discriminating_dimensions"])
        self.assertIn("病势", difference["discriminating_dimensions"])

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(SIMILAR_CASE, "matched"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW, SECOND_ROW],
    )
    def test_evidence_search_is_readonly_and_graph_grounded(self, _graph, _case):
        original = copy.deepcopy(CASE_STATE)
        result = diagnosis.search_evidence(CASE_STATE, "snapshot-7")

        self.assertEqual(CASE_STATE, original)
        self.assertEqual(result["status"], "evidence_ready")
        first = result["graph_candidates"][0]
        self.assertEqual(first["diagnosis"]["name"], "太阳病")
        self.assertEqual(first["syndrome"]["name"], "太阳伤寒证")
        self.assertEqual(first["diagnosis"]["match_mode"], "exact_name")
        self.assertEqual(first["syndrome"]["match_mode"], "exact_name")
        self.assertFalse(first["direct_disease_syndrome_relation"])
        self.assertEqual(
            result["meta"]["association_semantics"],
            "shared_patient_symptom_bridge_not_native_relation",
        )
        self.assertNotIn("initial_formula", result["similar_cases"][0])
        self.assertEqual(
            first["score_semantics"],
            "retrieval_ranking_not_diagnosis_probability",
        )
        self.assertNotIn("case_name", result["similar_cases"][0])
        self.assertTrue(result["similar_cases"][0]["case_ref"].startswith("similar_case:"))
        self.assertEqual(result["meta"]["similar_case_status"], "matched")

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch("app.services.diagnosis.diagnosis_graph.load_bridge_candidates")
    def test_patient_term_prioritizes_same_named_diagnosis(self, graph, _case):
        state = copy.deepcopy(CASE_STATE)
        state["stages"].pop("final_review")
        generic = {**SECOND_ROW, "diagnosis_name": "普通候选"}
        named = {
            **SECOND_ROW,
            "diagnosis_element_id": "4:disease:chief",
            "diagnosis_name": "头痛",
        }
        graph.return_value = [generic, named]

        result = diagnosis.search_evidence(state, "snapshot-chief")

        self.assertEqual(result["graph_candidates"][0]["diagnosis"]["name"], "头痛")
        self.assertEqual(
            result["graph_candidates"][0]["diagnosis"]["match_mode"],
            "exact_name",
        )

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch("app.services.diagnosis.diagnosis_graph.load_bridge_candidates")
    def test_evidence_candidate_set_is_bounded_for_full_ledger_review(
        self, graph, _case
    ):
        graph.return_value = [
            {
                **SECOND_ROW,
                "diagnosis_element_id": f"4:disease:{index}",
                "diagnosis_name": f"候选{index}",
            }
            for index in range(12)
        ]

        result = diagnosis.search_evidence(CASE_STATE, "snapshot-bounded")

        self.assertEqual(len(result["graph_candidates"]), 8)

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(SIMILAR_CASE, "matched"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[],
    )
    def test_similar_case_cannot_replace_graph_candidate(self, _graph, _case):
        result = diagnosis.search_evidence(CASE_STATE, "snapshot-7")
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["graph_candidates"], [])
        self.assertIn(
            "no_disease_symptom_syndrome_bridge_hit",
            result["evidence_gaps"],
        )
        self.assertFalse(result["meta"]["similar_case_unavailable"])

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW],
    )
    def test_pair_ref_binds_full_snapshot_not_only_symptoms(self, _graph, _case):
        first = diagnosis.search_evidence(CASE_STATE, "snapshot-7")
        changed = copy.deepcopy(CASE_STATE)
        changed["patient"]["additional_info"] = {"course": "第3天"}
        second = diagnosis.search_evidence(changed, "snapshot-7")
        self.assertNotEqual(first["snapshot_digest"], second["snapshot_digest"])
        self.assertNotEqual(
            first["graph_candidates"][0]["pair_ref"],
            second["graph_candidates"][0]["pair_ref"],
        )

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW],
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.verify_diagnosis_pair",
        return_value=BRIDGE_ROW,
    )
    def test_finalize_requeries_pair_and_returns_graph_names(
        self, verify, _graph, _case
    ):
        evidence = diagnosis.search_evidence(CASE_STATE, "snapshot-7")
        candidate = evidence["graph_candidates"][0]
        result = diagnosis.finalize_diagnosis(
            CASE_STATE,
            "snapshot-7",
            {
                "syndrome_element_id": candidate["syndrome"]["element_id"],
                "syndrome_name": candidate["syndrome"]["name"],
                "diagnosis_element_id": candidate["diagnosis"]["element_id"],
                "diagnosis_name": candidate["diagnosis"]["name"],
                "pair_ref": candidate["pair_ref"],
                "evidence_refs": candidate["evidence_refs"],
            },
        )
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["exact_syndrome"]["name"], "太阳伤寒证")
        self.assertEqual(result["confirmed_diagnosis"]["name"], "太阳病")
        self.assertFalse(result["direct_disease_syndrome_relation"])
        self.assertTrue(result["clinical_review_required"])
        verify.assert_called_once()

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW],
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.verify_diagnosis_pair",
        return_value=BRIDGE_ROW,
    )
    def test_finalize_rejects_tampered_pair_ref(self, _verify, _graph, _case):
        result = diagnosis.finalize_diagnosis(
            CASE_STATE,
            "snapshot-7",
            {
                "syndrome_element_id": "4:syndrome:1",
                "syndrome_name": "太阳伤寒证",
                "diagnosis_element_id": "4:disease:1",
                "diagnosis_name": "太阳病",
                "pair_ref": "0" * 24,
                "evidence_refs": ["graph:disease:4:disease:1"],
            },
        )
        self.assertEqual(result["status"], "not_confirmed")
        self.assertIn(
            "selected_candidate_not_in_fresh_evidence_result",
            result["rejection_reasons"],
        )

    @patch(
        "app.services.diagnosis.prescription.fetch_similar_case_with_status",
        return_value=(None, "no_match"),
    )
    @patch(
        "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
        return_value=[BRIDGE_ROW, SECOND_ROW],
    )
    def test_ambiguous_candidates_require_structured_expert_review(
        self, _graph, _case
    ):
        state = copy.deepcopy(CASE_STATE)
        state["stages"].pop("final_review")
        with patch(
            "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
            return_value=[BRIDGE_ROW, TIED_ROW],
        ):
            evidence = diagnosis.search_evidence(state, "snapshot-tie")
        selected = evidence["graph_candidates"][1]
        selection = {
            "syndrome_element_id": selected["syndrome"]["element_id"],
            "syndrome_name": selected["syndrome"]["name"],
            "diagnosis_element_id": selected["diagnosis"]["element_id"],
            "diagnosis_name": selected["diagnosis"]["name"],
            "pair_ref": selected["pair_ref"],
            "evidence_refs": selected["evidence_refs"],
        }

        with patch(
            "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
            return_value=[BRIDGE_ROW, TIED_ROW],
        ):
            without_review = diagnosis.finalize_diagnosis(
                state,
                "snapshot-tie",
                selection,
            )
        self.assertEqual(without_review["status"], "not_confirmed")
        self.assertIn(
            "candidate_is_not_top_ranked",
            without_review["rejection_reasons"],
        )

        competing_ref = evidence["graph_candidates"][0]["pair_ref"]
        selected_row = (
            BRIDGE_ROW
            if selected["diagnosis"]["element_id"]
            == BRIDGE_ROW["diagnosis_element_id"]
            else TIED_ROW
        )
        review = {
            "agent": "bagang",
            "mode": "diagnostic_review",
            "state_delta": {},
            "answer": "现有证据支持所选候选",
            "supported_candidate_refs": [selected["pair_ref"]],
            "weakened_candidate_refs": [competing_ref],
            "evidence": ["snapshot:stages.bagang.conclusion"],
            "conflicts": [],
            "uncertainty": [],
            "next_question": None,
        }
        with (
            patch(
                "app.services.diagnosis.diagnosis_graph.load_bridge_candidates",
                return_value=[BRIDGE_ROW, TIED_ROW],
            ),
            patch(
                "app.services.diagnosis.diagnosis_graph.verify_diagnosis_pair",
                return_value=selected_row,
            ),
        ):
            confirmed = diagnosis.finalize_diagnosis(
                state,
                "snapshot-tie",
                selection,
                [review],
            )
        self.assertEqual(confirmed["status"], "confirmed")

    @patch("app.services.diagnosis.diagnosis_graph.load_bridge_candidates")
    def test_unresolved_conflict_stops_before_graph_query(self, graph):
        state = copy.deepcopy(CASE_STATE)
        state["conflicts"] = ["八纲与下游结论冲突"]
        result = diagnosis.search_evidence(state, "snapshot-7")
        self.assertEqual(result["status"], "insufficient")
        self.assertIn(
            "unresolved_risk_or_expert_conflict",
            result["evidence_gaps"],
        )
        graph.assert_not_called()

    def test_finalize_rejects_review_that_changes_state_or_questions_patient(self):
        result = diagnosis.finalize_diagnosis(
            CASE_STATE,
            "snapshot-7",
            {
                "syndrome_element_id": "4:syndrome:1",
                "syndrome_name": "太阳伤寒证",
                "diagnosis_element_id": "4:disease:1",
                "diagnosis_name": "太阳病",
                "pair_ref": "a" * 24,
                "evidence_refs": ["graph:disease:4:disease:1"],
            },
            [
                {
                    "mode": "diagnostic_review",
                    "state_delta": {"patient": {"symptoms": ["新增症状"]}},
                    "next_question": "患者是否口渴？",
                }
            ],
        )
        self.assertEqual(result["status"], "not_confirmed")
        self.assertIn(
            "invalid_diagnostic_review_contract",
            result["rejection_reasons"],
        )


class DiagnosisApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_openapi_contains_diagnosis_tools(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/agent/service/api/knowledge/diagnosis/evidence", paths)
        self.assertIn("/agent/service/api/knowledge/diagnosis/finalize", paths)

    @patch("app.routers.diagnosis.diagnosis.search_evidence")
    def test_evidence_accepts_platform_json_string_values(self, search):
        search.return_value = {"status": "insufficient"}
        response = self.client.post(
            "/agent/service/api/knowledge/diagnosis/evidence",
            json={
                "case_state": json.dumps(CASE_STATE, ensure_ascii=False),
                "snapshot_version": 7,
            },
        )
        self.assertEqual(response.status_code, 200)
        search.assert_called_once_with(CASE_STATE, "7")

    @patch("app.routers.diagnosis.diagnosis.finalize_diagnosis")
    def test_finalize_accepts_platform_json_string_values(self, finalize):
        finalize.return_value = {"status": "not_confirmed"}
        selection = {
            "syndrome_element_id": "4:syndrome:1",
            "syndrome_name": "太阳伤寒证",
            "diagnosis_element_id": "4:disease:1",
            "diagnosis_name": "太阳病",
            "pair_ref": "a" * 24,
            "evidence_refs": ["graph:disease:4:disease:1"],
        }
        review_results = [
            {
                "mode": "diagnostic_review",
                "state_delta": {},
                "next_question": None,
            }
        ]
        response = self.client.post(
            "/agent/service/api/knowledge/diagnosis/finalize",
            json={
                "case_state": json.dumps(CASE_STATE, ensure_ascii=False),
                "snapshot_version": 7,
                "selection": json.dumps(selection, ensure_ascii=False),
                "review_results": json.dumps(review_results, ensure_ascii=False),
            },
        )
        self.assertEqual(response.status_code, 200)
        finalize.assert_called_once_with(CASE_STATE, "7", selection, review_results)

    def test_finalize_rejects_model_added_relation_or_state_delta(self):
        response = self.client.post(
            "/agent/service/api/knowledge/diagnosis/finalize",
            json={
                "case_state": CASE_STATE,
                "snapshot_version": "snapshot-7",
                "selection": {
                    "syndrome_element_id": "4:syndrome:1",
                    "syndrome_name": "太阳伤寒证",
                    "diagnosis_element_id": "4:disease:1",
                    "diagnosis_name": "太阳病",
                    "pair_ref": "a" * 24,
                    "evidence_refs": ["graph:disease:4:disease:1"],
                    "relation_ref": "模型伪造的疾病证候直接关系",
                    "state_delta": {"patient": {"symptoms": ["新增症状"]}},
                },
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_type"], "validation_error")

    @patch("app.routers.diagnosis.diagnosis.search_evidence")
    def test_dependency_error_is_sanitized(self, search):
        search.side_effect = diagnosis.DiagnosisDependencyError(
            "host=private user=neo4j password=secret"
        )
        response = self.client.post(
            "/agent/service/api/knowledge/diagnosis/evidence",
            json={
                "case_state": CASE_STATE,
                "snapshot_version": "snapshot-7",
            },
        )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("password", response.text)
        self.assertNotIn("private", response.text)
        self.assertEqual(response.json()["error_type"], "dependency_unavailable")


if __name__ == "__main__":
    unittest.main()
