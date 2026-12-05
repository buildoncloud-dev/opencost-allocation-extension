#!/usr/bin/env python3
"""Attribute GenAI token spend to teams and models.

This is the offline half of the GenAI chargeback path. It reads a token-usage
snapshot and the stated price list, and writes a per-team and per-model
attribution report. The same two inputs define the live Prometheus contract
(see kubernetes/prometheus/rules/genai.yaml), so the report and the dashboard
cannot drift apart silently.

    python scripts/genai_chargeback.py \
        --usage data/synthetic/genai_usage.json \
        --prices pricing/genai-price-list.yaml \
        --markdown reports/genai-chargeback.md \
        --csv reports/genai-chargeback.csv

Rules that the code enforces rather than assumes:
  * every model in the usage file must be priced; an unpriced model is an error,
    not a zero-dollar row;
  * output tokens for a model with no output price are accepted only when the
    price is explicitly 0.00;
  * negative token counts are rejected.

The numbers are an estimate: tokens x stated list price. They are not an
invoice, and they exclude cached-input discounts, committed-use discounts,
fine-tuning storage and egress.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DAYS_PER_MONTH = 365.0 / 12.0


@dataclass(frozen=True)
class Price:
    model: str
    input_per_million_usd: float
    output_per_million_usd: float


def load_prices(path: Path) -> dict[str, Price]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data.get("schema") != "finops.genai-price-list/v1":
        raise ValueError(f"{path}: unexpected schema {data.get('schema')!r}")
    prices: dict[str, Price] = {}
    for entry in data.get("models") or []:
        model = entry.get("id")
        if not model:
            raise ValueError(f"{path}: model entry without an id")
        if model in prices:
            raise ValueError(f"{path}: duplicate model {model}")
        prices[model] = Price(
            model=model,
            input_per_million_usd=float(entry["input_per_million_usd"]),
            output_per_million_usd=float(entry["output_per_million_usd"]),
        )
    if not prices:
        raise ValueError(f"{path}: no models priced")
    return prices


def load_usage(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError(f"{path}: no usage records")
    for record in records:
        for field in ("team", "model", "input_tokens", "output_tokens"):
            if field not in record:
                raise ValueError(f"{path}: record missing {field}: {record!r}")
        for field in ("input_tokens", "output_tokens"):
            if int(record[field]) < 0:
                raise ValueError(f"{path}: negative {field} for {record.get('team')}")
    return records, data


def cost_of(prices: dict[str, Price], model: str, input_tokens: int, output_tokens: int) -> float:
    price = prices.get(model)
    if price is None:
        raise KeyError(f"unpriced model {model!r}: add it to the price list before attributing spend")
    return (
        input_tokens / 1_000_000 * price.input_per_million_usd
        + output_tokens / 1_000_000 * price.output_per_million_usd
    )


def aggregate(records: list[dict[str, Any]], prices: dict[str, Price]) -> dict[str, Any]:
    by_team: dict[str, dict[str, float]] = defaultdict(lambda: {"input": 0.0, "output": 0.0, "usd": 0.0})
    by_model: dict[str, dict[str, float]] = defaultdict(lambda: {"input": 0.0, "output": 0.0, "usd": 0.0})
    by_team_model: dict[tuple[str, str], float] = defaultdict(float)
    total_usd = 0.0
    tokens_in = 0
    tokens_out = 0
    cost_in = 0.0
    cost_out = 0.0
    for record in records:
        inp = int(record["input_tokens"])
        out = int(record["output_tokens"])
        usd = cost_of(prices, record["model"], inp, out)
        price = prices[record["model"]]
        tokens_in += inp
        tokens_out += out
        cost_in += inp / 1_000_000 * price.input_per_million_usd
        cost_out += out / 1_000_000 * price.output_per_million_usd
        team = record["team"]
        model = record["model"]
        by_team[team]["input"] += inp
        by_team[team]["output"] += out
        by_team[team]["usd"] += usd
        by_model[model]["input"] += inp
        by_model[model]["output"] += out
        by_model[model]["usd"] += usd
        by_team_model[(team, model)] += usd
        total_usd += usd
    return {
        "by_team": by_team,
        "by_model": by_model,
        "by_team_model": by_team_model,
        "total_usd": total_usd,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_in": cost_in,
        "cost_out": cost_out,
    }


def _fmt_money(value: float) -> str:
    return f"${value:,.2f}"


def _fmt_tokens(value: float) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return f"{value:.0f}"


def render_markdown(agg: dict[str, Any], prices: dict[str, Price], usage: dict[str, Any], days: int) -> str:
    window = usage.get("window") or {}
    monthly_factor = DAYS_PER_MONTH / days if days else 1.0
    lines = [
        "# GenAI token chargeback",
        "",
        f"- Window: {window.get('start', '?')} to {window.get('end', '?')} ({days} days)",
        f"- Usage source: `{usage.get('generator', 'unknown')}`"
        + (" — **synthetic**, not gateway telemetry" if usage.get("synthetic") else ""),
        f"- Price list: `pricing/genai-price-list.yaml` (stated list prices, illustrative)",
        f"- Method: tokens / 1e6 x price per million, summed per team and model",
        "",
        "## By team",
        "",
        "| Team | Input tokens | Output tokens | Window cost | Monthly run-rate | Share |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    total = agg["total_usd"] or 1.0
    for team, row in sorted(agg["by_team"].items(), key=lambda item: item[1]["usd"], reverse=True):
        share = 100 * row["usd"] / total
        lines.append(
            f"| {team} | {_fmt_tokens(row['input'])} | {_fmt_tokens(row['output'])} | "
            f"{_fmt_money(row['usd'])} | {_fmt_money(row['usd'] * monthly_factor)} | {share:.1f}% |"
        )
    lines += [
        f"| **total** | **{_fmt_tokens(sum(r['input'] for r in agg['by_team'].values()))}** | "
        f"**{_fmt_tokens(sum(r['output'] for r in agg['by_team'].values()))}** | "
        f"**{_fmt_money(agg['total_usd'])}** | **{_fmt_money(agg['total_usd'] * monthly_factor)}** | 100.0% |",
        "",
        "## By model",
        "",
        "| Model | Input $/1M | Output $/1M | Input tokens | Output tokens | Cost | Share |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for model, row in sorted(agg["by_model"].items(), key=lambda item: item[1]["usd"], reverse=True):
        price = prices[model]
        share = 100 * row["usd"] / total
        lines.append(
            f"| {model} | ${price.input_per_million_usd:,.2f} | ${price.output_per_million_usd:,.2f} | "
            f"{_fmt_tokens(row['input'])} | {_fmt_tokens(row['output'])} | {_fmt_money(row['usd'])} | {share:.1f}% |"
        )
    top_team, top_row = max(agg["by_team"].items(), key=lambda item: item[1]["usd"])
    top_model, _ = max(agg["by_model"].items(), key=lambda item: item[1]["usd"])
    volume_share = 100 * agg["tokens_out"] / max(agg["tokens_in"] + agg["tokens_out"], 1)
    cost_share = 100 * agg["cost_out"] / max(agg["cost_in"] + agg["cost_out"], 1e-12)
    lines += [
        "",
        "## What this report says",
        "",
        f"- The largest team is **{top_team}** at {_fmt_money(top_row['usd'])} "
        f"({100 * top_row['usd'] / total:.1f}% of token spend).",
        f"- The largest model line is **{top_model}**.",
        f"- Output tokens are {volume_share:.1f}% of token volume but {cost_share:.1f}% of token cost: "
        "output is priced several times higher than input on every chat model here, so volume is a "
        "misleading optimisation target.",
        "",
        "## Limits",
        "",
        "- Stated list prices, not contracted rates; no cached-input or committed-use discount.",
        "- Token counts come from the fixture above; they are not production telemetry.",
        "- Excludes fine-tuning storage, embeddings storage, egress and vector database cost.",
        "- A model that is missing from the price list fails the run rather than reporting $0.00.",
        "",
    ]
    return "\n".join(lines)


def write_csv(path: Path, agg: dict[str, Any], prices: dict[str, Price]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["team", "model", "input_per_million_usd", "output_per_million_usd", "cost_usd"])
        for (team, model), usd in sorted(agg["by_team_model"].items(), key=lambda item: item[1], reverse=True):
            writer.writerow(
                [
                    team,
                    model,
                    f"{prices[model].input_per_million_usd:.4f}",
                    f"{prices[model].output_per_million_usd:.4f}",
                    f"{usd:.6f}",
                ]
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usage", type=Path, default=ROOT / "data" / "synthetic" / "genai_usage.json")
    parser.add_argument("--prices", type=Path, default=ROOT / "pricing" / "genai-price-list.yaml")
    parser.add_argument("--markdown", type=Path, default=ROOT / "reports" / "genai-chargeback.md")
    parser.add_argument("--csv", type=Path, default=ROOT / "reports" / "genai-chargeback.csv")
    args = parser.parse_args()

    prices = load_prices(args.prices)
    records, usage = load_usage(args.usage)
    days = int((usage.get("window") or {}).get("days") or 30)
    agg = aggregate(records, prices)

    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(agg, prices, usage, days), encoding="utf-8", newline="\n")
    write_csv(args.csv, agg, prices)
    print(
        f"{len(records)} records, {len(agg['by_team'])} teams, {len(agg['by_model'])} models, "
        f"total {_fmt_money(agg['total_usd'])} over {days} days -> {args.markdown}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
