from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas.session_state import (
    AdmissionDecision,
    ALL_STAGE_KEYS,
    CloseSessionPayload,
    ExpertResultReference,
    InitializePayload,
    RecordAnswerPayload,
    RecordQuestionPayload,
    RollbackStagePayload,
    RouteDecision,
    SessionStateRequest,
    UpdateOrchestrationPayload,
    UpdateStagePayload,
)
from app.services import session_state
from app.services.session_state import SessionStateError


def make_initialize_payload(limit: int = 2) -> InitializePayload:
    return InitializePayload.model_validate(
        {
            "patient": {
                "patient_id": 1,
                "records_id": 2,
                "chief_complaint": "反复发热",
                "age": 30,
                "gender": "女",
                "standardized_symptoms": ["发热", "口苦"],
            },
            "stages": [
                {"stage_key": stage_key, "question_limit": limit}
                for stage_key in ALL_STAGE_KEYS
            ],
        }
    )


def make_state(limit: int = 2) -> dict:
    return session_state._initial_state(  # noqa: SLF001
        make_initialize_payload(limit),
        "2026-07-17T00:00:00+00:00",
    )


class RequestValidationTests(unittest.TestCase):
    def test_mutation_requires_request_and_version(self):
        with self.assertRaises(ValidationError):
            SessionStateRequest.model_validate(
                {
                    "operation": "record_question",
                    "session_id": "instance-1",
                    "payload": {"stage_key": "bagang", "question": "是否恶寒？"},
                }
            )

    def test_initialize_requires_all_eight_stages(self):
        payload = make_initialize_payload().model_dump()
        payload["stages"].pop()
        with self.assertRaises(ValidationError):
            InitializePayload.model_validate(payload)

    def test_get_rejects_payload(self):
        with self.assertRaises(ValidationError):
            SessionStateRequest.model_validate(
                {
                    "operation": "get",
                    "session_id": "instance-1",
                    "payload": {"unexpected": True},
                }
            )

    def test_new_mutations_require_request_and_version(self):
        for operation, payload in (
            (
                "rollback_stage",
                {"stage_key": "bagang", "reason": "冲突复核不通过"},
            ),
            (
                "update_orchestration",
                {"round": 1, "candidate_experts": ["bagang"]},
            ),
        ):
            with self.subTest(operation=operation), self.assertRaises(ValidationError):
                SessionStateRequest.model_validate(
                    {
                        "operation": operation,
                        "session_id": "instance-1",
                        "payload": payload,
                    }
                )

    def test_non_completed_terminal_status_requires_reason(self):
        for status in (
            "partial",
            "insufficient",
            "safety_stopped",
            "failed",
            "cancelled",
        ):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                CloseSessionPayload(status=status)

    def test_all_terminal_statuses_are_supported(self):
        for status in (
            "completed",
            "partial",
            "insufficient",
            "safety_stopped",
            "failed",
            "cancelled",
        ):
            payload = CloseSessionPayload(
                status=status,
                reason=None if status == "completed" else "终止原因",
            )
            self.assertEqual(payload.status, status)


class StateMachineTests(unittest.TestCase):
    def test_question_answer_and_limit_are_server_controlled(self):
        state = make_state(limit=1)
        question = RecordQuestionPayload(stage_key="bagang", question="是否恶寒？")
        session_state.apply_mutation(
            state,
            "record_question",
            question,
            now="2026-07-17T00:01:00+00:00",
        )
        self.assertEqual(state["stages"]["bagang"]["asked_count"], 1)
        self.assertEqual(state["total_question_count"], 1)
        self.assertEqual(state["stages"]["bagang"]["questions"][0]["status"], "pending")

        answer = RecordAnswerPayload(
            stage_key="bagang",
            question_no=1,
            answer="恶寒明显",
            result={"cold_tendency": True},
        )
        session_state.apply_mutation(state, "record_answer", answer)
        self.assertEqual(state["stages"]["bagang"]["questions"][0]["status"], "answered")

        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(state, "record_question", question)
        self.assertEqual(ctx.exception.error_type, "question_limit_reached")

    def test_pending_question_blocks_stage_completion(self):
        state = make_state()
        session_state.apply_mutation(
            state,
            "record_question",
            RecordQuestionPayload(stage_key="bagang", question="是否恶寒？"),
        )
        payload = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=True,
            conclusion={
                "surface_interior": "表",
                "cold_heat": "寒",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
        )
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(state, "update_stage", payload)
        self.assertEqual(ctx.exception.error_type, "pending_question_exists")

    def test_bagang_clear_conclusion_requires_four_dimensions(self):
        state = make_state()
        incomplete = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=True,
            conclusion={"cold_heat": "热"},
        )
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(state, "update_stage", incomplete)
        self.assertEqual(ctx.exception.error_type, "incomplete_bagang_conclusion")

        complete = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=True,
            conclusion={
                "surface_interior": "里",
                "cold_heat": "热",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
        )
        session_state.apply_mutation(state, "update_stage", complete)
        self.assertTrue(state["stages"]["bagang"]["is_clear"])
        self.assertIsNone(state["current_stage"])

    def test_unclear_completion_requires_uncertainty_and_no_conclusion(self):
        state = make_state()
        invalid = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=False,
            conclusion=None,
            uncertainty=[],
        )
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(state, "update_stage", invalid)
        self.assertEqual(ctx.exception.error_type, "uncertainty_required")

    def test_only_one_stage_can_be_in_progress(self):
        state = make_state()
        payload = UpdateStagePayload(stage_key="zangfu", status="in_progress")
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(state, "update_stage", payload)
        self.assertEqual(ctx.exception.error_type, "another_stage_in_progress")

    def test_reopen_preserves_conclusion_history(self):
        state = make_state()
        completion = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=True,
            conclusion={
                "surface_interior": "表",
                "cold_heat": "寒",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
        )
        session_state.apply_mutation(state, "update_stage", completion)
        reopen = UpdateStagePayload(
            stage_key="bagang",
            status="in_progress",
            reason="新舌象与原结论冲突",
        )
        session_state.apply_mutation(state, "update_stage", reopen)
        stage = state["stages"]["bagang"]
        self.assertEqual(stage["revision"], 2)
        self.assertEqual(len(stage["conclusion_history"]), 1)
        self.assertIsNone(stage["conclusion"])
        self.assertEqual(state["current_stage"], "bagang")

    def test_close_completed_requires_terminal_stages(self):
        state = make_state()
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(
                state,
                "close_session",
                CloseSessionPayload(status="completed"),
            )
        self.assertEqual(ctx.exception.error_type, "stage_in_progress")

    def test_orchestration_persists_route_admission_review_and_result_ref(self):
        state = make_state()
        session_state.apply_mutation(
            state,
            "update_orchestration",
            UpdateOrchestrationPayload(
                round=1,
                no_progress_count=0,
                candidate_experts=["bagang", "zangfu"],
                review_request={
                    "type": "cross_expert_conflict",
                    "experts": ["bagang", "zangfu"],
                },
                expert_result_ref=ExpertResultReference(
                    result_id="result-bagang-1",
                    agent="bagang",
                    process_instance_id="process-1",
                    storage_uri="mysql://expert_result/result-bagang-1",
                ),
                route_decision=RouteDecision(
                    decision_id="route-1",
                    round=1,
                    route_code="CALL_EXPERT",
                    target_experts=["bagang"],
                    candidate_experts=["bagang", "zangfu"],
                    reason="八纲尚未明确，优先调用八纲专家",
                    evidence_refs=["patient.standardized_symptoms"],
                ),
                admission_decision=AdmissionDecision(
                    decision_id="admission-1",
                    action="COMMIT",
                    stage_key="bagang",
                    expert_result_id="result-bagang-1",
                    reason="结构、证据与当前快照一致",
                    conflicts=[],
                ),
            ),
            now="2026-07-17T00:01:00+00:00",
        )
        orchestration = state["orchestration"]
        self.assertEqual(orchestration["round"], 1)
        self.assertEqual(orchestration["candidate_experts"], ["bagang", "zangfu"])
        self.assertEqual(len(orchestration["route_history"]), 1)
        self.assertEqual(len(orchestration["admission_history"]), 1)
        self.assertEqual(len(orchestration["review_history"]), 1)
        self.assertEqual(
            orchestration["expert_result_refs"][0]["result_id"],
            "result-bagang-1",
        )
        self.assertNotIn("raw_result", orchestration["expert_result_refs"][0])

    def test_admission_rejects_unregistered_expert_result(self):
        state = make_state()
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(
                state,
                "update_orchestration",
                UpdateOrchestrationPayload(
                    admission_decision=AdmissionDecision(
                        decision_id="admission-missing",
                        action="COMMIT",
                        stage_key="bagang",
                        expert_result_id="missing-result",
                        reason="尝试提交",
                    )
                ),
            )
        self.assertEqual(ctx.exception.error_type, "expert_result_not_found")

    def test_completed_stage_can_restore_pre_commit_state(self):
        state = make_state()
        session_state.apply_mutation(
            state,
            "update_orchestration",
            UpdateOrchestrationPayload(
                expert_result_ref=ExpertResultReference(
                    result_id="result-bagang-1",
                    agent="bagang",
                )
            ),
        )
        completion = UpdateStagePayload(
            stage_key="bagang",
            status="completed",
            is_clear=True,
            conclusion={
                "surface_interior": "表",
                "cold_heat": "寒",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
            evidence=[{"symptom": "恶寒"}],
            expert_result_id="result-bagang-1",
        )
        session_state.apply_mutation(
            state,
            "update_stage",
            completion,
            now="2026-07-17T00:02:00+00:00",
        )
        self.assertEqual(state["stages"]["bagang"]["commit_no"], 1)
        self.assertEqual(len(state["stages"]["bagang"]["commit_history"]), 1)

        session_state.apply_mutation(
            state,
            "rollback_stage",
            RollbackStagePayload(
                stage_key="bagang",
                reason="主治准入复核发现证据冲突",
                expected_commit_no=1,
            ),
            now="2026-07-17T00:03:00+00:00",
        )
        stage = state["stages"]["bagang"]
        self.assertEqual(stage["status"], "in_progress")
        self.assertIsNone(stage["conclusion"])
        self.assertEqual(state["current_stage"], "bagang")
        self.assertEqual(stage["rollback_history"][0]["commit_no"], 1)
        self.assertEqual(
            stage["commit_history"][0]["rolled_back_at"],
            "2026-07-17T00:03:00+00:00",
        )

    def test_rollback_rejects_missing_checkpoint(self):
        state = make_state()
        state["stages"]["bagang"]["status"] = "completed"
        state["current_stage"] = None
        with self.assertRaises(SessionStateError) as ctx:
            session_state.apply_mutation(
                state,
                "rollback_stage",
                RollbackStagePayload(stage_key="bagang", reason="测试"),
            )
        self.assertEqual(ctx.exception.error_type, "rollback_checkpoint_not_found")

    def test_partial_close_cancels_pending_question_and_preserves_reason(self):
        state = make_state()
        session_state.apply_mutation(
            state,
            "record_question",
            RecordQuestionPayload(stage_key="bagang", question="是否恶寒？"),
        )
        session_state.apply_mutation(
            state,
            "close_session",
            CloseSessionPayload(status="partial", reason="达到最大编排轮次"),
            now="2026-07-17T00:04:00+00:00",
        )
        self.assertEqual(state["status"], "partial")
        self.assertEqual(state["stages"]["bagang"]["status"], "blocked")
        self.assertEqual(
            state["stages"]["bagang"]["questions"][0]["status"],
            "cancelled",
        )
        self.assertEqual(state["close_details"]["cancelled_question_count"], 1)
        self.assertEqual(state["close_reason"], "达到最大编排轮次")

    def test_old_snapshot_is_backfilled_with_new_sections(self):
        state = make_state()
        del state["orchestration"]
        for stage in state["stages"].values():
            del stage["commit_no"]
            del stage["commit_history"]
            del stage["rollback_history"]
        session_state._ensure_state_defaults(state)  # noqa: SLF001
        self.assertEqual(state["orchestration"]["route_history"], [])
        self.assertEqual(state["stages"]["bagang"]["commit_history"], [])


class SessionStateApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_openapi_contains_session_state_path(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/agent/service/api/session/state", paths)

    @patch("app.routers.session_state.get_settings")
    def test_missing_token_is_rejected(self, settings):
        settings.return_value = SimpleNamespace(cmeagent_state_tool_token="secret")
        response = self.client.post(
            "/agent/service/api/session/state",
            json={"operation": "get", "session_id": "instance-1"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error_type"], "unauthorized")

    @patch("app.routers.session_state.session_state_svc.manage")
    @patch("app.routers.session_state.get_settings")
    def test_unconfigured_token_disables_authentication(self, settings, manage):
        settings.return_value = SimpleNamespace(cmeagent_state_tool_token="")
        manage.return_value = {
            "state": {"session_id": "instance-1", "version": 1},
            "meta": {},
        }
        response = self.client.post(
            "/agent/service/api/session/state",
            json={"operation": "get", "session_id": "instance-1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["session_id"], "instance-1")
        manage.assert_called_once()

    @patch("app.routers.session_state.session_state_svc.manage")
    @patch("app.routers.session_state.get_settings")
    def test_dependency_error_is_sanitized(self, settings, manage):
        settings.return_value = SimpleNamespace(cmeagent_state_tool_token="secret")
        manage.side_effect = RuntimeError("database host password and patient answer")
        response = self.client.post(
            "/agent/service/api/session/state",
            headers={"X-CmeAgent-Tool-Token": "secret"},
            json={"operation": "get", "session_id": "instance-1"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("password", response.text)
        self.assertNotIn("patient answer", response.text)
        self.assertEqual(response.json()["error_type"], "dependency_unavailable")


if __name__ == "__main__":
    unittest.main()
