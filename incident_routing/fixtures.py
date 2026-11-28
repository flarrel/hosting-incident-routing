"""Independent synthetic scenarios, grouped by signature to prevent split leakage."""

import random

from .alerts import validate_alert

# Ranges give each family a distinct mix of weak and strong signals.
_SCENARIOS = {
    "train": [
        ("origin_outage", "availability", (.25, .80), (1600, 3000), (25, 70), (20, 70), (20, 180)),
        ("timeouts", "availability", (.10, .35), (2100, 3900), (25, 78), (20, 72), (18, 180)),
        ("compute_saturation", "capacity", (.01, .30), (700, 2200), (86, 100), (30, 75), (20, 180)),
        ("storage_filling", "capacity", (.01, .19), (350, 1650), (30, 80), (88, 100), (20, 180)),
        ("near_expiry", "certificates", (0, .12), (200, 1300), (20, 76), (25, 79), (0, 12)),
        ("expired_certificate", "certificates", (.20, .64), (200, 1800), (20, 80), (25, 80), (-12, -1)),
    ],
    "validation": [
        ("upstream_errors", "availability", (.15, .45), (900, 2450), (30, 83), (30, 85), (16, 120)),
        ("cache_pressure", "capacity", (.03, .25), (950, 2300), (81, 99), (68, 94), (15, 120)),
        ("renewal_delayed", "certificates", (.01, .20), (320, 1750), (24, 85), (30, 85), (-3, 15)),
    ],
    "test": [
        ("intermittent_gateway", "availability", (.10, .41), (1300, 3200), (34, 88), (35, 88), (14, 120)),
        ("traffic_spike", "capacity", (.08, .34), (1250, 2800), (80, 100), (45, 91), (11, 120)),
        ("edge_certificate", "certificates", (.06, .37), (400, 1900), (33, 89), (31, 89), (-5, 16)),
    ],
}
_SPLIT_SEEDS = {"train": 180, "validation": 760, "test": 921}


def dataset(split, count_per_family=120):
    rng = random.Random(_SPLIT_SEEDS[split])
    rows = []
    for family, label, failures, latency, cpu, disk, cert in _SCENARIOS[split]:
        for index in range(count_per_family):
            alert = validate_alert({
                "event_id": f"{family}-{index}",
                "service": f"edge-{rng.randint(1, 8)}",
                "failure_rate": rng.uniform(*failures),
                "latency_ms": rng.uniform(*latency),
                "cpu_percent": rng.uniform(*cpu),
                "disk_percent": rng.uniform(*disk),
                "certificate_days_left": rng.uniform(*cert),
            })
            rows.append((alert, label))
    rng.shuffle(rows)
    return rows
