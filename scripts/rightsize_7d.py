#!/usr/bin/env python3
"""Rightsizing report: current requests vs 7-day p95 usage.

Inputs
------
--usage     Combined Prometheus range-query JSON. Shape:
            {"synthetic": bool, "window": {...},
             "queries": {"cpu_cores": <api response>, "memory_bytes": <api response>}}
--requests  kubectl-like JSON for Deployment/StatefulSet/DaemonSet objects.
--prices    Stated price list (pricing/price-list.yaml).

The script is read-only. It never talks to a cluster unless you feed it live
JSON produced by scripts/collect_usage_7d.py.

Savings are reported twice:
  1. request-delta value: the list-price value of the request reduction.
  2. node-equivalent value: a conservative estimate of what can actually be
     reclaimed when whole nodes are removed. It is capped at (1).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

CPU_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)(n|u|m)?$")
MEM_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([KMGTPE]i?|[kMGTPE])?$")

CPU_FACTORS = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1.0}
BINARY_MEM = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4, "Pi": 1024**5, "Ei": 1024**6}
DECIMAL_MEM = {"k": 1000, "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4, "P": 1000**5, "E": 1000**6}


def cpu_cores(value: Any) -> float:
    """Parse a Kubernetes CPU quantity into cores. Invalid input returns 0.0."""
    if value is None:
        return 0.0
    text = str(value).strip()
    if not text:
        return 0.0
    match = CPU_RE.match(text)
    if not match:
        return 0.0
    number, suffix = match.groups()
    return float(number) * CPU_FACTORS.get(suffix or "", 1.0)


def mem_gib(value: Any) -> float:
    """Parse a Kubernetes memory quantity into GiB. Invalid input returns 0.0."""
    if value is None:
        return 0.0
    text = str(value).strip()
    if not text:
        return 0.0
    match = MEM_RE.match(text)
    if not match:
        return 0.0
    number, suffix = match.groups()
    suffix = suffix or ""
    if suffix in BINARY_MEM:
        factor = BINARY_MEM[suffix]
    elif suffix in DECIMAL_MEM:
        factor = DECIMAL_MEM[suffix]
    else:
        factor = 1
    return float(number) * factor / (1024**3)


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile. Empty input returns 0.0."""
    if not values:
        return 0.0
    data = sorted(values)
    if len(data) == 1:
        return data[0]
    q = min(max(q, 0.0), 1.0)
    position = (len(data) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return data[int(position)]
    fraction = position - lower
    return data[lower] + (data[upper] - data[lower]) * fraction


def round_up(value: float, step: float) -> float:
    """Round value up to the next step, tolerating float noise."""
    if step <= 0:
        return value
    return round(math.ceil((value - 1e-12) / step) * step, 6)


def _query_rows(query: dict[str, Any] | None) -> dict[tuple[str, str, str], dict[str, Any]]:
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    result = ((query or {}).get("data") or {}).get("result") or []
    for series in result:
        metric = series.get("metric") or {}
        key = (metric.get("namespace", ""), metric.get("pod", ""), metric.get("container", ""))
        samples: list[float] = []
        for pair in series.get("values") or []:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            try:
                value = float(pair[1])
            except (TypeError, ValueError):
                continue
            if math.isnan(value) or math.isinf(value):
                continue
            samples.append(value)
        entry = rows.setdefault(key, {"metric": metric, "values": []})
        entry["values"].extend(samples)
    return rows


def load_usage(path: Path) -> dict[str, Any]:
    root = json.loads(path.read_text(encoding="utf-8"))
    queries = root.get("queries")
    if not isinstance(queries, dict) or not queries:
        raise ValueError("usage file must contain a non-empty 'queries' object")
    cpu = _query_rows(queries.get("cpu_cores"))
    memory = _query_rows(queries.get("memory_bytes"))
    keys = sorted(set(cpu) | set(memory))
    if not keys:
        raise ValueError("usage file contains no series in cpu_cores or memory_bytes")
    series = []
    for key in keys:
        source = cpu.get(key) or memory.get(key) or {}
        series.append(
            {
                "metric": source.get("metric", {}),
                "cpu_samples": cpu.get(key, {}).get("values", []),
                "mem_samples": memory.get(key, {}).get("values", []),
            }
        )
    window = root.get("window") or {}
    sample_counts = [max(len(item["cpu_samples"]), len(item["mem_samples"])) for item in series]
    expected = int(window.get("expected_samples") or max(sample_counts or [0]))
    return {
        "series": series,
        "window": window,
        "expected_samples": expected,
        "synthetic": bool(root.get("synthetic")),
    }


def load_requests(path: Path) -> dict[str, Any]:
    root = json.loads(path.read_text(encoding="utf-8"))
    containers: dict[tuple[str, str, str], dict[str, Any]] = {}
    workloads: list[tuple[str, str]] = []
    for item in root.get("items", []):
        kind = item.get("kind", "")
        metadata = item.get("metadata", {}) or {}
        namespace = metadata.get("namespace", "")
        name = metadata.get("name", "")
        workloads.append((namespace, name))
        pod_spec = ((item.get("spec") or {}).get("template") or {}).get("spec") or {}
        for container in pod_spec.get("containers") or []:
            resources = container.get("resources") or {}
            requests = resources.get("requests") or {}
            containers[(namespace, name, container.get("name", ""))] = {
                "cpu": cpu_cores(requests.get("cpu", "0")),
                "memory_gib": mem_gib(requests.get("memory", "0")),
                "has_requests": bool(requests),
                "kind": kind,
            }
    return {
        "containers": containers,
        "workloads": workloads,
        "synthetic": bool(root.get("synthetic")),
    }


def resolve_workload(metric: dict[str, Any], requests: dict[str, Any]) -> str:
    explicit = metric.get("workload")
    if explicit:
        return str(explicit)
    namespace = metric.get("namespace", "")
    pod = metric.get("pod", "")
    candidates = [name for (ns, name) in requests["workloads"] if ns == namespace and pod.startswith(name + "-")]
    if candidates:
        return max(candidates, key=len)
    return pod


def load_prices(path: Path, node_type: str) -> dict[str, Any]:
    root = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(root, dict):
        raise ValueError("price list must be a YAML mapping")
    for section in ("id", "region", "effective_date", "source", "rates", "nodes"):
        if section not in root:
            raise ValueError(f"price list is missing required field: {section}")
    rates = root["rates"]
    for key in ("cpu_core_hour_usd", "gib_hour_usd"):
        if key not in rates:
            raise ValueError(f"price list rates is missing {key}")
    node = next((entry for entry in root["nodes"] if entry.get("type") == node_type), None)
    if node is None:
        raise ValueError(f"node type {node_type!r} is not present in the price list")
    return {"root": root, "rates": rates, "node": node}


def analyze(
    usage: dict[str, Any],
    requests: dict[str, Any],
    prices: dict[str, Any],
    *,
    headroom: float,
    cpu_step: float,
    mem_step_gib: float,
    min_cpu: float,
    min_mem_gib: float,
    hours: float,
    include_low_confidence: bool,
) -> dict[str, Any]:
    cpu_rate = float(prices["rates"]["cpu_core_hour_usd"])
    mem_rate = float(prices["rates"]["gib_hour_usd"])
    expected = max(int(usage["expected_samples"]), 1)
    low_threshold = max(24, int(expected * 0.6))

    rows: list[dict[str, Any]] = []
    for series in usage["series"]:
        metric = series["metric"]
        namespace = metric.get("namespace", "")
        pod = metric.get("pod", "")
        container = metric.get("container", "")
        workload = resolve_workload(metric, requests)
        request = requests["containers"].get((namespace, workload, container))
        if request is None:
            request = requests["containers"].get((namespace, pod, container))

        cpu_samples = series["cpu_samples"]
        mem_samples = series["mem_samples"]
        p95_cpu = percentile(cpu_samples, 0.95)
        p95_mem_gib = percentile(mem_samples, 0.95) / (1024**3)
        confidence = "ok" if min(len(cpu_samples), len(mem_samples)) >= low_threshold else "low"

        row: dict[str, Any] = {
            "namespace": namespace,
            "workload": workload,
            "container": container,
            "current_cpu_cores": 0.0,
            "p95_cpu_cores": round(p95_cpu, 4),
            "cpu_utilization_pct": None,
            "recommended_cpu_cores": None,
            "cpu_delta_cores": 0.0,
            "current_mem_gib": 0.0,
            "p95_mem_gib": round(p95_mem_gib, 4),
            "mem_utilization_pct": None,
            "recommended_mem_gib": None,
            "mem_delta_gib": 0.0,
            "action": "skip",
            "confidence": confidence,
            "samples_cpu": len(cpu_samples),
            "samples_mem": len(mem_samples),
            "expected_samples": expected,
            "monthly_savings_usd": 0.0,
            "monthly_extra_usd": 0.0,
            "included_in_totals": False,
            "reason": "",
        }

        if request is None or not request.get("has_requests"):
            row["reason"] = "missing_request"
            rows.append(row)
            continue

        current_cpu = float(request["cpu"])
        current_mem = float(request["memory_gib"])
        target_cpu = round_up(max(p95_cpu * headroom, min_cpu), cpu_step)
        target_mem = round_up(max(p95_mem_gib * headroom, min_mem_gib), mem_step_gib)
        delta_cpu = current_cpu - target_cpu
        delta_mem = current_mem - target_mem

        tolerance = 1e-6
        if delta_cpu > tolerance or delta_mem > tolerance:
            action = "reduce"
        elif delta_cpu < -tolerance or delta_mem < -tolerance:
            action = "increase"
        else:
            action = "hold"

        savings = max(delta_cpu, 0.0) * cpu_rate * hours + max(delta_mem, 0.0) * mem_rate * hours
        extra = max(-delta_cpu, 0.0) * cpu_rate * hours + max(-delta_mem, 0.0) * mem_rate * hours
        included = confidence == "ok" or include_low_confidence

        row.update(
            {
                "current_cpu_cores": round(current_cpu, 4),
                "cpu_utilization_pct": round(100.0 * p95_cpu / current_cpu, 2) if current_cpu > 0 else None,
                "recommended_cpu_cores": target_cpu,
                "cpu_delta_cores": round(delta_cpu, 4),
                "current_mem_gib": round(current_mem, 4),
                "mem_utilization_pct": round(100.0 * p95_mem_gib / current_mem, 2) if current_mem > 0 else None,
                "recommended_mem_gib": target_mem,
                "mem_delta_gib": round(delta_mem, 4),
                "action": action,
                "monthly_savings_usd": round(savings, 2),
                "monthly_extra_usd": round(extra, 2),
                "included_in_totals": included,
                "reason": "" if confidence == "ok" else "low_confidence",
            }
        )
        rows.append(row)

    included_rows = [row for row in rows if row["included_in_totals"] and row["action"] != "skip"]
    raw_savings = sum(row["monthly_savings_usd"] for row in included_rows)
    monthly_extra = sum(row["monthly_extra_usd"] for row in included_rows)

    node = prices["node"]
    node_cpu = float(node["allocatable_vcpu"])
    node_mem = float(node["allocatable_gib"])
    node_hourly = float(node["hourly_usd"])

    # Whole-node reclaim is a cluster-level question. Sum the request deltas,
    # then ask how many complete nodes the freed capacity could cover. Floor,
    # not ceil: a partial node cannot be removed. Memory and CPU both have to
    # fit, so the binding constraint is the minimum of the two.
    total_cpu_delta = sum(max(row["cpu_delta_cores"], 0.0) for row in included_rows if row["action"] == "reduce")
    total_mem_delta = sum(max(row["mem_delta_gib"], 0.0) for row in included_rows if row["action"] == "reduce")
    nodes_removable = min(
        int(total_cpu_delta // node_cpu) if node_cpu > 0 else 0,
        int(total_mem_delta // node_mem) if node_mem > 0 else 0,
    )
    node_cost = nodes_removable * node_hourly * hours
    node_equivalent = min(node_cost, raw_savings)
    node_rows = [
        {
            "scope": "cluster",
            "cpu_delta_cores": round(total_cpu_delta, 3),
            "mem_delta_gib": round(total_mem_delta, 3),
            "node_equivalents": nodes_removable,
            "node_cost_usd": round(node_cost, 2),
            "raw_savings_usd": round(raw_savings, 2),
            "realizable_usd": round(node_equivalent, 2),
        }
    ]

    counts = defaultdict(int)
    for row in rows:
        counts[row["action"]] += 1

    return {
        "rows": rows,
        "node_rows": node_rows,
        "summary": {
            "containers": len(rows),
            "reduce": counts["reduce"],
            "increase": counts["increase"],
            "hold": counts["hold"],
            "skip": counts["skip"],
            "low_confidence": sum(1 for row in rows if row["confidence"] == "low"),
            "included": len(included_rows),
            "raw_monthly_savings_usd": round(raw_savings, 2),
            "monthly_extra_usd": round(monthly_extra, 2),
            "net_monthly_usd": round(raw_savings - monthly_extra, 2),
            "node_equivalent_monthly_usd": round(node_equivalent, 2),
        },
    }


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _rate(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return f"${text}"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return lines


def render_markdown(
    result: dict[str, Any],
    *,
    usage_path: Path,
    requests_path: Path,
    prices: dict[str, Any],
    usage: dict[str, Any],
    args: argparse.Namespace,
) -> str:
    summary = result["summary"]
    price_root = prices["root"]
    node = prices["node"]

    lines: list[str] = ["# Rightsizing report: requests vs 7-day p95 usage", ""]
    if usage["synthetic"]:
        lines += [
            "> **SYNTHETIC INPUT.** This report was produced from generated data in",
            "> `data/synthetic/`. It demonstrates the method and must not be used as a",
            "> forecast for a real cluster.",
            "",
        ]
    lines += [
        "## Inputs",
        "",
        f"- Usage: `{usage_path}`",
        f"- Requests: `{requests_path}`",
        f"- Window: `{usage['window'].get('start', 'n/a')}` to `{usage['window'].get('end', 'n/a')}` "
        f"(step {usage['window'].get('step_seconds', 'n/a')}s, expected {usage['expected_samples']} samples)",
        f"- Price list: `{price_root['id']}` ({price_root['region']}, effective {price_root['effective_date']})",
        f"- Rates: {_rate(float(price_root['rates']['cpu_core_hour_usd']))}/core-hour, "
        f"{_rate(float(price_root['rates']['gib_hour_usd']))}/GiB-hour",
        f"- Node basis: {node['type']} at {_rate(float(node['hourly_usd']))}/hour "
        f"({node['allocatable_vcpu']} vCPU, {node['allocatable_gib']} GiB allocatable)",
        f"- Method: p95 over the window, headroom x{args.headroom}, CPU floor {args.min_cpu} cores, "
        f"memory floor {args.min_mem_gib} GiB",
        "",
        "## Summary",
        "",
        *_table(
            ["Metric", "Value"],
            [
                ["Containers in usage data", str(summary["containers"])],
                ["Priced and included", str(summary["included"])],
                ["Reductions", str(summary["reduce"])],
                ["Increases", str(summary["increase"])],
                ["Holds", str(summary["hold"])],
                ["Skipped (no request)", str(summary["skip"])],
                ["Low-confidence rows", str(summary["low_confidence"])],
                ["Request-delta savings (upper bound)", _money(summary["raw_monthly_savings_usd"]) + "/mo"],
                ["Node-equivalent realizable (conservative)", _money(summary["node_equivalent_monthly_usd"]) + "/mo"],
                ["Cost of recommended increases", _money(summary["monthly_extra_usd"]) + "/mo"],
                ["Net request-delta view", _money(summary["net_monthly_usd"]) + "/mo"],
            ],
        ),
        "",
        "The request-delta number is the list-price value of lower requests. It is not",
        "cash until capacity is actually removed. The node-equivalent number is a",
        "cluster-level whole-node estimate and is the number to use in a business case.",
        "A zero there means the freed requests do not cover a complete node yet.",
        "",
    ]

    included = sorted(
        [row for row in result["rows"] if row["included_in_totals"] and row["action"] != "skip"],
        key=lambda row: row["monthly_savings_usd"],
        reverse=True,
    )
    if included:
        lines += ["## Recommendations", ""]
        table_rows = []
        for row in included[:25]:
            table_rows.append(
                [
                    row["namespace"],
                    row["workload"],
                    row["container"],
                    f"{row['current_cpu_cores']:.3f}",
                    f"{row['p95_cpu_cores']:.3f}",
                    f"{row['recommended_cpu_cores']:.3f}" if row["recommended_cpu_cores"] is not None else "n/a",
                    f"{row['current_mem_gib']:.3f}",
                    f"{row['p95_mem_gib']:.3f}",
                    f"{row['recommended_mem_gib']:.3f}" if row["recommended_mem_gib"] is not None else "n/a",
                    row["action"],
                    _money(row["monthly_savings_usd"]),
                ]
            )
        lines += _table(
            [
                "Namespace",
                "Workload",
                "Container",
                "CPU req",
                "CPU p95",
                "CPU rec",
                "Mem req GiB",
                "Mem p95 GiB",
                "Mem rec GiB",
                "Action",
                "Saving/mo",
            ],
            table_rows,
        )
        lines.append("")

    if result["node_rows"]:
        lines += ["## Node-equivalent view", ""]
        lines += [
            "Whole nodes removable = `min(floor(total CPU delta / node vCPU), "
            "floor(total memory delta / node GiB))`. This is deliberately conservative: "
            "a partial node cannot be removed, and requests do not bin-pack perfectly. "
            "If the value is zero, the request reduction is real but not yet cash.",
            "",
        ]
        lines += _table(
            ["Scope", "CPU delta", "Mem delta GiB", "Nodes removable", "Node cost/mo", "Raw value/mo", "Realizable/mo"],
            [
                [
                    row["scope"],
                    f"{row['cpu_delta_cores']:.3f}",
                    f"{row['mem_delta_gib']:.3f}",
                    str(row["node_equivalents"]),
                    _money(row["node_cost_usd"]),
                    _money(row["raw_savings_usd"]),
                    _money(row["realizable_usd"]),
                ]
                for row in result["node_rows"]
            ],
        )
        lines.append("")

    excluded = [row for row in result["rows"] if not row["included_in_totals"] or row["action"] == "skip"]
    if excluded:
        lines += ["## Excluded from totals", ""]
        lines += _table(
            ["Namespace", "Workload", "Container", "Action", "Reason", "CPU samples", "Mem samples"],
            [
                [
                    row["namespace"],
                    row["workload"],
                    row["container"],
                    row["action"],
                    row["reason"] or "not included",
                    str(row["samples_cpu"]),
                    str(row["samples_mem"]),
                ]
                for row in excluded
            ],
        )
        lines.append("")

    lines += [
        "## Method",
        "",
        "1. Read CPU cores and memory working-set bytes from Prometheus range queries.",
        "2. Take p95 over the 7-day window per container. p95 resists hourly spikes while",
        "   still reflecting real peaks, unlike an average.",
        "3. Multiply p95 by headroom, apply a minimum floor, and round up to a scheduling",
        "   increment. This produces a target request, not a limit.",
        "4. Price the difference between the current request and the target using the",
        "   stated price list. Reductions produce savings; increases are costed separately.",
        "5. Estimate node-equivalent reclaim per namespace, capped at the request-delta",
        "   value so the conservative number can never exceed the theoretical one.",
        "",
        "## Caveats",
        "",
        "- p95 can under-size bursty workloads that scale in seconds. Check HPA behavior",
        "  and startup CPU before applying recommendations to latency-critical services.",
        "- Requests drive scheduling; lowering them without node consolidation only",
        "  creates slack, not savings. Karpenter consolidation or node-group scale-down",
        "  must actually remove capacity.",
        "- Prices are illustrative list prices. Replace them with CUR-backed effective",
        "  rates before using this report for chargeback.",
        "- Low-confidence rows (sparse or missing samples) are excluded by default; pass",
        "  `--include-low-confidence` to include them.",
        "- The script never mutates a cluster and does not verify that a recommendation",
        "  was applied.",
        "",
        "## Assumptions",
        "",
        f"- Headroom multiplier: {args.headroom}",
        f"- CPU floor: {args.min_cpu} cores; memory floor: {args.min_mem_gib} GiB",
        f"- Rounding: CPU {args.cpu_step} cores; memory {args.mem_step_gib} GiB",
        f"- Hours per month: {args.hours}",
        f"- Price source: {price_root['source']}",
        "",
    ]
    return "\n".join(lines)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "namespace",
        "workload",
        "container",
        "current_cpu_cores",
        "p95_cpu_cores",
        "cpu_utilization_pct",
        "recommended_cpu_cores",
        "cpu_delta_cores",
        "current_mem_gib",
        "p95_mem_gib",
        "mem_utilization_pct",
        "recommended_mem_gib",
        "mem_delta_gib",
        "action",
        "confidence",
        "samples_cpu",
        "samples_mem",
        "expected_samples",
        "monthly_savings_usd",
        "monthly_extra_usd",
        "included_in_totals",
        "reason",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usage", required=True, type=Path)
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--prices", required=True, type=Path)
    parser.add_argument("--out", default="reports/rightsize-7d.csv", type=Path)
    parser.add_argument("--markdown", default="reports/rightsize-7d.md", type=Path)
    parser.add_argument("--headroom", type=float, default=1.15)
    parser.add_argument("--cpu-step", type=float, default=0.01)
    parser.add_argument("--mem-step-gib", type=float, default=0.03125)
    parser.add_argument("--min-cpu", type=float, default=0.025)
    parser.add_argument("--min-mem-gib", type=float, default=0.0625)
    parser.add_argument("--hours", type=float, default=730.0)
    parser.add_argument("--node-type", default="m6i.2xlarge")
    parser.add_argument("--include-low-confidence", action="store_true")
    args = parser.parse_args()

    for label, path in (("usage", args.usage), ("requests", args.requests), ("prices", args.prices)):
        if not path.exists():
            print(f"error: {label} file not found: {path}", file=sys.stderr)
            return 2

    try:
        usage = load_usage(args.usage)
        requests = load_requests(args.requests)
        prices = load_prices(args.prices, args.node_type)
    except (ValueError, json.JSONDecodeError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = analyze(
        usage,
        requests,
        prices,
        headroom=args.headroom,
        cpu_step=args.cpu_step,
        mem_step_gib=args.mem_step_gib,
        min_cpu=args.min_cpu,
        min_mem_gib=args.min_mem_gib,
        hours=args.hours,
        include_low_confidence=args.include_low_confidence,
    )

    markdown = render_markdown(
        result,
        usage_path=args.usage,
        requests_path=args.requests,
        prices=prices,
        usage=usage,
        args=args,
    )
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(markdown, encoding="utf-8", newline="\n")
    write_csv(args.out, result["rows"])

    summary = result["summary"]
    print(
        f"Rightsizing: {summary['containers']} containers, {summary['included']} included, "
        f"{summary['reduce']} reductions, {summary['increase']} increases, {summary['skip']} skipped"
    )
    print(
        f"Request-delta savings: ${summary['raw_monthly_savings_usd']:,.2f}/mo; "
        f"node-equivalent: ${summary['node_equivalent_monthly_usd']:,.2f}/mo; "
        f"increases: ${summary['monthly_extra_usd']:,.2f}/mo"
    )
    print(f"Wrote {args.markdown} and {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
