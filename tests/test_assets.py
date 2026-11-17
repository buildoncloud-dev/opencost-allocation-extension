from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_assets as va  # noqa: E402


class AssetTests(unittest.TestCase):
    def test_balanced_expressions(self) -> None:
        self.assertTrue(va.balanced('sum(rate(container_cpu_usage_seconds_total{container!=""}[5m]))'))
        self.assertFalse(va.balanced("sum(rate(x[5m])"))
        self.assertFalse(va.balanced('label_replace(x, "a", "$1"'))

    def test_matcher_regex(self) -> None:
        match = va.MATCHER_RE.match('team=~"checkout|payments"')
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "team")
        self.assertEqual(match.group(2), "=~")
        self.assertEqual(match.group(3), "checkout|payments")

    def test_dashboard_json_is_parseable_and_unique(self) -> None:
        uids = set()
        for path in sorted((ROOT / "dashboards").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("uid", data)
            self.assertNotIn(data["uid"], uids)
            uids.add(data["uid"])
            ids = [panel["id"] for panel in data["panels"]]
            self.assertEqual(len(ids), len(set(ids)), path)
            variables = {item["name"] for item in data["templating"]["list"]}
            self.assertIn("DS_PROMETHEUS", variables)

    def test_price_list_matches_derivation(self) -> None:
        data = yaml.safe_load((ROOT / "pricing" / "price-list.yaml").read_text(encoding="utf-8"))
        derivation = data["derivation"]
        cpu = derivation["node_hourly_usd"] / derivation["allocatable_vcpu"] / derivation["cpu_allocatable_factor"]
        mem = derivation["node_hourly_usd"] / derivation["allocatable_gib"] / derivation["ram_allocatable_factor"]
        self.assertAlmostEqual(data["rates"]["cpu_core_hour_usd"], cpu, places=4)
        self.assertAlmostEqual(data["rates"]["gib_hour_usd"], mem, places=4)
        self.assertGreaterEqual(len(data["nodes"]), 4)

    def test_all_assets_validate(self) -> None:
        self.assertEqual(va.main(), 0)


if __name__ == "__main__":
    unittest.main()
