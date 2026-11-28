"""Send concurrent synthetic alert requests to a running local service."""

import argparse
import json
import os
import platform
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

from .fixtures import dataset


def run(url, output_directory):
    endpoint = urlsplit(url)
    if endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("The benchmark requires a local HTTP endpoint.")
    token = os.environ["INCIDENT_INTAKE_TOKEN"]
    run_id = uuid.uuid4().hex[:12]
    rows = [alert for alert, _ in dataset("test")]
    concurrency, count = 10, 250

    def submit(index):
        alert = {**rows[index], "event_id": f"bench-{run_id}-{index}"}
        payload = json.dumps(alert).encode()
        started = time.perf_counter()
        connection = HTTPConnection(endpoint.hostname, endpoint.port, timeout=10)
        try:
            connection.request("POST", "/api/alerts", body=payload, headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            })
            response = connection.getresponse()
            response.read()
            status = response.status
        except OSError:
            status = 0
        finally:
            connection.close()
        return (time.perf_counter() - started) * 1_000, status

    for index in range(count, count + 12):
        if submit(index)[1] != 201:
            raise SystemExit("Alert warm-up failed. Check readiness and local service logs.")
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as queue:
        results = list(queue.map(submit, range(count)))
    elapsed = time.perf_counter() - started
    latencies = [latency for latency, _ in results]
    failures = sum(status != 201 for _, status in results)
    report = {
        "run": run_id,
        "machine": f"{platform.system()} {platform.machine()}",
        "requests": count,
        "concurrency": concurrency,
        "p50_ms": round(statistics.median(latencies), 2),
        "p95_ms": round(statistics.quantiles(latencies, n=100, method="inclusive")[94], 2),
        "requests_per_second": round(count / elapsed, 2),
        "failures": failures,
        "error_rate": round(failures / count, 4),
    }
    encoded = json.dumps(report, indent=2) + "\n"
    (output_directory / f"benchmark-{run_id}.json").write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.url, args.output_directory))
