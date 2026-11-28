from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

STORAGE_ERRORS = (psycopg.Error, PyMongoError)


class EventConflict(Exception):
    pass


class Store:
    def __init__(self, pg_dsn, mongo_uri, mongo_db):
        self.pg_dsn = pg_dsn
        self.mongo = MongoClient(mongo_uri, timeoutMS=1_500, connect=False)
        self.raw = self.mongo[mongo_db]["alerts"]

    def connect(self):
        return psycopg.connect(
            self.pg_dsn, row_factory=dict_row, connect_timeout=2,
            options="-c statement_timeout=2000",
        )

    def migrate(self):
        with self.connect() as conn:
            conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    def ping(self):
        with self.connect() as conn:
            conn.execute("SELECT 1")
        self.mongo.admin.command("ping")

    def ingest(self, alert, route):
        event_id = alert["event_id"]
        try:
            self.raw.update_one({"_id": event_id}, {"$setOnInsert": {"payload": alert}}, upsert=True)
        except DuplicateKeyError:
            # A concurrent upsert can win the same ID. Compare the winning document below.
            pass
        raw = self.raw.find_one({"_id": event_id}, {"payload": 1})
        if raw is None:
            raise PyMongoError("Raw alert unavailable after upsert.")
        if raw["payload"] != alert:
            raise EventConflict(event_id)
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM incidents WHERE event_id = %s", (event_id,)).fetchone()
            if existing:
                return existing, False
            result = route(alert)
            inserted = conn.execute(
                """
                INSERT INTO incidents (event_id, service, recommendation, confidence, model_version, routing_reason)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING *
                """,
                (event_id, alert["service"], result["recommendation"], result["confidence"],
                 result["model_version"], result["routing_reason"]),
            ).fetchone()
            if inserted is not None:
                return inserted, True
            return conn.execute("SELECT * FROM incidents WHERE event_id = %s", (event_id,)).fetchone(), False

    def list_incidents(self, queue):
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT * FROM incidents
                WHERE %s::text IS NULL OR coalesce(operator_queue, recommendation, 'manual_review') = %s
                ORDER BY created_at DESC, event_id DESC LIMIT 100
                """,
                (queue, queue),
            ).fetchall()

    def change_queue(self, event_id, queue):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM incidents WHERE event_id = %s FOR UPDATE", (event_id,),
            ).fetchone()
            if row is None or row["operator_queue"] == queue:
                return row
            updated = conn.execute(
                """
                UPDATE incidents SET operator_queue = %s, updated_at = now()
                WHERE event_id = %s RETURNING *
                """,
                (queue, event_id),
            ).fetchone()
            conn.execute(
                "INSERT INTO routing_changes (event_id, previous_queue, new_queue) VALUES (%s, %s, %s)",
                (event_id, row["operator_queue"] or row["recommendation"], queue),
            )
            return updated
