from __future__ import annotations

import os
import unittest

from app import neo4j_db
from app.services import diagnosis_graph


@unittest.skipUnless(
    os.getenv("CMEAGENT_RUN_NEO4J_TESTS") == "1",
    "set CMEAGENT_RUN_NEO4J_TESTS=1 to run live Neo4j read-only tests",
)
class LiveDiagnosisGraphTests(unittest.TestCase):
    def test_fixed_patient_symptom_bridge_and_pair_recheck(self):
        neo4j_db.verify_connectivity()
        symptom_rows = neo4j_db.query_readonly(
            """
            MATCH (disease:`疾病`)-[:`包含症状`]->(symptom:`症状`)
                  -[:`四诊审证`]->(syndrome:`证候`)
            RETURN DISTINCT symptom.name AS name
            ORDER BY name
            LIMIT 5
            """
        )
        symptom_names = [
            str(item.get("name") or "").strip()
            for item in symptom_rows
            if str(item.get("name") or "").strip()
        ]
        self.assertTrue(symptom_names)

        candidates = diagnosis_graph.load_bridge_candidates(
            symptom_names,
            limit=20,
        )
        self.assertTrue(candidates)
        first = candidates[0]
        self.assertTrue(first.get("diagnosis_element_id"))
        self.assertTrue(first.get("diagnosis_name"))
        self.assertTrue(first.get("syndrome_element_id"))
        self.assertTrue(first.get("syndrome_name"))
        matched_names = {
            item.get("name")
            for item in first.get("matched_symptoms") or []
            if isinstance(item, dict)
        }
        self.assertTrue(matched_names.intersection(symptom_names))

        verified = diagnosis_graph.verify_diagnosis_pair(
            diagnosis_element_id=str(first["diagnosis_element_id"]),
            diagnosis_name=str(first["diagnosis_name"]),
            syndrome_element_id=str(first["syndrome_element_id"]),
            syndrome_name=str(first["syndrome_name"]),
            symptom_names=symptom_names,
        )
        self.assertIsNotNone(verified)
        self.assertEqual(
            verified["diagnosis_element_id"],
            first["diagnosis_element_id"],
        )
        self.assertEqual(
            verified["syndrome_element_id"],
            first["syndrome_element_id"],
        )


if __name__ == "__main__":
    unittest.main()

