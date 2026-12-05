#!/usr/bin/env python3
"""Generate the synthetic GenAI token-usage fixture.

The extension pack has no live inference gateway, so the chargeback report needs
a reproducible input. This script writes a fixed-seed, clearly labelled synthetic
dataset: 30 days, the six teams that appear in config/budgets.yaml, and the three
models in pricing/genai-price-list.yaml.

    python scripts/generate_synthetic_genai_usage.py

The output is an input fixture, not evidence. Every number in
reports/genai-chargeback.* is computed from it by scripts/genai_chargeback.py.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEAMS = ["checkout", "payments", "search", "identity", "platform", "internal-tools"]
MODELS = ["small-chat", "mid-chat", "embed"]

# Rough daily token volume per team and model: (input_tokens, output_tokens).
# Embedding models have no output tokens. Values are illustrative volumes only.
BASE_VOLUME = {
    "checkout": {"small-chat": (1_800_000, 420_000), "mid-chat": (260_000, 90_000), "embed": (2_400_000, 0)},
    "payments": {"small-chat": (900_000, 210_000), "mid-chat": (410_000, 140_000), "embed": (600_000, 0)},
    "search": {"small-chat": (2_600_000, 610_000), "mid-chat": (120_000, 40_000), "embed": (9_500_000, 0)},
    "identity": {"small-chat": (700_000, 150_000), "mid-chat": (60_000, 20_000), "embed": (300_000, 0)},
    "platform": {"small-chat": (300_000, 80_000), "mid-chat": (180_000, 65_000), "embed": (450_000, 0)},
    "internal-tools": {"small-chat": (150_000, 45_000), "mid-chat": (30_000, 12_000), "embed": (90_000, 0)},
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "synthetic" / "genai_usage.json")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--end", default="2026-12-04")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    end = dt.date.fromisoformat(args.end)
    records = []
    for offset in range(args.days - 1, -1, -1):
        day = end - dt.timedelta(days=offset)
        weekday_factor = 0.75 if day.weekday() >= 5 else 1.0
        for team in TEAMS:
            for model in MODELS:
                base_in, base_out = BASE_VOLUME[team][model]
                jitter = rng.uniform(0.82, 1.18)
                records.append(
                    {
                        "date": day.isoformat(),
                        "team": team,
                        "namespace": team,
                        "model": model,
                        "input_tokens": int(base_in * weekday_factor * jitter),
                        "output_tokens": int(base_out * weekday_factor * jitter),
                    }
                )

    payload = {
        "schema": "finops.genai-usage/v1",
        "synthetic": True,
        "generator": "scripts/generate_synthetic_genai_usage.py",
        "seed": args.seed,
        "window": {"start": records[0]["date"], "end": records[-1]["date"], "days": args.days},
        "note": (
            "Synthetic token volumes for the chargeback demo. Not telemetry from a real "
            "gateway; do not quote these as measured production usage."
        ),
        "records": records,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({len(records)} records, {args.days} days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
