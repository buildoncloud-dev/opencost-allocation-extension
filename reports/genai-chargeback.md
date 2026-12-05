# GenAI token chargeback

- Window: 2026-11-05 to 2026-12-04 (30 days)
- Usage source: `scripts/generate_synthetic_genai_usage.py` — **synthetic**, not gateway telemetry
- Price list: `pricing/genai-price-list.yaml` (stated list prices, illustrative)
- Method: tokens / 1e6 x price per million, summed per team and model

## By team

| Team | Input tokens | Output tokens | Window cost | Monthly run-rate | Share |
| --- | ---: | ---: | ---: | ---: | ---: |
| payments | 53.01M | 9.88M | $100.49 | $101.89 | 33.2% |
| checkout | 126.56M | 14.14M | $76.11 | $77.16 | 25.2% |
| search | 339.94M | 18.47M | $53.56 | $54.30 | 17.7% |
| platform | 26.07M | 4.05M | $44.58 | $45.20 | 14.7% |
| identity | 29.88M | 4.77M | $18.95 | $19.21 | 6.3% |
| internal-tools | 7.54M | 1.59M | $8.85 | $8.98 | 2.9% |
| **total** | **582.99M** | **52.91M** | **$302.54** | **$306.75** | 100.0% |

## By model

| Model | Input $/1M | Output $/1M | Input tokens | Output tokens | Cost | Share |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| mid-chat | $3.00 | $15.00 | 29.57M | 10.24M | $242.25 | 80.1% |
| small-chat | $0.15 | $0.60 | 181.67M | 42.67M | $52.85 | 17.5% |
| embed | $0.02 | $0.00 | 371.75M | 0 | $7.44 | 2.5% |

## What this report says

- The largest team is **payments** at $100.49 (33.2% of token spend).
- The largest model line is **mid-chat**.
- Output tokens are 8.3% of token volume but 59.2% of token cost: output is priced several times higher than input on every chat model here, so volume is a misleading optimisation target.

## Limits

- Stated list prices, not contracted rates; no cached-input or committed-use discount.
- Token counts come from the fixture above; they are not production telemetry.
- Excludes fine-tuning storage, embeddings storage, egress and vector database cost.
- A model that is missing from the price list fails the run rather than reporting $0.00.
