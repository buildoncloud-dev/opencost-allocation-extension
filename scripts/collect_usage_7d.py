#!/usr/bin/env python3
"""Collect 7-day CPU and memory usage from Prometheus (read-only).

This script only issues GET requests to the Prometheus HTTP API. It does not
touch Kubernetes and cannot mutate anything. It prints the queries by default;
pass --execute to actually query.

Example:
    kubectl -n observability port-forward svc/prometheus 9090:9090
    python scripts/collect_usage_7d.py --prom-url http://127.0.0.1:9090 --execute
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

QUERIES = {
    "cpu_cores": 'sum by (namespace, pod, container) (rate(container_cpu_usage_seconds_total{container!="",image!=""}[5m]))',
    "memory_bytes": 'sum by (namespace, pod, container) (container_memory_working_set_bytes{container!="",image!=""})',
}


def _parse_step_seconds(step: str) -> int:
    text = step.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if text and text[-1] in units:
        return int(float(text[:-1]) * units[text[-1]])
    return int(float(text))


def _fetch(prom_url: str, query: str, start: str, end: str, step: str, token: str | None) -> dict[str, Any]:
    params = urllib.parse.urlencode({"query": query, "start": start, "end": end, "step": step})
    url = prom_url.rstrip("/") + "/api/v1/query_range?" + params
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Prometheus returned HTTP {exc.code} for query: {query[:80]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"cannot reach Prometheus at {prom_url}: {exc.reason}") from exc
    if payload.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {payload.get('error', 'unknown error')}")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prom-url", default="http://127.0.0.1:9090")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--step", default="1h")
    parser.add_argument("--start", default="")
    parser.add_argument("--end", default="")
    parser.add_argument("--bearer-token-file", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("data/prom_usage_7d.json"))
    parser.add_argument("--execute", action="store_true", help="Actually query Prometheus. Default is dry-run.")
    args = parser.parse_args()

    end_dt = datetime.fromisoformat(args.end.replace("Z", "+00:00")) if args.end else datetime.now(timezone.utc)
    start_dt = datetime.fromisoformat(args.start.replace("Z", "+00:00")) if args.start else end_dt - timedelta(days=args.days)
    start = start_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = end_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    token = None
    if args.bearer_token_file:
        token = args.bearer_token_file.read_text(encoding="utf-8").strip()

    print(f"Window: {start} -> {end} (step {args.step})")
    for name, query in QUERIES.items():
        print(f"  {name}: {query}")

    if not args.execute:
        print("\nDry run only. Re-run with --execute to query Prometheus.")
        return 0

    payloads = {}
    for name, query in QUERIES.items():
        print(f"Querying {name}...")
        payloads[name] = _fetch(args.prom_url, query, start, end, args.step, token)
        count = len((payloads[name].get("data") or {}).get("result") or [])
        print(f"  {count} series")

    step_seconds = _parse_step_seconds(args.step)
    expected = max(int((end_dt - start_dt).total_seconds() // step_seconds) + 1, 1)
    output = {
        "schema": "finops.prom-usage/v1",
        "synthetic": False,
        "generated_by": "scripts/collect_usage_7d.py",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {
            "start": start,
            "end": end,
            "step_seconds": step_seconds,
            "expected_samples": expected,
        },
        "queries": payloads,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)
