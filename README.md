# Hosting Incident Routing

A console for reviewing monitoring alerts from a managed hosting environment. It recommends an availability, capacity, or certificate queue, and asks an operator to route alerts when the model is uncertain or unavailable. Operators can override a recommendation and retain a history of their changes.

## Run locally

The included bootstrap uses Python 3.12 and the macOS command-line build tools on Apple Silicon. It installs the dependencies and data stores in a sibling runtime directory. PostgreSQL, MongoDB, and the web console listen on loopback.

```sh
scripts/bootstrap-macos
scripts/local train
scripts/local start-db
scripts/local serve
```

In another terminal, run `scripts/local tokens`. Open [the console](http://127.0.0.1:5088), enter the operator token, and submit a sample alert using the intake token. Choose a different route and save it. Filter the queue to confirm the change persisted. Stop the web service with Ctrl+C and stop the databases with `scripts/local stop-db`.

## How alerts are stored and routed

Flask validates each alert and stores its original measurements in MongoDB. A CPU PyTorch model scores the alert. PostgreSQL stores the recommendation, model version, and operator changes. Monitoring clients should retry transient errors with the same event ID. Retries repair partial writes and return the original decision. Reusing an ID for a different payload returns a conflict.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/alerts` | Ingest a JSON alert using the intake token |
| `GET /api/incidents` | Read the 100 most recent incidents, optionally filtered by queue, using the operator token |
| `PUT /api/incidents/{event_id}/queue` | Save an operator override |
| `GET /live` and `GET /ready` | Check process liveness and database readiness |

An alert has an `event_id`, `service`, `failure_rate` from 0 to 1, `latency_ms`, `cpu_percent`, `disk_percent`, and `certificate_days_left`. Tokens are sent in the `Authorization: Bearer …` header. Request logs include the endpoint name, status, elapsed time, and process ID.

## Evaluation

The fixture generator creates separate scenario families for training, validation, and testing. Validation chooses a score threshold using an explicit cost of five for an incorrect assignment and one for manual review. The selected threshold was 0.85. The held-out split contains 360 synthetic cases.

- The rule baseline achieved **0.815 macro-F1** with 68 incorrect assignments.
- The model routing every alert achieved **0.882 macro-F1** with 42 incorrect assignments.
- The chosen review policy made **296 automatic assignments**, sent **64** to manual review, and made **21** incorrect automatic assignments. Availability and capacity produced most of the remaining confusion.

These figures measure behavior on designed fixtures. Model scores are not calibrated probabilities, and the cost ratio is a policy assumption. Run `scripts/local train` to reproduce the full confusion matrices. Run `scripts/local check` to exercise the workflow and failure cases against the local databases.

The local load check used 250 alert submissions at concurrency 10 on Apple Silicon. One worker with four threads served **361 requests/s** at **32.39 ms p95**. Two workers with four threads each served **509 requests/s** at **28.98 ms p95**. Both runs had zero errors and used the same databases and alert set. Run `scripts/local benchmark` against each worker setting to repeat. Machine load and storage latency affect these measurements.

## Deploy with external databases

The Dockerfile packages the web service and trains the synthetic model during image build. Use an authenticated PostgreSQL connection string as `INCIDENT_PG_DSN`, an authenticated MongoDB URL as `INCIDENT_MONGO_URI`, and distinct random values for `INCIDENT_INTAKE_TOKEN` and `INCIDENT_OPERATOR_TOKEN`. Set `INCIDENT_MONGO_DB` if the default database name differs.

Run `python -m flask --app incident_routing.app migrate` once with the target environment before starting the service. The image listens on `PORT` when provided and supports `INCIDENT_WORKERS` and `INCIDENT_THREADS`. Terminate HTTPS at the hosting ingress and use `/ready` for service health checks. When both databases are healthy and the model is unavailable, `/ready` reports that routing has degraded to manual review.

### Cloud verification

The service was deployed to a temporary Linux VM with PostgreSQL and MongoDB bound to loopback. HTTPS readiness and the unauthenticated incident API response were verified from outside the VM. All seven integration checks passed on the VM.

A load run sent 250 synthetic alerts at concurrency 10 per worker setting. One worker handled **129 requests/s** at **107.40 ms p95**. After adding a second Gunicorn worker and allowing it to warm up, the service handled **146 requests/s** at **103.27 ms p95**. Both runs had zero errors. Request logs showed both worker processes serving intake traffic. A run immediately after adding the worker reached **94 requests/s**, so warm-up affected the result. This measured a manual worker increase on one VM.
