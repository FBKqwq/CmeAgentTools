from __future__ import annotations

import os
import unittest
import uuid

from fastapi.testclient import TestClient

from app import db
from app.config import get_settings
from app.main import app
from app.schemas.session_state import ALL_STAGE_KEYS


@unittest.skipUnless(
    os.getenv("CMEAGENT_RUN_STATE_DB_TESTS") == "1",
    "set CMEAGENT_RUN_STATE_DB_TESTS=1 to run live session state tests",
)
class LiveSessionStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session_id = f"state-test-{uuid.uuid4().hex}"
        cls.token = get_settings().cmeagent_state_tool_token
        cls.client = TestClient(app)
        cls.headers = (
            {"X-CmeAgent-Tool-Token": cls.token}
            if cls.token
            else {}
        )

    @classmethod
    def tearDownClass(cls):
        db.execute(
            "DELETE FROM agent_session_state_event WHERE session_id = %s",
            (cls.session_id,),
        )
        db.execute(
            "DELETE FROM agent_session_state WHERE session_id = %s",
            (cls.session_id,),
        )

    def call(self, payload: dict, expected_status: int = 200) -> dict:
        response = self.client.post(
            "/agent/service/api/session/state",
            headers=self.headers,
            json=payload,
        )
        self.assertEqual(response.status_code, expected_status, response.text)
        return response.json()

    def test_full_persistent_lifecycle(self):
        initialize = {
            "operation": "initialize",
            "session_id": self.session_id,
            "request_id": "init-1",
            "payload": {
                "patient": {
                    "patient_id": 900001,
                    "records_id": 900002,
                    "chief_complaint": "反复发热伴口苦",
                    "age": 30,
                    "gender": "女",
                    "standardized_symptoms": ["发热", "口苦"],
                    "tongue": {"color": "红"},
                    "pulse": {"quality": "数"},
                },
                "stages": [
                    {"stage_key": stage_key, "question_limit": 2}
                    for stage_key in ALL_STAGE_KEYS
                ],
            },
        }
        body = self.call(initialize)
        self.assertEqual(body["data"]["version"], 1)
        self.assertEqual(body["data"]["current_stage"], "bagang")
        self.assertFalse(body["meta"]["already_initialized"])

        duplicate = self.call(initialize)
        self.assertEqual(duplicate["data"]["version"], 1)
        self.assertTrue(duplicate["meta"]["already_initialized"])

        question_call = {
            "operation": "record_question",
            "session_id": self.session_id,
            "request_id": "question-1",
            "expected_version": 1,
            "payload": {"stage_key": "bagang", "question": "是否恶寒？"},
        }
        question = self.call(question_call)
        self.assertEqual(question["data"]["version"], 2)
        self.assertEqual(question["data"]["total_question_count"], 1)
        self.assertEqual(
            question["data"]["stages"]["bagang"]["questions"][0]["question_no"],
            1,
        )

        replay = self.call(question_call)
        self.assertTrue(replay["meta"]["replayed"])
        self.assertEqual(replay["data"]["total_question_count"], 1)

        conflict = self.call(
            {
                "operation": "update_patient",
                "session_id": self.session_id,
                "request_id": "stale-update",
                "expected_version": 1,
                "payload": {"patient_patch": {"age": 31}},
            },
            expected_status=409,
        )
        self.assertEqual(conflict["error_type"], "version_conflict")
        self.assertEqual(conflict["meta"]["current_version"], 2)

        answer = self.call(
            {
                "operation": "record_answer",
                "session_id": self.session_id,
                "request_id": "answer-1",
                "expected_version": 2,
                "payload": {
                    "stage_key": "bagang",
                    "question_no": 1,
                    "answer": "恶寒不明显",
                    "result": {"cold_evidence": "weak"},
                },
            }
        )
        self.assertEqual(answer["data"]["version"], 3)

        patient_update = self.call(
            {
                "operation": "update_patient",
                "session_id": self.session_id,
                "request_id": "patient-update-1",
                "expected_version": 3,
                "payload": {"patient_patch": {"age": 31, "chief_complaint": None}},
            }
        )
        self.assertEqual(patient_update["data"]["version"], 4)
        self.assertEqual(patient_update["data"]["patient"]["age"], 31)
        self.assertIsNone(patient_update["data"]["patient"]["chief_complaint"])

        orchestration_update = self.call(
            {
                "operation": "update_orchestration",
                "session_id": self.session_id,
                "request_id": "route-and-admit-bagang",
                "expected_version": 4,
                "payload": {
                    "round": 1,
                    "no_progress_count": 0,
                    "candidate_experts": ["bagang"],
                    "expert_result_ref": {
                        "result_id": "result-bagang-1",
                        "agent": "bagang",
                        "process_instance_id": self.session_id,
                        "storage_uri": "mysql://expert_result/result-bagang-1",
                    },
                    "route_decision": {
                        "decision_id": "route-bagang-1",
                        "round": 1,
                        "route_code": "CALL_EXPERT",
                        "target_experts": ["bagang"],
                        "candidate_experts": ["bagang"],
                        "reason": "八纲为全局约束，优先完成",
                    },
                    "admission_decision": {
                        "decision_id": "admit-bagang-1",
                        "action": "COMMIT",
                        "stage_key": "bagang",
                        "expert_result_id": "result-bagang-1",
                        "reason": "专家结果通过结构和证据验收",
                    },
                },
            }
        )
        self.assertEqual(orchestration_update["data"]["version"], 5)
        self.assertEqual(
            len(orchestration_update["data"]["orchestration"]["route_history"]),
            1,
        )

        completion_payload = {
            "stage_key": "bagang",
            "status": "completed",
            "is_clear": True,
            "conclusion": {
                "surface_interior": "里",
                "cold_heat": "热",
                "deficiency_excess": "实",
                "yin_yang": "阳",
            },
            "evidence": [{"symptom": "发热"}, {"pulse": "数"}],
            "expert_result_id": "result-bagang-1",
        }
        completed = self.call(
            {
                "operation": "update_stage",
                "session_id": self.session_id,
                "request_id": "complete-bagang",
                "expected_version": 5,
                "payload": completion_payload,
            }
        )
        self.assertEqual(completed["data"]["version"], 6)
        self.assertIsNone(completed["data"]["current_stage"])

        rolled_back = self.call(
            {
                "operation": "rollback_stage",
                "session_id": self.session_id,
                "request_id": "rollback-bagang-1",
                "expected_version": 6,
                "payload": {
                    "stage_key": "bagang",
                    "reason": "集成测试验证真实状态恢复",
                    "expected_commit_no": 1,
                },
            }
        )
        self.assertEqual(rolled_back["data"]["version"], 7)
        self.assertEqual(
            rolled_back["data"]["stages"]["bagang"]["status"],
            "in_progress",
        )
        self.assertIsNone(rolled_back["data"]["stages"]["bagang"]["conclusion"])

        recommitted = self.call(
            {
                "operation": "update_stage",
                "session_id": self.session_id,
                "request_id": "complete-bagang-again",
                "expected_version": 7,
                "payload": completion_payload,
            }
        )
        self.assertEqual(recommitted["data"]["version"], 8)
        self.assertEqual(
            recommitted["data"]["stages"]["bagang"]["commit_no"],
            2,
        )

        read_back = self.call({"operation": "get", "session_id": self.session_id})
        self.assertEqual(read_back["data"]["version"], 8)
        self.assertEqual(
            read_back["data"]["stages"]["bagang"]["conclusion"]["cold_heat"],
            "热",
        )
        self.assertEqual(
            read_back["data"]["stages"]["bagang"]["questions"][0]["answer"],
            "恶寒不明显",
        )
        self.assertEqual(
            read_back["data"]["orchestration"]["expert_result_refs"][0]["result_id"],
            "result-bagang-1",
        )
        self.assertEqual(
            len(read_back["data"]["stages"]["bagang"]["rollback_history"]),
            1,
        )

        version = 8
        for stage_key in ALL_STAGE_KEYS[1:]:
            skipped = self.call(
                {
                    "operation": "update_stage",
                    "session_id": self.session_id,
                    "request_id": f"skip-{stage_key}",
                    "expected_version": version,
                    "payload": {
                        "stage_key": stage_key,
                        "status": "skipped",
                        "reason": "本次条件路由不适用",
                    },
                }
            )
            version = skipped["data"]["version"]

        closed = self.call(
            {
                "operation": "close_session",
                "session_id": self.session_id,
                "request_id": "close-1",
                "expected_version": version,
                "payload": {"status": "completed"},
            }
        )
        self.assertEqual(closed["data"]["status"], "completed")
        self.assertIsNotNone(closed["data"]["closed_at"])

        closed_update = self.call(
            {
                "operation": "update_patient",
                "session_id": self.session_id,
                "request_id": "closed-update",
                "expected_version": closed["data"]["version"],
                "payload": {"patient_patch": {"age": 31}},
            },
            expected_status=409,
        )
        self.assertEqual(closed_update["error_type"], "session_closed")

        events = db.query_list_readonly(
            "SELECT operation, stage_key, question_no, change_keys, state_version "
            "FROM agent_session_state_event WHERE session_id = %s "
            "ORDER BY event_id LIMIT 100",
            (self.session_id,),
        )
        self.assertGreaterEqual(len(events), 12)
        self.assertNotIn("恶寒不明显", str(events))
        self.assertNotIn("反复发热伴口苦", str(events))


if __name__ == "__main__":
    unittest.main()
