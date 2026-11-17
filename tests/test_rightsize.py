from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rightsize_7d as rr  # noqa: E402


def prices() -> dict:
    return {
        "root": {
            "id": "test",
            "region": "us-east-1",
            "effective_date": "2026-11-01",
            "source": "unit test",
        },
        "rates": {"cpu_core_hour_usd": 1.0, "gib_hour_usd": 1.0},
        "node": {"type": "m6i.2xlarge", "hourly_usd": 0.384, "allocatable_vcpu": 8, "allocatable_gib": 32},
    }


def usage(cpu: float, mem_mib: float, samples: int = 168) -> dict:
    return {
        "series": [
            {
                "metric": {"namespace": "ns", "pod": "app-abc-1", "container": "c", "workload": "app"},
                "cpu_samples": [cpu] * samples,
                "mem_samples": [mem_mib * 1024 * 1024] * samples,
            }
        ],
        "window": {},
        "expected_samples": 168,
        "synthetic": True,
    }


def requests(cpu: float, mem_gib: float, has_requests: bool = True) -> dict:
    return {
        "containers": {
            ("ns", "app", "c"): {
                "cpu": cpu,
                "memory_gib": mem_gib,
                "has_requests": has_requests,
                "kind": "Deployment",
            }
        },
        "workloads": [("ns", "app")],
        "synthetic": True,
    }


class QuantityTests(unittest.TestCase):
    def test_cpu_units(self) -> None:
        self.assertAlmostEqual(rr.cpu_cores("500m"), 0.5)
        self.assertAlmostEqual(rr.cpu_cores("2"), 2.0)
        self.assertAlmostEqual(rr.cpu_cores("1000000n"), 0.001)
        self.assertEqual(rr.cpu_cores("bogus"), 0.0)

    def test_memory_units(self) -> None:
        self.assertAlmostEqual(rr.mem_gib("512Mi"), 0.5)
        self.assertAlmostEqual(rr.mem_gib("1Gi"), 1.0)
        self.assertAlmostEqual(rr.mem_gib("1024Mi"), 1.0)
        self.assertAlmostEqual(rr.mem_gib("1G"), 1000**3 / 1024**3)
        self.assertEqual(rr.mem_gib("nope"), 0.0)

    def test_percentile(self) -> None:
        values = list(range(1, 101))
        self.assertAlmostEqual(rr.percentile(values, 0.95), 95.05)
        self.assertEqual(rr.percentile([], 0.95), 0.0)
        self.assertEqual(rr.percentile([7.0], 0.5), 7.0)

    def test_round_up(self) -> None:
        self.assertAlmostEqual(rr.round_up(0.111, 0.01), 0.12)
        self.assertAlmostEqual(rr.round_up(0.1, 0.01), 0.1)
        self.assertAlmostEqual(rr.round_up(0.0, 0.01), 0.0)


class AnalyzeTests(unittest.TestCase):
    def analyze(self, usage_data: dict, request_data: dict, **overrides):
        params = dict(
            headroom=1.15,
            cpu_step=0.01,
            mem_step_gib=0.03125,
            min_cpu=0.025,
            min_mem_gib=0.0625,
            hours=730.0,
            include_low_confidence=False,
        )
        params.update(overrides)
        return rr.analyze(usage_data, request_data, prices(), **params)

    def test_reduction_savings_are_priced(self) -> None:
        result = self.analyze(usage(0.10, 100.0), requests(1.0, 1.0))
        row = result["rows"][0]
        self.assertEqual(row["action"], "reduce")
        self.assertAlmostEqual(row["recommended_cpu_cores"], 0.12)
        self.assertAlmostEqual(row["recommended_mem_gib"], 0.125)
        expected = (1.0 - 0.12) * 730 + (1.0 - 0.125) * 730
        self.assertAlmostEqual(result["summary"]["raw_monthly_savings_usd"], round(expected, 2))
        self.assertLessEqual(
            result["summary"]["node_equivalent_monthly_usd"],
            result["summary"]["raw_monthly_savings_usd"],
        )

    def test_low_confidence_is_excluded_by_default(self) -> None:
        result = self.analyze(usage(0.10, 100.0, samples=40), requests(1.0, 1.0))
        self.assertEqual(result["rows"][0]["confidence"], "low")
        self.assertFalse(result["rows"][0]["included_in_totals"])
        self.assertEqual(result["summary"]["raw_monthly_savings_usd"], 0.0)

    def test_low_confidence_can_be_included(self) -> None:
        result = self.analyze(usage(0.10, 100.0, samples=40), requests(1.0, 1.0), include_low_confidence=True)
        self.assertTrue(result["rows"][0]["included_in_totals"])
        self.assertGreater(result["summary"]["raw_monthly_savings_usd"], 0.0)

    def test_under_provisioned_is_not_fake_savings(self) -> None:
        result = self.analyze(usage(0.50, 600.0), requests(0.10, 0.10))
        row = result["rows"][0]
        self.assertEqual(row["action"], "increase")
        self.assertEqual(row["monthly_savings_usd"], 0.0)
        self.assertGreater(row["monthly_extra_usd"], 0.0)
        self.assertEqual(result["summary"]["raw_monthly_savings_usd"], 0.0)

    def test_missing_requests_is_skipped(self) -> None:
        result = self.analyze(usage(0.10, 100.0), requests(0.0, 0.0, has_requests=False))
        row = result["rows"][0]
        self.assertEqual(row["action"], "skip")
        self.assertEqual(row["reason"], "missing_request")
        self.assertEqual(result["summary"]["skip"], 1)

    def test_pod_prefix_matching_falls_back_to_workload(self) -> None:
        data = usage(0.10, 100.0)
        data["series"][0]["metric"].pop("workload")
        result = self.analyze(data, requests(1.0, 1.0))
        self.assertEqual(result["rows"][0]["workload"], "app")

    def test_node_equivalent_never_exceeds_raw(self) -> None:
        result = self.analyze(usage(0.01, 10.0), requests(20.0, 40.0))
        self.assertLessEqual(
            result["summary"]["node_equivalent_monthly_usd"],
            result["summary"]["raw_monthly_savings_usd"],
        )
        self.assertGreater(result["summary"]["node_equivalent_monthly_usd"], 0.0)
        self.assertEqual(result["node_rows"][0]["scope"], "cluster")


if __name__ == "__main__":
    unittest.main()
