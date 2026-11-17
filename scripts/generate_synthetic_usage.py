#!/usr/bin/env python3
"""Generate deterministic synthetic 7-day usage and matching workload requests.

The output has the same shape as live data collected by
scripts/collect_usage_7d.py, so the rightsizing report can be exercised
offline. Every generated file is marked SYNTHETIC.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SEED = 20261117
START = datetime(2026, 11, 10, 0, 0, tzinfo=timezone.utc)
HOURS = 168
STEP_SECONDS = 3600

# request_cpu=None means the workload has no requests at all (an unpriced row).
WORKLOADS: list[dict[str, Any]] = [
    {"namespace": "checkout", "workload": "checkout-api", "kind": "Deployment", "container": "api",
     "team": "checkout", "request_cpu": "1000m", "request_mem": "1Gi", "pattern": "steady",
     "cpu_base": 0.28, "mem_base": 420, "replicas": 6},
    {"namespace": "checkout", "workload": "checkout-worker", "kind": "Deployment", "container": "worker",
     "team": "checkout", "request_cpu": "500m", "request_mem": "512Mi", "pattern": "diurnal",
     "cpu_base": 0.22, "mem_base": 260, "replicas": 3},
    {"namespace": "payments", "workload": "payments-api", "kind": "Deployment", "container": "api",
     "team": "payments", "request_cpu": "2000m", "request_mem": "2Gi", "pattern": "steady",
     "cpu_base": 0.90, "mem_base": 1250, "replicas": 4},
    {"namespace": "payments", "workload": "payments-api", "kind": "Deployment", "container": "sidecar",
     "team": "payments", "request_cpu": "100m", "request_mem": "128Mi", "pattern": "steady",
     "cpu_base": 0.18, "mem_base": 190, "replicas": 4},
    {"namespace": "payments", "workload": "payments-ledger", "kind": "StatefulSet", "container": "ledger",
     "team": "payments", "request_cpu": "250m", "request_mem": "256Mi", "pattern": "rising",
     "cpu_base": 0.08, "mem_base": 120, "replicas": 2},
    {"namespace": "search", "workload": "search-api", "kind": "Deployment", "container": "api",
     "team": "search", "request_cpu": "1500m", "request_mem": "3Gi", "pattern": "spiky",
     "cpu_base": 0.35, "mem_base": 1100, "replicas": 8},
    {"namespace": "search", "workload": "search-indexer", "kind": "Deployment", "container": "indexer",
     "team": "search", "request_cpu": "2000m", "request_mem": "4Gi", "pattern": "diurnal",
     "cpu_base": 1.10, "mem_base": 3200, "replicas": 2},
    {"namespace": "identity", "workload": "identity-api", "kind": "Deployment", "container": "api",
     "team": "identity", "request_cpu": "500m", "request_mem": "512Mi", "pattern": "idle",
     "cpu_base": 0.02, "mem_base": 90, "replicas": 2},
    {"namespace": "observability", "workload": "prometheus", "kind": "StatefulSet", "container": "prometheus",
     "team": "platform", "request_cpu": "1000m", "request_mem": "2Gi", "pattern": "steady",
     "cpu_base": 0.55, "mem_base": 1600, "replicas": 1},
    {"namespace": "internal-tools", "workload": "wiki", "kind": "Deployment", "container": "wiki",
     "team": "internal-tools", "request_cpu": None, "request_mem": None, "pattern": "sparse",
     "cpu_base": 0.05, "mem_base": 150, "replicas": 1},
]


def _pattern_value(pattern: str, base: float, index: int, rng: random.Random) -> float:
    noise = max(-0.12, min(0.12, rng.gauss(0.0, 0.03)))
    if pattern == "diurnal":
        hour = index % 24
        shape = 0.6 + 0.4 * max(0.0, math.sin(math.pi * (hour - 7) / 14))
        return base * shape * (1.0 + noise)
    if pattern == "spiky":
        spike = 3.0 if rng.random() < 0.05 else 1.0
        return base * spike * (1.0 + noise)
    if pattern == "rising":
        growth = 1.0 + 1.2 * (index / (HOURS - 1))
        return base * growth * (1.0 + noise)
    if pattern == "idle":
        return base * (0.8 + 0.2 * (1.0 + noise))
    if pattern == "sparse":
        return base * (1.0 + noise)
    return base * (1.0 + noise)


def generate(seed: int = SEED) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed)
    timestamps = [int((START + timedelta(hours=index)).timestamp()) for index in range(HOURS)]

    cpu_result = []
    memory_result = []
    for workload in WORKLOADS:
        drop_indices: set[int] = set()
        if workload["pattern"] == "sparse":
            drop_indices = {index for index in range(HOURS) if rng.random() < 0.45}

        cpu_values = []
        mem_values = []
        for index, timestamp in enumerate(timestamps):
            if index in drop_indices:
                continue
            cpu_value = max(0.001, _pattern_value(workload["pattern"], workload["cpu_base"], index, rng))
            mem_noise = max(-0.10, min(0.10, rng.gauss(0.0, 0.025)))
            mem_mib = workload["mem_base"] * (1.0 + mem_noise)
            if workload["pattern"] == "rising":
                mem_mib *= 1.0 + 0.9 * (index / (HOURS - 1))
            mem_bytes = max(1024.0, mem_mib * 1024 * 1024)
            cpu_values.append([timestamp, f"{cpu_value:.6f}"])
            mem_values.append([timestamp, f"{mem_bytes:.0f}"])

        labels = {
            "namespace": workload["namespace"],
            "pod": f"{workload['workload']}-7d9f8c6b5-{workload['container'][:5]}",
            "container": workload["container"],
            "workload": workload["workload"],
            "workload_kind": workload["kind"],
            "cluster": "finops-poc-use1",
        }
        cpu_result.append({"metric": labels, "values": cpu_values})
        memory_result.append({"metric": labels, "values": mem_values})

    usage = {
        "schema": "finops.prom-usage/v1",
        "synthetic": True,
        "generated_by": "scripts/generate_synthetic_usage.py",
        "seed": seed,
        "generated_at": "2026-11-17T00:00:00Z",
        "window": {
            "start": START.isoformat().replace("+00:00", "Z"),
            "end": (START + timedelta(hours=HOURS)).isoformat().replace("+00:00", "Z"),
            "step_seconds": STEP_SECONDS,
            "expected_samples": HOURS,
        },
        "queries": {
            "cpu_cores": {"status": "success", "data": {"resultType": "matrix", "result": cpu_result}},
            "memory_bytes": {"status": "success", "data": {"resultType": "matrix", "result": memory_result}},
        },
    }

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for workload in WORKLOADS:
        grouped.setdefault((workload["namespace"], workload["workload"]), []).append(workload)

    items = []
    for (namespace, workload_name), group in grouped.items():
        containers = []
        for workload in group:
            container: dict[str, Any] = {"name": workload["container"]}
            if workload["request_cpu"]:
                container["resources"] = {
                    "requests": {"cpu": workload["request_cpu"], "memory": workload["request_mem"]},
                    "limits": {"cpu": workload["request_cpu"], "memory": workload["request_mem"]},
                }
            containers.append(container)
        items.append(
            {
                "apiVersion": "apps/v1",
                "kind": group[0]["kind"],
                "metadata": {
                    "name": workload_name,
                    "namespace": namespace,
                    "labels": {"finops.team": group[0]["team"], "app.kubernetes.io/name": workload_name},
                    "annotations": {"finops.example/synthetic": "true"},
                },
                "spec": {
                    "replicas": group[0]["replicas"],
                    "template": {
                        "metadata": {"labels": {"app.kubernetes.io/name": workload_name}},
                        "spec": {"containers": containers},
                    },
                },
            }
        )

    requests = {
        "schema": "finops.workload-requests/v1",
        "synthetic": True,
        "generated_by": "scripts/generate_synthetic_usage.py",
        "seed": seed,
        "apiVersion": "v1",
        "kind": "List",
        "items": items,
    }
    return usage, requests


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out-usage", type=Path, default=Path("data/synthetic/prom_usage_7d.json"))
    parser.add_argument("--out-requests", type=Path, default=Path("data/synthetic/workloads_requests.json"))
    args = parser.parse_args()

    usage, requests = generate(args.seed)
    for path, payload in ((args.out_usage, usage), (args.out_requests, requests)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Wrote {path}")
    print(f"SYNTHETIC: seed={args.seed}, hours={HOURS}, workloads={len(WORKLOADS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
