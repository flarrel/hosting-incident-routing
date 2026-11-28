import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg

from incident_routing.alerts import features, validate_alert
from incident_routing.app import create_app
from incident_routing.fixtures import dataset
from incident_routing.storage import Store
from incident_routing.train import evaluate, predictions
from incident_routing.model import Router


def authorization(token_name):
    return {"Authorization": "Bearer " + os.environ[token_name]}


def sample():
    return {
        "event_id": "check-" + uuid.uuid4().hex,
        "service": "edge-check",
        "failure_rate": 0.55,
        "latency_ms": 2800,
        "cpu_percent": 55,
        "disk_percent": 60,
        "certificate_days_left": 120,
    }


class ModelChecks(unittest.TestCase):
    def test_fixture_groups_are_disjoint(self):
        splits = [
            {row["event_id"].rsplit("-", 1)[0] for row, _ in dataset(split)}
            for split in ("train", "validation", "test")
        ]
        self.assertTrue(splits[0].isdisjoint(splits[1] | splits[2]))
        self.assertTrue(splits[1].isdisjoint(splits[2]))

    def test_offline_and_served_preprocessing_agree(self):
        router = Router(os.environ["INCIDENT_MODEL"])
        rows = dataset("test")
        scored = predictions(router.model, rows)
        expected = evaluate(rows, scored, router.threshold)
        for (alert, _), (score, label) in zip(rows, scored, strict=True):
            result = router.predict(validate_alert(alert))
            self.assertEqual(result["recommendation"], label if score >= router.threshold else None)
            self.assertAlmostEqual(result["confidence"], score, places=4)
        self.assertEqual(expected["cases"], 360)
        self.assertEqual(features(sample()), (0.55, 0.7, 0.55, 0.6, 1.0))


class IncidentChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.store = Store(os.environ["INCIDENT_PG_DSN"], os.environ["INCIDENT_MONGO_URI"],
                          os.environ["INCIDENT_MONGO_DB"])
        cls.store.migrate()

    def setUp(self):
        self.client = self.app.test_client()
        self.intake = authorization("INCIDENT_INTAKE_TOKEN")
        self.operator = authorization("INCIDENT_OPERATOR_TOKEN")

    def submit(self, alert):
        return self.client.post("/api/alerts", json=alert, headers=self.intake)

    def test_ingest_review_and_override(self):
        alert = sample()
        self.assertEqual(self.client.get("/ready").get_json()["inference"], "available")
        result = self.submit(alert)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.get_json()["recommendation"], "availability")
        self.assertTrue(result.get_json()["model_version"])
        event_id = alert["event_id"]
        self.assertEqual(self.store.raw.find_one({"_id": event_id})["payload"], alert)
        url = f"/api/incidents/{event_id}/queue"
        for _ in range(2):
            updated = self.client.put(url, json={"queue": "capacity"}, headers=self.operator)
            self.assertEqual(updated.get_json()["operator_queue"], "capacity")
        listing = self.client.get("/api/incidents?queue=capacity", headers=self.operator)
        self.assertIn(event_id, {row["event_id"] for row in listing.get_json()["incidents"]})
        with self.store.connect() as conn:
            changes = conn.execute("SELECT previous_queue, new_queue FROM routing_changes WHERE event_id = %s",
                                   (event_id,)).fetchall()
        self.assertEqual(changes, [{"previous_queue": "availability", "new_queue": "capacity"}])
        self.assertEqual(self.submit(alert).status_code, 200)
        self.assertEqual(self.submit({**alert, "latency_ms": 1000}).status_code, 409)

    def test_scoped_credentials_and_payload_validation(self):
        self.assertEqual(self.client.post("/api/alerts", json=sample(), headers=self.operator).status_code, 401)
        self.assertEqual(self.client.get("/api/incidents", headers=self.intake).status_code, 401)
        self.assertEqual(self.submit({**sample(), "disk_percent": True}).status_code, 422)
        self.assertEqual(self.submit({**sample(), "schema_version": 2}).status_code, 422)
        self.assertEqual(self.submit({**sample(), "latency_ms": 10 ** 300}).status_code, 422)
        self.assertEqual(self.client.post("/api/alerts", data="{broken", content_type="application/json",
                                          headers=self.intake).status_code, 400)
        self.assertEqual(self.client.post("/api/alerts", data=" " * 9000, content_type="application/json",
                                          headers=self.intake).status_code, 413)
        self.assertEqual(self.client.get("/api/incidents", headers=self.operator).headers["Cache-Control"], "no-store")

    def test_dependency_failure_can_be_retried(self):
        alert = sample()
        with patch.object(Store, "connect", side_effect=psycopg.OperationalError("injected failure")):
            self.assertEqual(self.submit(alert).status_code, 503)
        self.assertIsNotNone(self.store.raw.find_one({"_id": alert["event_id"]}))
        self.assertEqual(self.submit(alert).status_code, 201)
        self.assertEqual(self.submit(alert).status_code, 200)
        self.assertEqual(self.store.raw.count_documents({"_id": alert["event_id"]}), 1)

    def test_concurrent_duplicate_requests_keep_one_incident(self):
        alert = sample()

        def submit_duplicate(_):
            with self.app.test_client() as client:
                return client.post("/api/alerts", json=alert, headers=self.intake).status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(submit_duplicate, range(8)))
        self.assertEqual(sorted(statuses), [200] * 7 + [201])
        self.assertEqual(self.store.raw.count_documents({"_id": alert["event_id"]}), 1)

    def test_missing_corrupt_and_failed_inference_keep_incidents_reviewable(self):
        with TemporaryDirectory(dir=Path(os.environ["INCIDENT_MODEL"]).parent) as directory:
            corrupt_artifact = Path(directory, "corrupt.pt")
            corrupt_artifact.write_bytes(b"invalid artifact")
            with patch.dict(os.environ, {"INCIDENT_MODEL": str(corrupt_artifact)}):
                fallback = create_app().test_client()
            self.assertEqual(fallback.get("/ready").get_json()["inference"], "manual_review")
            self.assertEqual(fallback.post("/api/alerts", json=sample(), headers=self.intake)
                             .get_json()["routing_reason"], "model_unavailable")
            with patch.dict(os.environ, {"INCIDENT_MODEL": str(corrupt_artifact.with_suffix(".absent"))}):
                fallback = create_app().test_client()
            self.assertIsNone(fallback.post("/api/alerts", json=sample(), headers=self.intake)
                              .get_json()["recommendation"])
        with patch.object(Router, "predict", side_effect=RuntimeError("injected inference failure")):
            routed = self.submit(sample())
        self.assertEqual(routed.status_code, 201)
        self.assertEqual(routed.get_json()["routing_reason"], "model_unavailable")
        self.assertIsNone(routed.get_json()["recommendation"])
