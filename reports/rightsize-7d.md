# Rightsizing report: requests vs 7-day p95 usage

> **SYNTHETIC INPUT.** This report was produced from generated data in
> `data/synthetic/`. It demonstrates the method and must not be used as a
> forecast for a real cluster.

## Inputs

- Usage: `data\synthetic\prom_usage_7d.json`
- Requests: `data\synthetic\workloads_requests.json`
- Window: `2026-11-10T00:00:00Z` to `2026-11-17T00:00:00Z` (step 3600s, expected 168 samples)
- Price list: `finops-use1-2026-11` (us-east-1, effective 2026-11-01)
- Rates: $0.031611/core-hour, $0.004237/GiB-hour
- Node basis: m6i.2xlarge at $0.384/hour (8 vCPU, 32 GiB allocatable)
- Method: p95 over the window, headroom x1.15, CPU floor 0.025 cores, memory floor 0.0625 GiB

## Summary

| Metric | Value |
|---|---|
| Containers in usage data | 10 |
| Priced and included | 9 |
| Reductions | 8 |
| Increases | 1 |
| Holds | 0 |
| Skipped (no request) | 1 |
| Low-confidence rows | 0 |
| Request-delta savings (upper bound) | $114.10/mo |
| Node-equivalent realizable (conservative) | $0.00/mo |
| Cost of recommended increases | $3.16/mo |
| Net request-delta view | $110.94/mo |

The request-delta number is the list-price value of lower requests. It is not
cash until capacity is actually removed. The node-equivalent number is a
cluster-level whole-node estimate and is the number to use in a business case.
A zero there means the freed requests do not cover a complete node yet.

## Recommendations

| Namespace | Workload | Container | CPU req | CPU p95 | CPU rec | Mem req GiB | Mem p95 GiB | Mem rec GiB | Action | Saving/mo |
|---|---|---|---|---|---|---|---|---|---|---|
| search | search-api | api | 1.500 | 0.377 | 0.440 | 3.000 | 1.113 | 1.281 | reduce | $29.78 |
| payments | payments-api | api | 2.000 | 0.943 | 1.090 | 2.000 | 1.270 | 1.469 | reduce | $22.64 |
| search | search-indexer | indexer | 2.000 | 1.102 | 1.270 | 4.000 | 3.246 | 3.750 | reduce | $17.62 |
| checkout | checkout-api | api | 1.000 | 0.294 | 0.340 | 1.000 | 0.426 | 0.500 | reduce | $16.78 |
| identity | identity-api | api | 0.500 | 0.020 | 0.030 | 0.500 | 0.091 | 0.125 | reduce | $12.01 |
| observability | prometheus | prometheus | 1.000 | 0.574 | 0.670 | 2.000 | 1.618 | 1.875 | reduce | $8.00 |
| checkout | checkout-worker | worker | 0.500 | 0.219 | 0.260 | 0.500 | 0.265 | 0.312 | reduce | $6.12 |
| payments | payments-ledger | ledger | 0.250 | 0.172 | 0.200 | 0.250 | 0.217 | 0.250 | reduce | $1.15 |
| payments | payments-api | sidecar | 0.100 | 0.188 | 0.220 | 0.125 | 0.192 | 0.250 | increase | $0.00 |

## Node-equivalent view

Whole nodes removable = `min(floor(total CPU delta / node vCPU), floor(total memory delta / node GiB))`. This is deliberately conservative: a partial node cannot be removed, and requests do not bin-pack perfectly. If the value is zero, the request reduction is real but not yet cash.

| Scope | CPU delta | Mem delta GiB | Nodes removable | Node cost/mo | Raw value/mo | Realizable/mo |
|---|---|---|---|---|---|---|
| cluster | 4.450 | 3.688 | 0 | $0.00 | $114.10 | $0.00 |

## Excluded from totals

| Namespace | Workload | Container | Action | Reason | CPU samples | Mem samples |
|---|---|---|---|---|---|---|
| internal-tools | wiki | wiki | skip | missing_request | 101 | 101 |

## Method

1. Read CPU cores and memory working-set bytes from Prometheus range queries.
2. Take p95 over the 7-day window per container. p95 resists hourly spikes while
   still reflecting real peaks, unlike an average.
3. Multiply p95 by headroom, apply a minimum floor, and round up to a scheduling
   increment. This produces a target request, not a limit.
4. Price the difference between the current request and the target using the
   stated price list. Reductions produce savings; increases are costed separately.
5. Estimate node-equivalent reclaim per namespace, capped at the request-delta
   value so the conservative number can never exceed the theoretical one.

## Caveats

- p95 can under-size bursty workloads that scale in seconds. Check HPA behavior
  and startup CPU before applying recommendations to latency-critical services.
- Requests drive scheduling; lowering them without node consolidation only
  creates slack, not savings. Karpenter consolidation or node-group scale-down
  must actually remove capacity.
- Prices are illustrative list prices. Replace them with CUR-backed effective
  rates before using this report for chargeback.
- Low-confidence rows (sparse or missing samples) are excluded by default; pass
  `--include-low-confidence` to include them.
- The script never mutates a cluster and does not verify that a recommendation
  was applied.

## Assumptions

- Headroom multiplier: 1.15
- CPU floor: 0.025 cores; memory floor: 0.0625 GiB
- Rounding: CPU 0.01 cores; memory 0.03125 GiB
- Hours per month: 730.0
- Price source: AWS public on-demand list prices, us-east-1, Linux/x86, 2026-11-01 snapshot. Illustrative only; not a quote and not a contracted rate.
