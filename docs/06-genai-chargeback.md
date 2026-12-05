# GenAI token chargeback

OpenCost attributes compute. It has no idea that a namespace spent $600 on
inference tokens last month, because tokens are not CPU-seconds. This document
describes the second cost axis in the extension pack: **model and token
attribution**, priced with a stated list, attributed to the same teams the
compute side already uses.

Two consumers, one price list:

| Path | Input | Output | Runs |
| --- | --- | --- | --- |
| Offline report | `data/synthetic/genai_usage.json` (or a gateway export in the same shape) | `reports/genai-chargeback.md` + `.csv` | `python scripts/genai_chargeback.py` |
| Live monitoring | `genai_tokens_total` counter + `genai_token_price_usd_per_million` gauge | recorded rules + dashboard + one alert | Prometheus with the rules in `kubernetes/prometheus/rules/genai.yaml` |

## The metric contract

The pack assumes a token-counting exporter sitting in front of the inference
gateway (LiteLLM, Envoy AI Gateway, vLLM metrics, or a small custom exporter):

```text
genai_tokens_total{namespace, team, model, direction}   counter
genai_token_price_usd_per_million{model, direction}     gauge
```

`direction` is `input` or `output`. `model` must match an `id` in
`pricing/genai-price-list.yaml`. The exporter publishes prices from that file, so
the PromQL never hard-codes a rate and a price change is a ConfigMap change, not
a rule rewrite.

If the price gauge is absent the cost rules yield no series. That is deliberate:
a missing price must look like missing data, never like $0.00 of spend. The
offline script applies the same rule and exits non-zero on an unpriced model.

## Recording rules

| Record | Meaning |
| --- | --- |
| `genai:tokens_per_second:sum` | token rate by namespace, team, model, direction |
| `genai:token_cost_hourly_usd:sum` | USD/hour by namespace, team, model |
| `genai:team_token_cost_monthly_usd:sum` | 730-hour projection by team |
| `genai:share_of_namespace_cost:ratio` | token spend / allocated compute cost per namespace |

`GenAITeamSpendSpike` fires when a team's hourly token cost exceeds 3x its own
cost 24 hours earlier for 30 minutes. The multiplier is an example: retune it
against the team budget rather than treating 3x as a standard.

## Price list

`pricing/genai-price-list.yaml` states USD per **one million tokens**, split by
direction, for three illustrative models (`small-chat`, `mid-chat`, `embed`).
Input and output are separate prices because a chat model typically charges 4-5x
more for output; a report that averages them is wrong by a wide margin on
output-heavy workloads.

The prices are labelled illustrative and are not a quote. Embedding models carry
an explicit `output_per_million_usd: 0.00`, not a missing field, so a zero is
distinguishable from an omission.

## Offline report

```bash
python scripts/generate_synthetic_genai_usage.py     # fixed-seed fixture, 30 days, 6 teams
python scripts/genai_chargeback.py                   # writes reports/genai-chargeback.{md,csv}
python -m unittest discover -s tests -v              # includes tests/test_genai_chargeback.py
```

`reports/genai-chargeback.md` is generated; do not hand-edit it. It carries the
window, the usage source (and the word "synthetic" when the fixture is used), the
per-team table with a monthly run-rate, the per-model table with both unit
prices, and a limits section.

Monthly run-rate is `window_cost x (365/12) / window_days`. It is a projection at
constant volume, not a forecast.

## What this adds to the requirement matrix

The original six requirements covered labels, idle, budgets, rightsizing, AWS
reconciliation and baseline preservation. None of them priced tokens. Requirement
7 in `STATUS.md` is this path: model- and token-level attribution with the same
team dimension as the compute side, so one team total can carry both halves.

Typical uses:

- **Showback**: `genai:team_token_cost_monthly_usd:sum` next to
  `team:container_total_monthly_cost:attributed` gives a per-team AI bill.
- **Unit economics**: cost per 1,000 requests, once request counts are on the
  same labels.
- **Regression guard**: an alert on 3x hourly cost catches a retry loop or an
  accidental model upgrade within the hour, not at month end.

## Limits, stated plainly

- **List prices only.** No cached-input discount, no committed-use discount, no
  batch discount. Contracted rates will differ.
- **Tokens are counted, not metered.** The exporter's counter is trusted; a
  dropped scrape understates cost.
- **No storage or egress.** Fine-tuning storage, embedding vector storage, vector
  database compute and egress are outside this path.
- **Synthetic fixture.** `data/synthetic/genai_usage.json` is generated with a
  fixed seed for reproducibility. It is not production telemetry and no number
  from it should be quoted as measured usage.
- **Not loaded into a live cluster in this build.** Rules are validated
  structurally by `scripts/validate_assets.py`; `promtool` requires Docker, which
  was not running in this environment. The offline report and its unit tests are
  the executed evidence.
