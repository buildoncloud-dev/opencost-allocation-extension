#!/usr/bin/env python3
"""Structural validation for the extension pack.

This is deliberately not a PromQL or Alertmanager implementation. It catches
the failure modes that matter for review: unparseable assets, duplicate
recording rules, references to undefined recording rules, missing budget
coverage, broken receiver references, invalid regex matchers, and malformed
dashboards.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASELINE_RULES = ROOT.parent / "finops-eks-poc" / "kubernetes" / "opencost" / "recording-rules.yaml"

FALLBACK_BASELINE_RECORDS = {
    "namespace:container_cpu_hourly_cost:sum",
    "namespace:container_memory_hourly_cost:sum",
    "namespace:container_total_hourly_cost:sum",
    "namespace:container_total_monthly_cost:sum",
    "namespace:cpu_request_utilization:ratio",
    "namespace:memory_request_utilization:ratio",
    "team:container_total_hourly_cost:sum",
    "team:container_total_monthly_cost:sum",
    "cluster:spot_node_ratio",
    "cluster:node_hourly_cost:sum",
    "cluster:node_monthly_cost:sum",
    "namespace:idle_cpu_cores:sum",
    "namespace:idle_cost_hourly:sum",
}

RECORD_REF_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*:[A-Za-z0-9_:]*\b")
MATCHER_RE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\s*(=~|!~|=|!=)\s*"?(.*?)"?$')


def yaml_docs(path: Path) -> list[Any]:
    return [doc for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")) if doc is not None]


def balanced(expression: str) -> bool:
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    quote = None
    escaped = False
    for char in expression:
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'"):
            quote = char
        elif char in "([{":
            stack.append(char)
        elif char in ")]}":
            if not stack or stack.pop() != pairs[char]:
                return False
    return not stack and quote is None


def baseline_records() -> set[str]:
    if BASELINE_RULES.exists():
        records = set()
        for doc in yaml_docs(BASELINE_RULES):
            for group in ((doc or {}).get("spec") or {}).get("groups") or []:
                for rule in group.get("rules") or []:
                    if rule.get("record"):
                        records.add(rule["record"])
        if records:
            return records
    return set(FALLBACK_BASELINE_RECORDS)


def collect_rule_assets(errors: list[str]) -> tuple[set[str], list[dict[str, Any]]]:
    defined: set[str] = set()
    seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    alerts: list[dict[str, Any]] = []
    files = sorted(ROOT.glob("kubernetes/**/*.yaml"))
    for path in files:
        try:
            docs = yaml_docs(path)
        except yaml.YAMLError as exc:
            errors.append(f"{path}: YAML parse error: {exc}")
            continue
        for doc in docs:
            if doc.get("kind") != "PrometheusRule":
                continue
            for group in (doc.get("spec") or {}).get("groups") or []:
                name = group.get("name", "<unnamed>")
                if not name:
                    errors.append(f"{path}: rule group without a name")
                for rule in group.get("rules") or []:
                    expr = rule.get("expr", "")
                    if not expr:
                        errors.append(f"{path}: rule in {name} has no expr")
                        continue
                    if not balanced(expr):
                        errors.append(f"{path}: unbalanced delimiters in {name}: {rule.get('record') or rule.get('alert')}")
                    if rule.get("record"):
                        labels = tuple(sorted((rule.get("labels") or {}).items()))
                        key = (rule["record"], labels)
                        if key in seen:
                            errors.append(f"{path}: duplicate recording rule {rule['record']} with identical labels")
                        seen.add(key)
                        defined.add(rule["record"])
                    if rule.get("alert"):
                        alerts.append({"file": str(path), "name": rule["alert"], "expr": expr, "rule": rule})
    return defined, alerts


def check_record_references(defined: set[str], known: set[str], errors: list[str]) -> int:
    checked = 0
    for path in sorted(ROOT.glob("kubernetes/**/*.yaml")):
        try:
            docs = yaml_docs(path)
        except yaml.YAMLError:
            continue
        for doc in docs:
            if doc.get("kind") != "PrometheusRule":
                continue
            for group in (doc.get("spec") or {}).get("groups") or []:
                for rule in group.get("rules") or []:
                    for token in RECORD_REF_RE.findall(rule.get("expr", "")):
                        if token.count(":") < 2:
                            continue
                        checked += 1
                        if token not in defined and token not in known:
                            errors.append(
                                f"{path}: expression references undefined recording rule {token}"
                            )
    return checked


def check_budget(errors: list[str]) -> tuple[list[str], int]:
    config_path = ROOT / "config" / "budgets.yaml"
    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{config_path}: {exc}")
        return [], 0
    teams = [entry["team"] for entry in config.get("teams", [])]
    rules_path = ROOT / "kubernetes" / "prometheus" / "rules" / "budget-alerts.yaml"
    try:
        docs = yaml_docs(rules_path)
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{rules_path}: {exc}")
        return teams, 0

    covered: dict[str, set[str]] = {team: set() for team in teams}
    alert_count = 0
    for doc in docs:
        if doc.get("kind") != "PrometheusRule":
            continue
        for group in (doc.get("spec") or {}).get("groups") or []:
            for rule in group.get("rules") or []:
                if "increase(" in rule.get("expr", ""):
                    errors.append(f"{rules_path}: gauge-cost expression uses increase(): {rule.get('alert') or rule.get('record')}")
                alert = rule.get("alert")
                if not alert:
                    continue
                alert_count += 1
                team = (rule.get("labels") or {}).get("team")
                if team in covered:
                    covered[team].add(alert)

    required = {"FinOpsTeamBudgetWarning", "FinOpsTeamBudgetExceeded", "FinOpsTeamDailySpendSpike"}
    for team in teams:
        missing = required - covered.get(team, set())
        if missing:
            errors.append(f"budget coverage: team {team} is missing {sorted(missing)}")

    baseline_rules = []
    for doc in docs:
        for group in ((doc.get("spec") or {}).get("groups") or []):
            for rule in group.get("rules") or []:
                if rule.get("record") == "team:daily_cost_baseline_usd:sum":
                    baseline_rules.append(rule.get("expr", ""))
    if not baseline_rules or not all("offset 1d" in expr for expr in baseline_rules):
        errors.append("budget baseline: expected per-team daily baseline rules with offset 1d")
    return teams, alert_count


def _walk_standalone_route(route: dict[str, Any], receivers: set[str], errors: list[str], path: str, teams: set[str]) -> None:
    receiver = route.get("receiver")
    if receiver and receiver not in receivers:
        errors.append(f"alertmanager route {path}: unknown receiver {receiver}")
    for matcher in route.get("matchers") or []:
        match = MATCHER_RE.match(str(matcher))
        if not match:
            errors.append(f"alertmanager route {path}: invalid matcher {matcher!r}")
            continue
        name, operator, value = match.groups()
        if operator in ("=~", "!~"):
            try:
                re.compile(value)
            except re.error as exc:
                errors.append(f"alertmanager route {path}: invalid regex {value!r}: {exc}")
        if name == "team" and operator == "=":
            teams.add(value)
    for index, child in enumerate(route.get("routes") or []):
        _walk_standalone_route(child, receivers, errors, f"{path}.routes[{index}]", teams)


def _walk_crd_route(route: dict[str, Any], receivers: set[str], errors: list[str], path: str, teams: set[str]) -> None:
    receiver = route.get("receiver")
    if receiver and receiver not in receivers:
        errors.append(f"AlertmanagerConfig route {path}: unknown receiver {receiver}")
    for matcher in route.get("matchers") or []:
        if not isinstance(matcher, dict):
            errors.append(f"AlertmanagerConfig route {path}: matcher is not a mapping")
            continue
        name = matcher.get("name")
        value = str(matcher.get("value", ""))
        match_type = matcher.get("matchType", "=")
        if not name:
            errors.append(f"AlertmanagerConfig route {path}: matcher without name")
            continue
        if match_type in ("=~", "!~"):
            try:
                re.compile(value)
            except re.error as exc:
                errors.append(f"AlertmanagerConfig route {path}: invalid regex {value!r}: {exc}")
        if name == "team" and match_type == "=":
            teams.add(value)
    for index, child in enumerate(route.get("routes") or []):
        _walk_crd_route(child, receivers, errors, f"{path}.routes[{index}]", teams)


def check_alertmanager(teams: list[str], errors: list[str]) -> None:
    expected = set(teams)

    standalone_path = ROOT / "kubernetes" / "alertmanager" / "alertmanager-config.yaml"
    try:
        docs = yaml_docs(standalone_path)
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{standalone_path}: {exc}")
        docs = []
    if docs:
        doc = docs[0]
        receivers = {receiver.get("name") for receiver in doc.get("receivers") or []}
        if None in receivers:
            errors.append(f"{standalone_path}: receiver without a name")
        root_route = doc.get("route") or {}
        if root_route.get("receiver") not in receivers:
            errors.append(f"{standalone_path}: root route receiver is undefined")
        found: set[str] = set()
        _walk_standalone_route(root_route, receivers, errors, "root", found)
        missing = expected - found
        if missing:
            errors.append(f"{standalone_path}: no team route for {sorted(missing)}")
        if "inhibit_rules" not in doc:
            errors.append(f"{standalone_path}: missing inhibit_rules")

    crd_path = ROOT / "kubernetes" / "alertmanager" / "alertmanagerconfig.yaml"
    try:
        crd_docs = yaml_docs(crd_path)
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{crd_path}: {exc}")
        crd_docs = []
    if crd_docs:
        doc = crd_docs[0]
        if doc.get("kind") != "AlertmanagerConfig":
            errors.append(f"{crd_path}: expected kind AlertmanagerConfig")
        spec = doc.get("spec") or {}
        receivers = {receiver.get("name") for receiver in spec.get("receivers") or []}
        root_route = spec.get("route") or {}
        if root_route.get("receiver") not in receivers:
            errors.append(f"{crd_path}: root route receiver is undefined")
        found = set()
        _walk_crd_route(root_route, receivers, errors, "root", found)
        missing = expected - found
        if missing:
            errors.append(f"{crd_path}: no team route for {sorted(missing)}")
        if "inhibitRules" not in spec:
            errors.append(f"{crd_path}: missing inhibitRules")


def check_price_list(errors: list[str]) -> None:
    path = ROOT / "pricing" / "price-list.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{path}: {exc}")
        return
    for field in ("id", "region", "effective_date", "source", "rates", "nodes", "derivation"):
        if field not in data:
            errors.append(f"{path}: missing {field}")
    nodes = data.get("nodes") or []
    if len(nodes) < 4:
        errors.append(f"{path}: expected at least 4 node types, found {len(nodes)}")
    derivation = data.get("derivation") or {}
    rates = data.get("rates") or {}
    try:
        cpu_expected = float(derivation["node_hourly_usd"]) / (
            float(derivation["allocatable_vcpu"]) * float(derivation["cpu_allocatable_factor"])
        )
        mem_expected = float(derivation["node_hourly_usd"]) / (
            float(derivation["allocatable_gib"]) * float(derivation["ram_allocatable_factor"])
        )
        if abs(float(rates["cpu_core_hour_usd"]) - cpu_expected) > 1e-4:
            errors.append(f"{path}: cpu_core_hour_usd does not match the stated derivation")
        if abs(float(rates["gib_hour_usd"]) - mem_expected) > 1e-4:
            errors.append(f"{path}: gib_hour_usd does not match the stated derivation")
    except (KeyError, TypeError, ValueError) as exc:
        errors.append(f"{path}: invalid derivation values: {exc}")


def check_dashboards(errors: list[str]) -> int:
    seen_uids: set[str] = set()
    count = 0
    for path in sorted((ROOT / "dashboards").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{path}: {exc}")
            continue
        count += 1
        uid = data.get("uid")
        if not uid:
            errors.append(f"{path}: missing uid")
        elif uid in seen_uids:
            errors.append(f"{path}: duplicate dashboard uid {uid}")
        seen_uids.add(uid)
        if not data.get("title"):
            errors.append(f"{path}: missing title")
        variables = {item.get("name") for item in (data.get("templating") or {}).get("list") or []}
        if "DS_PROMETHEUS" not in variables:
            errors.append(f"{path}: missing DS_PROMETHEUS template variable")
        panel_ids: set[int] = set()
        for panel in data.get("panels") or []:
            panel_id = panel.get("id")
            if panel_id is None:
                errors.append(f"{path}: panel without id ({panel.get('title')})")
            elif panel_id in panel_ids:
                errors.append(f"{path}: duplicate panel id {panel_id}")
            panel_ids.add(panel_id)
            if not panel.get("gridPos"):
                errors.append(f"{path}: panel {panel.get('title')} has no gridPos")
            if panel.get("type") == "text":
                continue
            for target in panel.get("targets") or []:
                expr = target.get("expr")
                if not expr:
                    errors.append(f"{path}: panel {panel.get('title')} has an empty target")
                elif not balanced(expr):
                    errors.append(f"{path}: panel {panel.get('title')} has unbalanced expr")
                datasource = (target.get("datasource") or {}).get("uid")
                if datasource != "${DS_PROMETHEUS}":
                    errors.append(f"{path}: panel {panel.get('title')} does not use DS_PROMETHEUS")
    return count


def check_json_data(errors: list[str]) -> int:
    count = 0
    for path in sorted((ROOT / "data").glob("**/*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"{path}: {exc}")
        else:
            count += 1
    return count


def main() -> int:
    errors: list[str] = []
    defined, alerts = collect_rule_assets(errors)
    known = baseline_records()
    references = check_record_references(defined, known, errors)
    teams, alert_count = check_budget(errors)
    check_alertmanager(teams, errors)
    check_price_list(errors)
    dashboards = check_dashboards(errors)
    json_files = check_json_data(errors)

    if errors:
        print(f"FAIL: {len(errors)} issue(s)")
        for error in errors:
            print(f"  - {error}")
        return 1

    print(
        "PASS: assets valid "
        f"({len(defined)} unique recording rules, {alert_count} budget alerts, {len(teams)} teams, "
        f"{dashboards} dashboards, {json_files} JSON data files, {references} record references)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
