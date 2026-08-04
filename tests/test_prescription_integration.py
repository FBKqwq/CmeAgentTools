from __future__ import annotations

import os
import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services import prescription_graph


@unittest.skipUnless(
    os.getenv("CMEAGENT_RUN_NEO4J_TESTS") == "1",
    "set CMEAGENT_RUN_NEO4J_TESTS=1 to run live Neo4j read-only tests",
)
class LivePrescriptionGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_health_and_fixed_graph_path(self):
        response = self.client.get("/agent/service/api/knowledge/prescription/health")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["code"], 0)

        catalog = prescription_graph.load_syndrome_catalog()
        self.assertGreater(len(catalog), 0)

    def test_formula_detail_is_complete_for_a_reachable_formula(self):
        from app import neo4j_db

        syndrome = neo4j_db.query_readonly(
            """
            MATCH (syndrome:`证候`)-[:`求因明机`]->(:`病机`)
                  -[:`明机立法`]->(:`治法`)
                  -[:`立法组方`]->(:`方剂`)
            RETURN syndrome.name AS name
            LIMIT 1
            """
        )[0]["name"]
        paths = prescription_graph.load_formula_paths([syndrome])
        self.assertGreater(len(paths), 0)
        detail = prescription_graph.load_formula_detail(paths[0]["formula_code"])
        self.assertIsNotNone(detail)
        self.assertTrue(detail["medicines"])
        self.assertTrue(detail["sources"])
        self.assertTrue(
            all(
                item["name"]
                and item["dosage_grams"] is not None
                and item["role"]
                for item in detail["medicines"]
            )
        )


if __name__ == "__main__":
    unittest.main()
