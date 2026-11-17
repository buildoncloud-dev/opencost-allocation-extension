# Rightsizing on 7-day usage

The baseline ships a VPA-based report (`scripts/rightsize_report.py`) that
compares current requests with VPA targets. That is useful when VPA is already
running, but it answers a different question: "what does the recommender think?"
This extension adds a usage-based report: **what did the workload actually use
over the last seven days, and what would a defensible request be?**

Both reports are read-only. Neither changes a workload.

## Inputs

| Input | Flag | Shape |
|---|---|---|
| Usage | `--usage` | Combined Prometheus range-query JSON: `queries.cpu_cores` and `queries.memory_bytes` |
| Requests | `--requests` | `kubectl get deploy,statefulset -A -o json` (a `List` with `items`) |
| Prices | `--prices` | `pricing/price-list.yaml` |

The usage JSON can be produced live by `scripts/collect_usage_7d.py` or by the
deterministic generator in `scripts/generate_synthetic_usage.py`.

```bash
# Read-only collection from a port-forwarded Prometheus
kubectl -n observability port-forward svc/prometheus 9090:9090
python scripts/collect_usage_7d.py --prom-url http://127.0.0.1:9090 --execute \
  --out data/prom_usage_7d.json

# Report
python scripts/rightsize_7d.py \
  --usage data/prom_usage_7d.json \
  --requests data/requests.json \
  --prices pricing/price-list.yaml \
  --out reports/rightsize-7d.csv \
  --markdown reports/rightsize-7d.md
```

`collect_usage_7d.py` defaults to a dry run. It only issues GET requests and
cannot mutate a cluster. Pass `--execute` explicitly.

## Method

1. **Collect** CPU cores (`rate(container_cpu_usage_seconds_total[5m])`) and
   memory working set bytes per `(namespace, pod, container)`.
2. **Map pods to workloads.** Prefer the `workload` label if present. Otherwise
   match the pod name to the longest Deployment/StatefulSet name in the same
   namespace that prefixes it. This is best-effort and is recorded in the CSV.
3. **Take p95** over the window per container. p95 resists hourly spikes while
   still reflecting real peaks. An average would recommend requests that are too
   low; a maximum would preserve the over-provisioning you are trying to remove.
4. **Recommend a target request**:

   ```text
   target = round_up(max(p95 x headroom, floor), step)
   ```

   Defaults: headroom 1.15, CPU floor 25m, memory floor 64Mi, CPU step 10m,
   memory step 32Mi.
5. **Price the delta** using the stated price list.
6. **Estimate whole-node reclaim** separately, because requests are not cash.

## Two savings numbers

### Request-delta value (upper bound)

```text
saving = max(current_cpu - target_cpu, 0) x cpu_core_hour_usd x 730
       + max(current_mem - target_mem, 0) x gib_hour_usd x 730
```

This is the list-price value of the requests you would stop reserving. It is not
cash until capacity is removed.

### Node-equivalent realizable (conservative)

```text
nodes_removable = min(
  floor(total_cpu_delta / node_allocatable_vcpu),
  floor(total_mem_delta / node_allocatable_gib)
)
node_cost = nodes_removable x node_hourly_usd x 730
realizable = min(node_cost, request_delta_value)
```

Why floor, not ceil: a partial node cannot be removed. Why the minimum of CPU
and memory: both must fit on the remaining nodes. Why cluster-level, not
per-namespace: nodes are shared; per-namespace node counts overstate what can be
removed.

If `nodes_removable` is zero, `realizable` is zero even when the request-delta
value is positive. That is the honest answer for a cluster that cannot yet drop a
node. The report says so instead of presenting a savings number that finance
cannot find in the bill.

## Price list

`pricing/price-list.yaml` states the rates and their derivation:

```text
cpu_core_hour_usd = 0.384 / 8 vCPU / 1.52 allocatable factor = 0.031611
gib_hour_usd      = 0.384 / 32 GiB / 2.83 allocatable factor = 0.004237
```

These match `finops-eks-poc/docs/assumptions.md`. The catalog includes m6i.large
through m6i.4xlarge for the node-equivalent calculation. The report prints the
price list id, effective date, and source every time.

These are illustrative public list prices. Replace them with CUR-backed
effective rates before using the report for chargeback.

## Synthetic result

The committed report is generated from seed 20261117, 168 hourly points, and 10
containers across the baseline namespaces. It is intentionally mixed: steady,
diurnal, spiky, rising, near-idle, sparse, over-provisioned, tight, and
under-provisioned workloads.

| Metric | Value |
|---|---:|
| Containers in usage data | 10 |
| Priced and included | 9 |
| Reductions | 8 |
| Increases | 1 (payments-api sidecar) |
| Skipped | 1 (wiki has no requests) |
| Low-confidence rows | 0 |
| Request-delta savings | $114.10/mo |
| Node-equivalent realizable | $0.00/mo |
| Cost of recommended increases | $3.16/mo |
| Net request-delta view | $110.94/mo |

The zero node-equivalent result is the point of the method. The fixture frees
about 4.4 vCPU and 3.7 GiB of requests, which does not cover an 8 vCPU / 32 GiB
node. The request reduction is real, but it is not cash until consolidation
removes a node.

The skipped row is deliberate: `internal-tools/wiki` has no requests at all, so
it cannot be priced. It is reported rather than silently dropped.

## Workflow

1. Collect a full 7-day window. Shorter windows produce low-confidence rows and
   are excluded from totals by default.
2. Review the top reductions. Check HPA behavior, startup CPU, and latency SLOs
   before touching a tier-1 service.
3. Open one pull request per team, not one giant PR. Include the report row and
   the reason for the target.
4. Apply the request change and watch p95 and throttling for a week.
5. Measure the node count. If it did not change, the request-delta value was
   theoretical.
6. Re-run the report monthly. A request that was right last month may not be
   right after a release.

## Caveats

- **p95 can under-size bursty workloads.** A 30-second spike during a deploy may
  not move an hourly p95. Check HPA and startup behavior separately.
- **Requests are not limits.** Lowering a request does not cap usage. It changes
  scheduling and eviction risk.
- **Requests are not cash.** Node consolidation, Karpenter consolidation, or a
  node-group scale-down must actually remove capacity.
- **Memory working set is not RSS.** It includes cache that the kernel can
  reclaim. For JVM workloads, check heap and GC behavior before using the
  recommendation.
- **Missing labels.** A pod with no matching workload is still priced by pod
  name, but the report's workload column will be less useful.
- **Sparse samples.** Rows with fewer than `max(24, 60% of expected samples)` are
  low-confidence. They are excluded by default; `--include-low-confidence`
  overrides this.
- **GPU and extended resources.** Not modeled. The report prices CPU and memory
  only.
- **Price drift.** A spot/on-demand mix change alters the effective rate. The
  stated price list is a snapshot, not a contract.

## Tests

`tests/test_rightsize.py` covers:

- CPU and memory quantity parsing (`m`, `n`, `Mi`, `Gi`, decimal units)
- linear-interpolated percentile
- rounding to scheduling increments and floors
- savings math on a known fixture
- low-confidence exclusion and override
- under-provisioned containers producing zero savings and a separate increase cost
- missing requests producing a skip, not a fake zero
- pod-prefix workload matching
- node-equivalent never exceeding the request-delta value
