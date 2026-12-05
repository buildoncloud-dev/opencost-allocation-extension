# opencost-allocation-extension

An additive extension pack for the existing [`finops-eks-poc`](../finops-eks-poc)
project. It keeps the baseline intact and adds the missing operating layer:
label-aware allocation, an idle-cost view, budget alerts routed through
Alertmanager, a requests-vs-7-day-usage rightsizing report with a stated price
list, and an optional CUR reconciliation path.

> **Baseline first.** `finops-eks-poc` was read before this pack was written and
> was not modified. Hashes, reuse boundaries, and the compatibility contract are
> in [`BASELINE.md`](BASELINE.md). `python scripts/check_baseline.py` verifies
> that the 15 pinned baseline files are unchanged.

## What this adds

| Requirement | Implementation | Evidence | State |
|---|---|---|---|
| OpenCost with Prometheus | Helm overlay that switches from the chart's internal Prometheus to the platform Prometheus | `kubernetes/opencost/values-extension.yaml` | `helm template` pass (chart 2.5.34, 7 resources); not installed |
| Per-namespace / team / label allocation | Pod-label-preferred team attribution, namespace fallback, label slicing, workload rollup, coverage metric | `kubernetes/prometheus/rules/allocation.yaml`, `dashboards/allocation-by-namespace-team.json` | `promtool` pass (17 rules); JSON validated; not loaded into Prometheus |
| Idle-cost view | Idle = node cost minus allocated cost; split by node pool and instance type; separate namespace request-overhang view | `kubernetes/prometheus/rules/idle.yaml`, `dashboards/idle-cost.json` | `promtool` pass (15 rules); JSON validated; not rendered |
| Budget alerts in Alertmanager | Generated `PrometheusRule` plus merge-safe `AlertmanagerConfig` and standalone config, per-team monthly projection and daily spike | `config/budgets.yaml`, generated files under `kubernetes/` | 24 alerts for 6 teams; `promtool` and `amtool` pass; not delivered |
| Rightsizing: requests vs 7-day usage | p95 usage, headroom, floors, rounding, two savings views, stated price list, low-confidence handling | `scripts/rightsize_7d.py`, `pricing/price-list.yaml`, `reports/rightsize-7d.md` | Executed on synthetic data |
| Optional AWS reconciliation | Terraform that adds an allocation-export bucket, Glue table, and Athena named queries without recreating the baseline CUR pipeline | `terraform/reconciliation/`, `athena/reconciliation/` | `fmt` and `validate` pass; **no account, plan, or apply** |
| GenAI token chargeback | Model- and token-level cost attribution: input/output priced separately, attributed to the same teams as compute, one alert on a 3x hourly spike | `pricing/genai-price-list.yaml`, `kubernetes/prometheus/rules/genai.yaml`, `scripts/genai_chargeback.py`, `dashboards/genai-chargeback.json` | Report executed on a 540-record synthetic fixture ($302.54 / 30 days); 32 unit tests pass; rules structurally validated; **no live gateway** |

## Quick start (no cluster, no AWS account)

```bash
# 1. Regenerate deterministic synthetic inputs (committed outputs are included)
python scripts/generate_synthetic_usage.py

# 2. Regenerate dashboards and budget artifacts
python dashboards/build.py
python scripts/render_budget_rules.py

# 3. Run the rightsizing report
python scripts/rightsize_7d.py \
  --usage data/synthetic/prom_usage_7d.json \
  --requests data/synthetic/workloads_requests.json \
  --prices pricing/price-list.yaml \
  --out reports/rightsize-7d.csv \
  --markdown reports/rightsize-7d.md

# 4. Build the GenAI token chargeback report (synthetic fixture, committed output)
python scripts/generate_synthetic_genai_usage.py
python scripts/genai_chargeback.py

# 5. Run everything, including 32 unit tests and structural validation
python scripts/verify.py
```

`python scripts/verify.py` is the one-command gate. On Windows you can also run
`./scripts/verify.ps1`.

### Synthetic rightsizing result

The committed report is generated from clearly labeled fake data:

| Metric | Value |
|---|---:|
| Containers in usage data | 10 |
| Priced and included | 9 |
| Reductions / increases / skipped | 8 / 1 / 1 |
| Request-delta savings (upper bound) | $114.10/mo |
| Node-equivalent realizable (conservative) | $0.00/mo |
| Cost of recommended increases | $3.16/mo |

The node-equivalent result is zero because the freed requests do not cover a
complete node. That is the honest answer for this fixture, not a bug. See
[`docs/03-rightsizing-7d.md`](docs/03-rightsizing-7d.md).

## Deploy order (cluster required, not run here)

```bash
# 1. OpenCost: baseline values first, extension overlay second
helm repo add opencost https://opencost.github.io/opencost-helm-chart
helm upgrade --install opencost opencost/opencost -n opencost --create-namespace \
  -f ../finops-eks-poc/kubernetes/opencost/helm-values.yaml \
  -f kubernetes/opencost/values-extension.yaml

# 2. Recording rules (after Prometheus Operator and kube-state-metrics exist)
kubectl apply -f kubernetes/prometheus/rules/allocation.yaml
kubectl apply -f kubernetes/prometheus/rules/idle.yaml
kubectl apply -f kubernetes/prometheus/rules/budget-alerts.yaml

# 3. Budget routing (preferred: merge-safe AlertmanagerConfig)
kubectl apply -f kubernetes/alertmanager/alertmanagerconfig.yaml

# 4. Dashboards
kubectl create configmap finops-extension-dashboards \
  -n observability \
  --from-file=dashboards/allocation-by-namespace-team.json \
  --from-file=dashboards/idle-cost.json \
  --dry-run=client -o yaml | kubectl apply -f -
```

Do not apply the standalone `kubernetes/alertmanager/alertmanager-config.yaml`
over an existing Alertmanager config. It is a complete example; replacing a
live file sends unrelated alerts to a null receiver. Merge the routes instead.
See [`kubernetes/alertmanager/README.md`](kubernetes/alertmanager/README.md).

## Repository layout

```text
opencost-allocation-extension/
├── BASELINE.md                     # what was read, reused, and pinned
├── STATUS.md                       # verified / structural / unverified matrix
├── config/budgets.yaml             # single source of truth for budget alerts
├── pricing/price-list.yaml         # stated rates and node basis
├── pricing/genai-price-list.yaml   # stated input/output token prices
├── kubernetes/
│   ├── opencost/                   # Helm values overlay
│   ├── prometheus/rules/           # allocation, idle, genai, generated budget rules
│   └── alertmanager/               # generated CRD + standalone config
├── dashboards/                     # build script and three Grafana boards
├── data/synthetic/                 # deterministic fake usage and requests
├── scripts/
│   ├── generate_synthetic_usage.py
│   ├── generate_synthetic_genai_usage.py
│   ├── genai_chargeback.py           # token spend by team and model
│   ├── collect_usage_7d.py         # optional read-only Prometheus collector
│   ├── rightsize_7d.py
│   ├── render_budget_rules.py
│   ├── export_prometheus_rules.py
│   ├── validate_assets.py
│   ├── check_baseline.py
│   └── verify.py
├── tests/                          # 24 unit tests
├── terraform/reconciliation/       # plan-only, gated, unverified
├── athena/reconciliation/          # reconciliation SQL
├── docs/                           # method, runbooks, limitations
└── reports/                        # committed synthetic evidence
```

## What is verified, and what is not

| Claim | State |
|---|---|
| Python scripts compile and 24 unit tests pass | **Executed locally** |
| YAML/JSON parse; 36 unique recording rules; 24 budget alerts; 6 teams covered | **Executed locally** (`scripts/validate_assets.py`) |
| PromQL rule syntax | **Executed locally** via `promtool` in Docker (72 rules) |
| Alertmanager config syntax | **Executed locally** via `amtool` in Docker (8 receivers) |
| OpenCost Helm overlay | **Executed locally** via `helm template` and `helm lint` (chart 2.5.34, ServiceMonitor at 60s) |
| Terraform formats and validates | **Executed locally** (`terraform validate`, provider 5.x) |
| Baseline files unchanged | **Executed locally** (15 SHA256 hashes) |
| PromQL produces the intended numbers on a live Prometheus | **Not verified** - no cluster |
| Alertmanager delivers to a real webhook | **Not verified** - placeholder URLs |
| Dashboards render correctly in Grafana | **Not verified** - JSON only |
| AWS reconciliation works in a real account | **UNVERIFIED** - no account, no plan, no apply |

Full matrix: [`STATUS.md`](STATUS.md). Method and caveats:
[`docs/01-allocation-and-idle.md`](docs/01-allocation-and-idle.md),
[`docs/02-budget-alerts.md`](docs/02-budget-alerts.md),
[`docs/03-rightsizing-7d.md`](docs/03-rightsizing-7d.md),
[`docs/04-aws-reconciliation.md`](docs/04-aws-reconciliation.md).

## Design decisions

- **Attribution is a precedence chain, not a join.** Pod `finops.team` wins;
  namespace `finops.team` is the fallback; the remainder is reported as
  unallocated. Unallocated cost is never spread across teams.
- **Idle and waste are different.** Idle is cluster capacity nobody reserved.
  Waste is namespace-owned requests that were not used. Adding them together
  produces a number that cannot be acted on.
- **Budgets are projections, not invoices.** Prometheus sees a run rate, not
  month-to-date billing. The alert text says so; CUR reconciliation is the
  invoice path.
- **Gauges are not counters.** Daily spend uses
  `avg_over_time(hourly_cost[1d]) * 24`, never `increase()`.
- **Recommendations before automation.** The rightsizing script never mutates a
  cluster. The Terraform is double-gated and plan-only.
- **Conservative savings beat impressive savings.** The node-equivalent view can
  report $0 while the request-delta view reports a positive number.

## License

MIT. Synthetic data is fake; price rates are illustrative list prices, not a
quote or a contracted rate.
