#!/usr/bin/env python3
"""Unit tests for the GenAI token chargeback path.

The arithmetic is trivial; the failure modes are not. These tests pin the three
that matter: a model missing from the price list must fail loudly, output tokens
must be priced separately from input tokens, and the report totals must equal the
sum of their parts.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import genai_chargeback as gc  # noqa: E402


class PriceListTest(unittest.TestCase):
    def test_price_list_parses_and_covers_every_used_model(self) -> None:
        prices = gc.load_prices(ROOT / "pricing" / "genai-price-list.yaml")
        self.assertIn("small-chat", prices)
        records, _ = gc.load_usage(ROOT / "data" / "synthetic" / "genai_usage.json")
        used = {record["model"] for record in records}
        self.assertEqual(set(), used - set(prices), "usage references a model with no price")

    def test_embedding_output_price_is_zero_not_missing(self) -> None:
        prices = gc.load_prices(ROOT / "pricing" / "genai-price-list.yaml")
        self.assertEqual(0.0, prices["embed"].output_per_million_usd)


class CostTest(unittest.TestCase):
    def setUp(self) -> None:
        self.prices = {
            "chat": gc.Price("chat", input_per_million_usd=3.0, output_per_million_usd=15.0),
            "embed": gc.Price("embed", input_per_million_usd=0.02, output_per_million_usd=0.0),
        }

    def test_input_and_output_are_priced_separately(self) -> None:
        cost = gc.cost_of(self.prices, "chat", 1_000_000, 0)
        self.assertAlmostEqual(3.0, cost, places=6)
        cost = gc.cost_of(self.prices, "chat", 0, 1_000_000)
        self.assertAlmostEqual(15.0, cost, places=6)

    def test_small_volume_matches_hand_calculation(self) -> None:
        # 250k input at $3/1M = $0.75; 40k output at $15/1M = $0.60
        self.assertAlmostEqual(1.35, gc.cost_of(self.prices, "chat", 250_000, 40_000), places=6)

    def test_unpriced_model_fails_instead_of_reporting_zero(self) -> None:
        with self.assertRaises(KeyError):
            gc.cost_of(self.prices, "not-in-list", 1_000, 1_000)

    def test_negative_tokens_rejected(self) -> None:
        path = ROOT / "data" / "synthetic" / "genai_usage.json"
        records, _ = gc.load_usage(path)
        records[0]["input_tokens"] = -1
        tmp = path.parent / "_bad_usage.json"
        try:
            import json

            tmp.write_text(json.dumps({"records": records}), encoding="utf-8")
            with self.assertRaises(ValueError):
                gc.load_usage(tmp)
        finally:
            tmp.unlink(missing_ok=True)


class AggregateTest(unittest.TestCase):
    def test_totals_equal_sum_of_parts(self) -> None:
        prices = {
            "a": gc.Price("a", 1.0, 2.0),
            "b": gc.Price("b", 0.5, 1.0),
        }
        records = [
            {"team": "t1", "model": "a", "input_tokens": 1_000_000, "output_tokens": 1_000_000},
            {"team": "t1", "model": "b", "input_tokens": 2_000_000, "output_tokens": 0},
            {"team": "t2", "model": "b", "input_tokens": 0, "output_tokens": 1_000_000},
        ]
        agg = gc.aggregate(records, prices)
        self.assertAlmostEqual(4.0, agg["by_team"]["t1"]["usd"], places=6)  # 1 + 2 + 1
        self.assertAlmostEqual(1.0, agg["by_team"]["t2"]["usd"], places=6)
        self.assertAlmostEqual(5.0, agg["total_usd"], places=6)
        self.assertAlmostEqual(
            agg["total_usd"], sum(agg["by_model"][m]["usd"] for m in agg["by_model"]), places=6
        )

    def test_report_renders_every_team_and_model(self) -> None:
        prices = gc.load_prices(ROOT / "pricing" / "genai-price-list.yaml")
        records, usage = gc.load_usage(ROOT / "data" / "synthetic" / "genai_usage.json")
        agg = gc.aggregate(records, prices)
        markdown = gc.render_markdown(agg, prices, usage, int(usage["window"]["days"]))
        for team in agg["by_team"]:
            self.assertIn(team, markdown)
        for model in agg["by_model"]:
            self.assertIn(model, markdown)
        self.assertIn("synthetic", markdown)


if __name__ == "__main__":
    unittest.main()
