#!/usr/bin/env python3
"""Render budget PrometheusRule and Alertmanager configuration.

Source of truth: config/budgets.yaml. The generated files are committed so a
reviewer can read them without running the generator, but they must never be
edited by hand. `--check` fails when the committed files are stale.

Design notes
------------
OpenCost cost series are gauges in USD/hour. `increase()` is therefore wrong:
it expects a counter. Daily spend is `avg_over_time(hourly_cost[1d]) * 24`.
Monthly budget utilization compares a projected 730-hour run rate against the
team budget, not calendar month-to-date actuals. Calendar MTD requires a
billing source (CUR) and is handled by the reconciliation path.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "budgets.yaml"
DEFAULT_RULES = ROOT / "kubernetes" / "prometheus" / "rules" / "budget-alerts.yaml"
DEFAULT_ALERTMANAGER = ROOT / "kubernetes" / "alertmanager" / "alertmanager-config.yaml"
DEFAULT_CRD = ROOT / "kubernetes" / "alertmanager" / "alertmanagerconfig.yaml"

TEAM_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
BUDGET_METRIC = "team:container_total_monthly_cost:attributed"
HOURLY_METRIC = "team:container_total_hourly_cost:attributed"

RULES_HEADER = """# GENERATED FILE - DO NOT EDIT.
# Source: config/budgets.yaml
# Regenerate: python scripts/render_budget_rules.py
#
# OpenCost cost series are USD/hour gauges. Daily spend is computed with
# avg_over_time(...[1d]) * 24, never with increase()."""

CRD_HEADER = """# GENERATED FILE - DO NOT EDIT.
# Source: config/budgets.yaml
# Regenerate: python scripts/render_budget_rules.py
#
# AlertmanagerConfig is namespaced and merge-safe: the Prometheus Operator
# combines it with the existing Alertmanager configuration. Apply it in the
# namespace selected by the Alertmanager CR's alertmanagerConfigSelector."""

STANDALONE_HEADER = """# GENERATED FILE - DO NOT EDIT.
# Source: config/budgets.yaml
# Regenerate: python scripts/render_budget_rules.py
#
# COMPLETE ALERTMANAGER CONFIG EXAMPLE.
# If you already run Alertmanager, do NOT replace your file with this one:
# merge the finops routes, receivers, and inhibit_rules. Replacing it will
# send unrelated alerts to the finops-null receiver.
# Requires Alertmanager >= 0.26 for the `matchers` syntax."""


class _BlockDumper(yaml.SafeDumper):
    """Use literal block scalars for multiline PromQL expressions."""


def _represent_str(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_BlockDumper.add_representer(str, _represent_str)


def _number(value: Any) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _money(value: Any) -> str:
    return f"${float(value):,.0f}"


def load_config(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("budget config must be a YAML mapping")
    for field in ("schema", "currency", "period", "teams"):
        if field not in data:
            raise ValueError(f"budget config is missing required field: {field}")
    teams = data["teams"]
    if not isinstance(teams, list) or not teams:
        raise ValueError("budget config must contain a non-empty teams list")

    seen: set[str] = set()
    for entry in teams:
        for field in ("team", "monthly_usd", "warning_pct", "critical_pct", "daily_spike"):
            if field not in entry:
                raise ValueError(f"team entry is missing {field}: {entry}")
        team = str(entry["team"])
        if not TEAM_RE.match(team):
            raise ValueError(f"team name must match {TEAM_RE.pattern}: {team!r}")
        if team in seen:
            raise ValueError(f"duplicate team: {team}")
        seen.add(team)
        if float(entry["monthly_usd"]) <= 0:
            raise ValueError(f"monthly_usd must be positive for {team}")
        if not 0 < float(entry["warning_pct"]) < float(entry["critical_pct"]):
            raise ValueError(f"require 0 < warning_pct < critical_pct for {team}")
        spike = entry["daily_spike"]
        for field in ("multiplier", "min_daily_usd", "baseline_lookback_days"):
            if field not in spike:
                raise ValueError(f"daily_spike is missing {field} for {team}")
        if float(spike["multiplier"]) <= 1:
            raise ValueError(f"daily_spike.multiplier must be > 1 for {team}")
        if float(spike["min_daily_usd"]) < 0:
            raise ValueError(f"daily_spike.min_daily_usd must be >= 0 for {team}")
        if int(spike["baseline_lookback_days"]) < 1:
            raise ValueError(f"daily_spike.baseline_lookback_days must be >= 1 for {team}")
    return data


def _rule(**kwargs: Any) -> dict[str, Any]:
    return {key: value for key, value in kwargs.items() if value is not None}


def build_prometheus_rule(config: dict[str, Any]) -> dict[str, Any]:
    currency = config["currency"]
    teams = config["teams"]

    constants = []
    recording = [
        _rule(
            record="team:budget_utilization:ratio",
            expr=f"{BUDGET_METRIC}\n/ on(team)\nteam:budget_monthly_usd:sum",
        ),
        _rule(
            record="team:budget_remaining_usd:sum",
            expr=f"team:budget_monthly_usd:sum - on(team) {BUDGET_METRIC}",
        ),
        _rule(
            record="team:budget_projected_overage_usd:sum",
            expr=f"clamp_min({BUDGET_METRIC} - on(team) team:budget_monthly_usd:sum, 0)",
        ),
        _rule(
            record="team:daily_cost_usd:sum",
            expr=f"avg_over_time({HOURLY_METRIC}[1d]) * 24",
        ),
    ]

    baseline_rules = []
    for entry in teams:
        team = entry["team"]
        lookback = int(entry["daily_spike"]["baseline_lookback_days"])
        constants.append(
            _rule(
                record="team:budget_monthly_usd:sum",
                expr=f"vector({_number(entry['monthly_usd'])})",
                labels={
                    "team": team,
                    "budget_period": config["period"],
                    "currency": currency,
                    "finops_layer": "budget",
                },
            )
        )
        baseline_rules.append(
            _rule(
                record="team:daily_cost_baseline_usd:sum",
                expr=(
                    f"avg_over_time({HOURLY_METRIC}{{team=\"{team}\"}}[{lookback}d] offset 1d) * 24"
                ),
                labels={"team": team},
            )
        )

    alerts = []
    health = []
    for entry in teams:
        team = entry["team"]
        budget = _money(entry["monthly_usd"])
        warning = float(entry["warning_pct"]) / 100.0
        critical = float(entry["critical_pct"]) / 100.0
        spike = entry["daily_spike"]
        multiplier = _number(spike["multiplier"])
        floor = _number(spike["min_daily_usd"])

        alerts.append(
            _rule(
                alert="FinOpsTeamBudgetWarning",
                expr=f'team:budget_utilization:ratio{{team="{team}"}} > {_number(warning)}',
                **{
                    "for": "6h",
                    "labels": {
                        "severity": "warning",
                        "team": team,
                        "finops_layer": "budget",
                        "budget_period": config["period"],
                    },
                    "annotations": {
                        "summary": f"Team {team} is projected to exceed {int(entry['warning_pct'])}% of its monthly budget",
                        "description": (
                            f"Projected monthly run rate is {{{{ $value | humanizePercentage }}}} of the "
                            f"{budget} budget (warning at {int(entry['warning_pct'])}%). "
                            "This is a 730-hour projection, not calendar month-to-date spend."
                        ),
                        "runbook": "docs/02-budget-alerts.md#alert-response",
                    },
                },
            )
        )
        alerts.append(
            _rule(
                alert="FinOpsTeamBudgetExceeded",
                expr=f'team:budget_utilization:ratio{{team="{team}"}} > {_number(critical)}',
                **{
                    "for": "15m",
                    "labels": {
                        "severity": "critical",
                        "team": team,
                        "finops_layer": "budget",
                        "budget_period": config["period"],
                    },
                    "annotations": {
                        "summary": f"Team {team} is projected to exceed its monthly budget",
                        "description": (
                            f"Projected monthly run rate is {{{{ $value | humanizePercentage }}}} of the "
                            f"{budget} budget. Confirm with the current CUR chargeback before acting; "
                            "this alert uses the OpenCost run rate."
                        ),
                        "runbook": "docs/02-budget-alerts.md#alert-response",
                    },
                },
            )
        )
        alerts.append(
            _rule(
                alert="FinOpsTeamDailySpendSpike",
                expr=(
                    f'(team:daily_cost_usd:sum{{team="{team}"}} > {multiplier} * '
                    f'team:daily_cost_baseline_usd:sum{{team="{team}"}})\n'
                    f"and\n"
                    f'(team:daily_cost_usd:sum{{team="{team}"}} > {floor})'
                ),
                **{
                    "for": "30m",
                    "labels": {
                        "severity": "warning",
                        "team": team,
                        "finops_layer": "budget",
                        "budget_period": "daily",
                    },
                    "annotations": {
                        "summary": f"Team {team} daily spend is above its 7-day baseline",
                        "description": (
                            f"Daily cost {{{{ printf \"%.2f\" $value }}}} USD is more than {multiplier}x the "
                            f"baseline and above the {floor} USD floor. Check for new replicas, "
                            "node scaling, or a traffic event."
                        ),
                        "runbook": "docs/02-budget-alerts.md#daily-spike",
                    },
                },
            )
        )
        health.append(
            _rule(
                alert="FinOpsBudgetMetricsStale",
                expr=f'absent(team:budget_utilization:ratio{{team="{team}"}})',
                **{
                    "for": "1h",
                    "labels": {
                        "severity": "warning",
                        "team": team,
                        "finops_layer": "budget",
                    },
                    "annotations": {
                        "summary": f"Budget metrics are missing for team {team}",
                        "description": (
                            "No budget utilization series for this team. Check OpenCost, Prometheus "
                            "recording rules, and the team label on namespaces/pods."
                        ),
                        "runbook": "docs/02-budget-alerts.md#missing-metrics",
                    },
                },
            )
        )

    return {
        "apiVersion": "monitoring.coreos.com/v1",
        "kind": "PrometheusRule",
        "metadata": {
            "name": "opencost-budget-alerts",
            "namespace": "monitoring",
            "labels": {
                "release": "kube-prometheus-stack",
                "app.kubernetes.io/part-of": "finops",
                "app.kubernetes.io/component": "budget-guardrail",
            },
        },
        "spec": {
            "groups": [
                {"name": "opencost.extension.budget.constants", "interval": "60s", "rules": constants},
                {"name": "opencost.extension.budget.recording", "interval": "60s", "rules": recording},
                {"name": "opencost.extension.budget.baseline", "interval": "60s", "rules": baseline_rules},
                {"name": "opencost.extension.budget.alerts", "interval": "60s", "rules": alerts},
                {"name": "opencost.extension.budget.health", "interval": "60s", "rules": health},
            ]
        },
    }


def _receiver_name(team: str) -> str:
    return f"team-{team}"


def _webhook(team: str) -> str:
    return f"https://alerts.example.invalid/finops/{team}"


def build_alertmanager_config(config: dict[str, Any]) -> dict[str, Any]:
    teams = [entry["team"] for entry in config["teams"]]
    team_routes = []
    for team in teams:
        team_routes.append(
            {
                "matchers": [f'team="{team}"'],
                "receiver": _receiver_name(team),
                "continue": False,
                "routes": [
                    {
                        "matchers": ['severity="critical"'],
                        "receiver": "finops-pager",
                        "continue": False,
                    }
                ],
            }
        )

    receivers = [{"name": "finops-null"}]
    receivers.append(
        {
            "name": "finops-pager",
            "webhook_configs": [
                {"url": "https://pager.example.invalid/finops", "send_resolved": True}
            ],
        }
    )
    for team in teams:
        receivers.append(
            {
                "name": _receiver_name(team),
                "webhook_configs": [{"url": _webhook(team), "send_resolved": True}],
            }
        )

    return {
        "global": {"resolve_timeout": "5m"},
        "route": {
            "receiver": "finops-null",
            "group_by": ["team", "alertname"],
            "group_wait": "30s",
            "group_interval": "5m",
            "repeat_interval": "4h",
            "routes": [
                {
                    "matchers": ['finops_layer="budget"'],
                    "receiver": "finops-null",
                    "routes": team_routes,
                }
            ],
        },
        "receivers": receivers,
        "inhibit_rules": [
            {
                "source_matchers": ['severity="critical"', 'finops_layer="budget"'],
                "target_matchers": ['severity="warning"', 'finops_layer="budget"'],
                "equal": ["team"],
            }
        ],
    }


def build_alertmanager_crd(config: dict[str, Any]) -> dict[str, Any]:
    teams = [entry["team"] for entry in config["teams"]]
    team_routes = []
    for team in teams:
        team_routes.append(
            {
                "matchers": [{"name": "team", "value": team, "matchType": "="}],
                "receiver": _receiver_name(team),
                "continue": False,
                "routes": [
                    {
                        "matchers": [{"name": "severity", "value": "critical", "matchType": "="}],
                        "receiver": "finops-pager",
                        "continue": False,
                    }
                ],
            }
        )

    receivers = [{"name": "finops-null"}]
    receivers.append(
        {
            "name": "finops-pager",
            "webhookConfigs": [
                {"url": "https://pager.example.invalid/finops", "sendResolved": True}
            ],
        }
    )
    for team in teams:
        receivers.append(
            {
                "name": _receiver_name(team),
                "webhookConfigs": [{"url": _webhook(team), "sendResolved": True}],
            }
        )

    return {
        "apiVersion": "monitoring.coreos.com/v1alpha1",
        "kind": "AlertmanagerConfig",
        "metadata": {
            "name": "finops-budgets",
            "namespace": "monitoring",
            "labels": {
                "app.kubernetes.io/part-of": "finops",
                "app.kubernetes.io/component": "budget-guardrail",
            },
        },
        "spec": {
            "route": {
                "receiver": "finops-null",
                "groupBy": ["team", "alertname"],
                "groupWait": "30s",
                "groupInterval": "5m",
                "repeatInterval": "4h",
                "routes": [
                    {
                        "matchers": [{"name": "finops_layer", "value": "budget", "matchType": "="}],
                        "receiver": "finops-null",
                        "routes": team_routes,
                    }
                ],
            },
            "receivers": receivers,
            "inhibitRules": [
                {
                    "sourceMatchers": [
                        {"name": "severity", "value": "critical", "matchType": "="},
                        {"name": "finops_layer", "value": "budget", "matchType": "="},
                    ],
                    "targetMatchers": [
                        {"name": "severity", "value": "warning", "matchType": "="},
                        {"name": "finops_layer", "value": "budget", "matchType": "="},
                    ],
                    "equal": ["team"],
                }
            ],
        },
    }


def dump_yaml(payload: dict[str, Any], header: str) -> str:
    body = yaml.dump(
        payload,
        Dumper=_BlockDumper,
        sort_keys=False,
        default_flow_style=False,
        width=1000,
        allow_unicode=False,
    )
    return header.rstrip() + "\n\n" + body


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--check", action="store_true", help="Fail if generated files are stale.")
    parser.add_argument("--rules-out", type=Path, default=DEFAULT_RULES)
    parser.add_argument("--alertmanager-out", type=Path, default=DEFAULT_ALERTMANAGER)
    parser.add_argument("--crd-out", type=Path, default=DEFAULT_CRD)
    args = parser.parse_args()

    try:
        config = load_config(args.config)
    except (ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    outputs = {
        args.rules_out: dump_yaml(build_prometheus_rule(config), RULES_HEADER),
        args.alertmanager_out: dump_yaml(build_alertmanager_config(config), STANDALONE_HEADER),
        args.crd_out: dump_yaml(build_alertmanager_crd(config), CRD_HEADER),
    }

    if args.check:
        stale = []
        for path, text in outputs.items():
            if not path.exists() or path.read_text(encoding="utf-8").replace("\r\n", "\n") != text:
                stale.append(str(path))
        if stale:
            print("stale generated files:", file=sys.stderr)
            for path in stale:
                print(f"  {path}", file=sys.stderr)
            print("run: python scripts/render_budget_rules.py", file=sys.stderr)
            return 1
        print(f"budget artifacts are current ({len(config['teams'])} teams)")
        return 0

    for path, text in outputs.items():
        _write(path, text)
        print(f"Wrote {path}")
    print(f"Rendered {len(config['teams'])} teams: {', '.join(entry['team'] for entry in config['teams'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
