import math
import re

QUEUES = ("availability", "capacity", "certificates")
_FIELDS = {
    "failure_rate": (0, 1),
    "latency_ms": (0, 60_000),
    "cpu_percent": (0, 100),
    "disk_percent": (0, 100),
    "certificate_days_left": (-365, 825),
}
_EVENT_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}")


def validate_alert(body):
    if not isinstance(body, dict) or body.keys() != {"event_id", "service", *_FIELDS}:
        raise ValueError("Expected event_id, service, and the five monitoring measurements.")
    event_id, service = body["event_id"], body["service"]
    if not isinstance(event_id, str) or not _EVENT_ID.fullmatch(event_id):
        raise ValueError("Invalid event_id.")
    if not isinstance(service, str) or not _EVENT_ID.fullmatch(service):
        raise ValueError("Invalid service identifier.")
    alert = {"event_id": event_id, "service": service}
    for name, (minimum, maximum) in _FIELDS.items():
        value = body[name]
        if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number from {minimum} to {maximum}.")
        alert[name] = float(value)
    return alert


def features(alert):
    return (
        alert["failure_rate"],
        min(alert["latency_ms"], 4_000) / 4_000,
        alert["cpu_percent"] / 100,
        alert["disk_percent"] / 100,
        max(-30, min(90, alert["certificate_days_left"])) / 90,
    )


def baseline(alert):
    if alert["certificate_days_left"] <= 7:
        return "certificates"
    if max(alert["cpu_percent"], alert["disk_percent"]) >= 85:
        return "capacity"
    return "availability"
