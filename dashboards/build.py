#!/usr/bin/env python3
"""Build the three Grafana dashboards as JSON.

Keeping the boards in Python makes panel ids, grid positions, and datasource
references consistent. Run this script after changing a panel:

    python dashboards/build.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DS = {"type": "prometheus", "uid": "${DS_PROMETHEUS}"}


def pos(x: int, y: int, w: int, h: int) -> dict[str, int]:
    return {"x": x, "y": y, "w": w, "h": h}


def target(expr: str, ref: str = "A", legend: str = "", instant: bool = False, fmt: str = "time_series") -> dict[str, Any]:
    item: dict[str, Any] = {
        "datasource": DS,
        "editorMode": "code",
        "expr": expr,
        "refId": ref,
        "range": not instant,
    }
    if instant:
        item["instant"] = True
        item["format"] = fmt
    if legend:
        item["legendFormat"] = legend
    return item


def stat(
    panel_id: int,
    title: str,
    expr: str,
    grid: dict[str, int],
    *,
    unit: str = "currencyUSD",
    decimals: int = 2,
    steps: list[dict[str, Any]] | None = None,
    legend: str = "",
    description: str = "",
) -> dict[str, Any]:
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "thresholds"},
                "decimals": decimals,
                "mappings": [],
                "thresholds": {
                    "mode": "absolute",
                    "steps": steps or [{"color": "green", "value": None}],
                },
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": grid,
        "id": panel_id,
        "options": {
            "colorMode": "value",
            "graphMode": "area",
            "justifyMode": "auto",
            "orientation": "auto",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "textMode": "auto",
        },
        "targets": [target(expr, legend=legend, instant=True)],
        "title": title,
        "type": "stat",
    }


def timeseries(
    panel_id: int,
    title: str,
    targets: list[dict[str, Any]],
    grid: dict[str, int],
    *,
    unit: str = "currencyUSD",
    stacking: str = "none",
    description: str = "",
) -> dict[str, Any]:
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "palette-classic"},
                "custom": {
                    "axisPlacement": "auto",
                    "drawStyle": "line",
                    "fillOpacity": 12,
                    "lineWidth": 2,
                    "showPoints": "never",
                    "spanNulls": True,
                    "stacking": {"group": "A", "mode": stacking},
                },
                "mappings": [],
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": grid,
        "id": panel_id,
        "options": {
            "legend": {"calcs": ["lastNotNull"], "displayMode": "table", "placement": "bottom"},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "targets": targets,
        "title": title,
        "type": "timeseries",
    }


def table(
    panel_id: int,
    title: str,
    targets: list[dict[str, Any]],
    grid: dict[str, int],
    *,
    unit: str = "currencyUSD",
    description: str = "",
) -> dict[str, Any]:
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}}, "unit": unit},
            "overrides": [],
        },
        "gridPos": grid,
        "id": panel_id,
        "options": {
            "cellHeight": "sm",
            "footer": {"countRows": False, "fields": "", "reducer": ["sum"], "show": False},
            "showHeader": True,
        },
        "targets": targets,
        "title": title,
        "transformations": [
            {"id": "organize", "options": {"excludeByName": {"Time": True}, "indexByName": {}, "renameByName": {}}}
        ],
        "type": "table",
    }


def bargauge(
    panel_id: int,
    title: str,
    expr: str,
    grid: dict[str, int],
    *,
    unit: str = "currencyUSD",
    legend: str = "",
    description: str = "",
) -> dict[str, Any]:
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "palette-classic"},
                "mappings": [],
                "min": 0,
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": grid,
        "id": panel_id,
        "options": {
            "displayMode": "gradient",
            "orientation": "horizontal",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "showUnfilled": True,
            "valueMode": "color",
        },
        "targets": [target(expr, legend=legend, instant=True)],
        "title": title,
        "type": "bargauge",
    }


def text(panel_id: int, title: str, content: str, grid: dict[str, int]) -> dict[str, Any]:
    return {
        "gridPos": grid,
        "id": panel_id,
        "options": {"code": {"language": "plaintext", "showLineNumbers": False}, "content": content, "mode": "markdown"},
        "title": title,
        "type": "text",
    }


def dashboard(title: str, uid: str, description: str, panels: list[dict[str, Any]], tags: list[str]) -> dict[str, Any]:
    return {
        "annotations": {"list": []},
        "description": description,
        "editable": True,
        "fiscalYearStartMonth": 0,
        "graphTooltip": 1,
        "id": None,
        "links": [],
        "panels": panels,
        "refresh": "1m",
        "schemaVersion": 39,
        "tags": tags,
        "templating": {
            "list": [
                {
                    "current": {},
                    "hide": 0,
                    "includeAll": False,
                    "label": "Prometheus",
                    "multi": False,
                    "name": "DS_PROMETHEUS",
                    "options": [],
                    "query": "prometheus",
                    "refresh": 1,
                    "regex": "",
                    "skipUrlSync": False,
                    "type": "datasource",
                }
            ]
        },
        "time": {"from": "now-30d", "to": "now"},
        "timepicker": {},
        "timezone": "browser",
        "title": title,
        "uid": uid,
        "version": 1,
        "weekStart": "",
    }


def allocation_dashboard() -> dict[str, Any]:
    panels: list[dict[str, Any]] = [
        stat(
            1,
            "Attributed run rate",
            "sum(team:container_total_monthly_cost:attributed)",
            pos(0, 0, 6, 4),
            description="Monthly run rate attributed through pod label, then namespace label.",
        ),
        stat(
            2,
            "Unallocated run rate",
            "cluster:unallocated_hourly_cost:sum * 730",
            pos(6, 0, 6, 4),
            steps=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 50},
                {"color": "red", "value": 200},
            ],
            description="Pod cost that could not be attributed to a team. Reported, never spread.",
        ),
        stat(
            3,
            "Allocation coverage",
            "100 * cluster:allocation_coverage:ratio",
            pos(12, 0, 6, 4),
            unit="percent",
            decimals=1,
            steps=[
                {"color": "red", "value": None},
                {"color": "orange", "value": 80},
                {"color": "green", "value": 95},
            ],
            description="Attributed pod cost divided by total pod cost. Below 90% the alert fires.",
        ),
        stat(
            4,
            "Node run rate",
            "cluster:node_hourly_cost:sum * 730",
            pos(18, 0, 6, 4),
            description="Sum of node_total_hourly_cost. Compare with attributed cost to see cluster idle.",
        ),
        timeseries(
            5,
            "Monthly run rate by team",
            [target("team:container_total_monthly_cost:attributed", legend="{{team}}")],
            pos(0, 4, 12, 8),
            description="Precedence-aware team attribution: pod label first, namespace label fallback.",
        ),
        bargauge(
            6,
            "Monthly run rate by environment",
            "sum by (env) (label:container_total_hourly_cost:sum) * 730",
            pos(12, 4, 12, 8),
            legend="{{env}}",
            description="Namespace label finops.env. Empty env means the label is missing.",
        ),
        table(
            7,
            "Namespace allocation",
            [
                target(
                    "sum by (namespace, team, env, cost_center) (label:container_total_hourly_cost:sum) * 730",
                    instant=True,
                    fmt="table",
                )
            ],
            pos(0, 12, 12, 9),
            description="Namespace label dimensions. Team here reflects namespace labels, not pod precedence.",
        ),
        table(
            8,
            "Top 15 workloads",
            [target("topk(15, workload:container_total_hourly_cost:sum) * 730", instant=True, fmt="table")],
            pos(12, 12, 12, 9),
            description="Workload label source: app.kubernetes.io/name on the pod.",
        ),
        table(
            9,
            "Namespace requested vs used",
            [
                target("sum by (namespace) (namespace:container_total_hourly_cost:sum) * 730", ref="A", instant=True, fmt="table"),
                target("sum by (namespace) (namespace:used_total_hourly_cost:sum) * 730", ref="B", instant=True, fmt="table"),
                target("sum by (namespace) (namespace:waste_hourly_cost:sum) * 730", ref="C", instant=True, fmt="table"),
            ],
            pos(0, 21, 12, 9),
            description="Used cost is an approximation: requested cost multiplied by the CPU/memory utilization ratio.",
        ),
        text(
            10,
            "How to read this board",
            "**Attribution order:** pod `finops.team` -> namespace `finops.team` -> `unallocated`.\n\n"
            "**Requested vs used:** requested cost is what scheduling reserved. Used cost multiplies that "
            "by the utilization ratio and is an approximation, not a meter.\n\n"
            "**Coverage:** a falling coverage ratio makes every team total less trustworthy. Fix labels "
            "before arguing about the numbers.\n\n"
            "**Not here:** invoice totals and credits. Use the CUR reconciliation path for those.",
            pos(12, 21, 12, 9),
        ),
        stat(
            11,
            "Allocation metric age",
            "time() - max(timestamp(container_cpu_allocation))",
            pos(0, 30, 6, 4),
            unit="s",
            decimals=0,
            steps=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 300},
                {"color": "red", "value": 900},
            ],
            description="Seconds since the newest OpenCost allocation sample. Stale data is worse than no data.",
        ),
        text(
            12,
            "Operational note",
            "If this panel is red, check the OpenCost exporter, the ServiceMonitor, and the Prometheus "
            "scrape target before reading any dollar value on this board.",
            pos(6, 30, 18, 4),
        ),
    ]
    return dashboard(
        "OpenCost allocation by namespace, team, and label",
        "finops-ext-allocation",
        "Allocation extension: precedence-aware team attribution, label slicing, and coverage.",
        panels,
        ["finops", "opencost", "allocation"],
    )


def idle_dashboard() -> dict[str, Any]:
    panels: list[dict[str, Any]] = [
        stat(
            1,
            "Idle cost per hour",
            "cluster:idle_hourly_cost:sum",
            pos(0, 0, 8, 4),
            description="Node cost minus allocated container cost. Not attributable to a namespace.",
        ),
        stat(
            2,
            "Projected idle cost per month",
            "cluster:idle_monthly_cost:sum",
            pos(8, 0, 8, 4),
            description="Idle hourly cost times 730. A run-rate projection, not an invoice.",
        ),
        stat(
            3,
            "Idle share of node cost",
            "100 * cluster:idle_share:ratio",
            pos(16, 0, 8, 4),
            unit="percent",
            decimals=1,
            steps=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 15},
                {"color": "red", "value": 30},
            ],
            description="Above 30% is a consolidation conversation, not a rightsizing one.",
        ),
        timeseries(
            4,
            "Idle cost per hour by node pool",
            [target("nodepool:idle_hourly_cost:sum", legend="{{nodepool}}")],
            pos(0, 4, 12, 8),
            description="Node cost minus allocated pod cost, grouped by karpenter.sh/nodepool.",
        ),
        timeseries(
            5,
            "Idle cost per hour by instance type",
            [target("nodetype:idle_hourly_cost:sum", legend="{{instance_type}}")],
            pos(12, 4, 12, 8),
            description="Requires the KSM node.kubernetes.io/instance-type label. Empty means the label is absent.",
        ),
        table(
            6,
            "Top namespace request overhang",
            [target("topk(12, namespace:waste_hourly_cost:sum) * 730", instant=True, fmt="table")],
            pos(0, 12, 12, 9),
            description="Requested cost minus used cost. This is waste, not idle: it belongs to a namespace.",
        ),
        timeseries(
            7,
            "Node cost vs allocated cost",
            [
                target("cluster:node_hourly_cost:sum", ref="A", legend="node cost"),
                target("cluster:allocated_hourly_cost:sum", ref="B", legend="allocated"),
            ],
            pos(12, 12, 12, 9),
            description="The vertical gap is idle capacity. A widening gap with flat traffic is a consolidation signal.",
        ),
        text(
            8,
            "Method and caveats",
            "**Idle** = `sum(node_total_hourly_cost) - sum(allocated container cost)`. It is a cluster-level "
            "property: empty node capacity has no namespace owner.\n\n"
            "**Waste** is different: it is requested cost minus used cost for a namespace that does own the "
            "pods. Do not add idle and waste together; they describe different decisions.\n\n"
            "**Used cost** is approximated by scaling requested cost with the utilization ratio. It is good "
            "enough for ranking, not for invoice reconciliation.\n\n"
            "**Action:** sustained idle is a node-pool/consolidation problem. Persistent waste is a "
            "requests-and-HPA problem.",
            pos(0, 21, 24, 7),
        ),
    ]
    return dashboard(
        "OpenCost idle cost view",
        "finops-ext-idle",
        "Idle capacity, node-pool idle, and the separate namespace request-overhang view.",
        panels,
        ["finops", "opencost", "idle"],
    )


def genai_dashboard() -> dict[str, Any]:
    panels: list[dict[str, Any]] = [
        stat(
            1,
            "GenAI monthly run-rate",
            "sum(genai:team_token_cost_monthly_usd:sum)",
            pos(0, 0, 8, 4),
            description="730-hour projection of token spend across every team on the token exporter.",
        ),
        stat(
            2,
            "Token share of compute",
            "100 * sum(genai:token_cost_hourly_usd:sum) / sum(namespace:container_total_hourly_cost:sum)",
            pos(8, 0, 8, 4),
            unit="percent",
            decimals=1,
            steps=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 25},
                {"color": "red", "value": 60},
            ],
            description="Token spend divided by allocated compute cost. Above 60% the pods are the cheap part.",
        ),
        stat(
            3,
            "Tokens per second",
            "sum(genai:tokens_per_second:sum)",
            pos(16, 0, 8, 4),
            unit="short",
            decimals=0,
            description="Input plus output token rate across all priced models.",
        ),
        timeseries(
            4,
            "Hourly token cost by model",
            [target("sum by (model) (genai:token_cost_hourly_usd:sum)", legend="{{model}}")],
            pos(0, 4, 12, 8),
            description="Priced with the exporter's price gauge, which is loaded from pricing/genai-price-list.yaml.",
        ),
        timeseries(
            5,
            "Tokens per second by model and direction",
            [
                target(
                    "sum by (model, direction) (genai:tokens_per_second:sum)",
                    legend="{{model}} / {{direction}}",
                )
            ],
            pos(12, 4, 12, 8),
            unit="short",
            description="Output tokens are usually a small share of volume and a large share of cost.",
        ),
        table(
            6,
            "Monthly cost by team and model",
            [target("sum by (team, model) (genai:token_cost_hourly_usd:sum) * 730", instant=True, fmt="table")],
            pos(0, 12, 12, 9),
            description="The per-team AI bill, split by model. Join with the allocation board for a combined total.",
        ),
        text(
            7,
            "Method and caveats",
            "**Tokens, not compute.** `genai_tokens_total` is a counter from the token exporter; "
            "`genai_token_price_usd_per_million` is a gauge loaded from `pricing/genai-price-list.yaml`. "
            "No price is hard-coded in PromQL.\n\n"
            "**Missing price means missing data.** If the price gauge is absent, the cost panels go "
            "empty instead of showing $0.00. An unpriced model must never look free.\n\n"
            "**List prices.** No cached-input, committed-use or batch discount is applied. Treat the "
            "number as a directional estimate, not an invoice.\n\n"
            "**Not covered:** fine-tuning storage, vector storage, egress, and the vector database itself.",
            pos(12, 12, 12, 9),
        ),
    ]
    return dashboard(
        "GenAI token chargeback by team and model",
        "finops-ext-genai",
        "Token-level inference cost: priced with the stated list, attributed to the same teams as compute.",
        panels,
        ["finops", "genai", "chargeback"],
    )


def main() -> int:
    outputs = {
        ROOT / "dashboards" / "allocation-by-namespace-team.json": allocation_dashboard(),
        ROOT / "dashboards" / "idle-cost.json": idle_dashboard(),
        ROOT / "dashboards" / "genai-chargeback.json": genai_dashboard(),
    }
    for path, payload in outputs.items():
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Wrote {path} ({len(payload['panels'])} panels)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
