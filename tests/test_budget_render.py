from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import render_budget_rules as render  # noqa: E402


class BudgetRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = render.load_config(ROOT / "config" / "budgets.yaml")
        cls.rule = render.build_prometheus_rule(cls.config)
        cls.standalone = render.build_alertmanager_config(cls.config)
        cls.crd = render.build_alertmanager_crd(cls.config)

    def all_rules(self):
        for group in self.rule["spec"]["groups"]:
            for rule in group["rules"]:
                yield rule

    def test_every_team_has_all_budget_alerts(self) -> None:
        required = {"FinOpsTeamBudgetWarning", "FinOpsTeamBudgetExceeded", "FinOpsTeamDailySpendSpike"}
        covered: dict[str, set[str]] = {entry["team"]: set() for entry in self.config["teams"]}
        for rule in self.all_rules():
            alert = rule.get("alert")
            team = (rule.get("labels") or {}).get("team")
            if alert in required and team in covered:
                covered[team].add(alert)
        for team, alerts in covered.items():
            self.assertEqual(alerts, required, team)

    def test_gauges_never_use_increase(self) -> None:
        for rule in self.all_rules():
            self.assertNotIn("increase(", rule.get("expr", ""), rule.get("alert") or rule.get("record"))

    def test_daily_baseline_supports_per_team_lookback(self) -> None:
        baselines = [
            rule["expr"]
            for rule in self.all_rules()
            if rule.get("record") == "team:daily_cost_baseline_usd:sum"
        ]
        self.assertEqual(len(baselines), len(self.config["teams"]))
        for expr in baselines:
            self.assertIn("avg_over_time", expr)
            self.assertIn("offset 1d", expr)
            self.assertIn("* 24", expr)

    def test_budget_constants_are_labeled_per_team(self) -> None:
        constants = [
            rule
            for rule in self.all_rules()
            if rule.get("record") == "team:budget_monthly_usd:sum"
        ]
        self.assertEqual(len(constants), len(self.config["teams"]))
        self.assertEqual(len({rule["labels"]["team"] for rule in constants}), len(constants))
        for rule in constants:
            self.assertTrue(rule["expr"].startswith("vector("))

    def test_standalone_receivers_and_routes_resolve(self) -> None:
        receivers = {receiver["name"] for receiver in self.standalone["receivers"]}
        self.assertIn(self.standalone["route"]["receiver"], receivers)

        def walk(route):
            self.assertIn(route.get("receiver", self.standalone["route"]["receiver"]), receivers)
            for child in route.get("routes") or []:
                walk(child)

        walk(self.standalone["route"])
        team_receivers = {
            receiver["name"] for receiver in self.standalone["receivers"] if receiver["name"].startswith("team-")
        }
        self.assertEqual(len(team_receivers), len(self.config["teams"]))

    def test_crd_uses_structured_matchers(self) -> None:
        self.assertEqual(self.crd["kind"], "AlertmanagerConfig")
        matches = self.crd["spec"]["route"]["routes"][0]["matchers"]
        self.assertEqual(matches[0]["name"], "finops_layer")
        self.assertEqual(matches[0]["matchType"], "=")

    def test_yaml_round_trip(self) -> None:
        text = render.dump_yaml(self.rule, render.RULES_HEADER)
        parsed = yaml.safe_load(text)
        self.assertEqual(parsed["kind"], "PrometheusRule")
        self.assertTrue(text.startswith("# GENERATED FILE"))

    def test_duplicate_team_is_rejected(self) -> None:
        config = {
            "schema": "finops.budgets/v1",
            "currency": "USD",
            "period": "monthly",
            "teams": [
                {
                    "team": "checkout",
                    "monthly_usd": 10,
                    "warning_pct": 80,
                    "critical_pct": 100,
                    "daily_spike": {"multiplier": 1.5, "min_daily_usd": 1, "baseline_lookback_days": 7},
                },
                {
                    "team": "checkout",
                    "monthly_usd": 10,
                    "warning_pct": 80,
                    "critical_pct": 100,
                    "daily_spike": {"multiplier": 1.5, "min_daily_usd": 1, "baseline_lookback_days": 7},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "budgets.yaml"
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            with self.assertRaises(ValueError):
                render.load_config(path)


if __name__ == "__main__":
    unittest.main()
