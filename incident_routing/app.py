import hmac
import os
import pickle
import time

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from .alerts import QUEUES, validate_alert
from .model import Router
from .storage import STORAGE_ERRORS, EventConflict, Store


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8_192
    app.logger.setLevel("INFO")

    intake_token = os.environ["INCIDENT_INTAKE_TOKEN"].encode()
    operator_token = os.environ["INCIDENT_OPERATOR_TOKEN"].encode()
    if min(len(intake_token), len(operator_token)) < 24 or intake_token == operator_token:
        raise ValueError("Configure two distinct credentials of at least 24 bytes.")

    store = Store(os.environ["INCIDENT_PG_DSN"], os.environ["INCIDENT_MONGO_URI"],
                  os.environ.get("INCIDENT_MONGO_DB", "incident_routing"))
    artifact = os.environ["INCIDENT_MODEL"]
    try:
        router = Router(artifact)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, EOFError, pickle.UnpicklingError):
        router = None
        app.logger.warning("incident_model_unavailable")

    def route(alert):
        if router is not None:
            try:
                return router.predict(alert)
            except (RuntimeError, ValueError, IndexError):
                app.logger.error("incident_inference_failed")
        return {"recommendation": None, "confidence": None, "model_version": None,
                "routing_reason": "model_unavailable"}

    @app.before_request
    def start_request():
        g.started = time.perf_counter()
        token = {
            "ingest": intake_token,
            "queue": operator_token,
            "override": operator_token,
        }.get(request.endpoint)
        if token is not None:
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer ") or not hmac.compare_digest(header[7:].encode(), token):
                return jsonify(error="A valid credential is required."), 401

    @app.after_request
    def finish_request(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            app.logger.info("request endpoint=%s status=%s duration_ms=%.2f pid=%s",
                            request.endpoint, response.status_code,
                            (time.perf_counter() - g.started) * 1_000, os.getpid())
        return response

    @app.errorhandler(BadRequest)
    def malformed_body(_error):
        return jsonify(error="Malformed JSON."), 400

    @app.errorhandler(RequestEntityTooLarge)
    def large_body(_error):
        return jsonify(error="Request body exceeds 8 KiB."), 413

    @app.errorhandler(STORAGE_ERRORS[0])
    @app.errorhandler(STORAGE_ERRORS[1])
    def storage_failure(error):
        app.logger.error("incident_storage_unavailable error=%s", type(error).__name__)
        return jsonify(error="Storage unavailable. Retry with the same event ID."), 503

    @app.get("/")
    def home():
        return app.send_static_file("index.html")

    @app.get("/live")
    def live():
        return jsonify(status="alive")

    @app.get("/ready")
    def ready():
        store.ping()
        return jsonify(status="ready", inference="available" if router else "manual_review")

    @app.post("/api/alerts")
    def ingest():
        if not request.is_json:
            return jsonify(error="Use application/json."), 415
        try:
            alert = validate_alert(request.get_json())
        except ValueError as error:
            return jsonify(error=str(error)), 422
        try:
            incident, created = store.ingest(alert, route)
        except EventConflict:
            return jsonify(error="This event ID is already in use for another payload."), 409
        return jsonify(incident), 201 if created else 200

    @app.get("/api/incidents")
    def queue():
        selected = request.args.get("queue")
        if selected is not None and selected not in (*QUEUES, "manual_review"):
            return jsonify(error="Unknown queue."), 422
        return jsonify(incidents=store.list_incidents(selected))

    @app.put("/api/incidents/<event_id>/queue")
    def override(event_id):
        if not request.is_json:
            return jsonify(error="Use application/json."), 415
        body = request.get_json()
        if not isinstance(body, dict) or body.keys() != {"queue"} or body["queue"] not in QUEUES:
            return jsonify(error="Select a valid queue."), 422
        incident = store.change_queue(event_id, body["queue"])
        if incident is None:
            return jsonify(error="Incident not found."), 404
        return jsonify(incident)

    @app.cli.command("migrate")
    def migrate():
        store.migrate()

    return app
