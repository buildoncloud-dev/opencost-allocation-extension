# Delivery status

Last verified: 2026-11-17 (Asia/Calcutta). Environment: Windows, Python 3.13.12,
PyYAML 6.0.3, Terraform 1.16.2, Helm 4.3.0 (OpenCost chart 2.5.34), Docker 29.9.3.

`Validated` means a file was parsed, executed, or checked with Terraform. It does
not mean the artifact was loaded into a live cluster, Prometheus, Alertmanager,
Grafana, or AWS.

## Requirement matrix

| # | Requirement | Status | Artifacts | Evidence |
|---|---|---|---|---|
| 1 | OpenCost with Prometheus, per-namespace/team/label allocation dashboards | Complete (syntax validated) | `kubernetes/opencost/values-extension.yaml`, `kubernetes/prometheus/rules/allocation.yaml`, `dashboards/allocation-by-namespace-team.json` | `helm template` pass (7 resources, ServiceMonitor at 60s); YAML/JSON parse; 12 panels; `promtool check rules` pass (17 rules); no live Prometheus |
| 2 | Idle-cost view | Complete (syntax validated) | `kubernetes/prometheus/rules/idle.yaml`, `dashboards/idle-cost.json` | YAML/JSON parse; 8 panels; `promtool check rules` pass (15 rules); idle and waste are separate series |
| 3 | Budget alert rules in Alertmanager: per-team monthly threshold, daily spike | Complete (syntax validated) | `config/budgets.yaml`, `kubernetes/prometheus/rules/budget-alerts.yaml`, `kubernetes/alertmanager/alertmanagerconfig.yaml`, `kubernetes/alertmanager/alertmanager-config.yaml` | 6 teams, 24 alerts, `promtool` pass (40 rules), `amtool check-config` pass (8 receivers, 1 inhibition); not delivered to a webhook |
| 4 | Rightsizing report: requests vs 7-day usage, stated price list, savings | Complete (executed on synthetic data) | `scripts/rightsize_7d.py`, `scripts/collect_usage_7d.py`, `scripts/generate_synthetic_usage.py`, `pricing/price-list.yaml`, `reports/rightsize-7d.md`, `reports/rightsize-7d.csv` | 24 tests pass; 10 containers, 9 priced, 8 reductions, 1 increase, 1 skipped; $114.10/mo upper bound, $0.00/mo node-equivalent |
| 5 | Optional AWS reconciliation path (CUR + Athena) as Terraform, plan-only, marked unverified | Complete (Terraform validated, unverified in AWS) | `terraform/reconciliation/`, `athena/reconciliation/`, `docs/04-aws-reconciliation.md` | `fmt` clean; `init -backend=false` and `validate` pass; **no plan, no apply, no account** |
| 6 | Extend, do not rebuild the existing K8s cost work | Complete | `BASELINE.md`, `kubernetes/opencost/values-extension.yaml`, `terraform/reconciliation/` | 15 baseline SHA256 hashes unchanged; baseline CUR database/table/workgroup referenced, not recreated |
| 7 | GenAI token chargeback: per-model, per-team token attribution priced from a stated list | Complete (report executed on synthetic data; rules syntax-validated) | `pricing/genai-price-list.yaml`, `kubernetes/prometheus/rules/genai.yaml`, `scripts/genai_chargeback.py`, `scripts/generate_synthetic_genai_usage.py`, `dashboards/genai-chargeback.json`, `reports/genai-chargeback.md` | Report executed: 540 records, 6 teams, 3 models, $302.54 over 30 days, $306.75/mo run-rate; 8 GenAI unit tests pass inside a 32-test suite; unpriced model fails the run; `promtool` not run (no Docker daemon); **no live gateway** |

## Verification matrix

| Check | Command | Result |
|---|---|---|
| Python compile | `python -m compileall -q scripts tests` | pass |
| Unit tests | `python -m unittest discover -s tests -v` | pass, 32 tests (24 pre-existing + 8 GenAI chargeback) |
| Budget artifacts current | `python scripts/render_budget_rules.py --check` | pass, 6 teams |
| Asset validation | `python scripts/validate_assets.py` | pass: 40 unique recording rules, 24 budget alerts, 3 dashboards, 97 record references |
| Baseline unchanged | `python scripts/check_baseline.py` | pass, 15 files unchanged |
| Rightsizing | `python scripts/rightsize_7d.py ...` | pass, 10 rows, report written |
| GenAI chargeback report | `python scripts/genai_chargeback.py` | pass: 540 records, 6 teams, 3 models, $302.54 / 30 days, report + CSV written |
| GenAI synthetic fixture | `python scripts/generate_synthetic_genai_usage.py` | pass: fixed seed 42, 30 days, 6 teams x 3 models |
| GenAI PromQL syntax | `promtool check rules` via Docker | **not run** - Docker daemon unavailable in this session; rules validated structurally by `validate_assets.py` only |
| PromQL syntax | `promtool check rules` via Docker | pass: 17 + 15 + 40 rules |
| Alertmanager config | `amtool check-config` via Docker | pass: route, 1 inhibition, 8 receivers |
| Helm render | `helm template` with baseline + overlay | pass: 7 resources, ServiceMonitor at 60s |
| Helm lint | `helm lint` with baseline + overlay | pass: 1 chart linted, 0 failed |
| Terraform format | `terraform -chdir=terraform/reconciliation fmt -check -recursive` | pass |
| Terraform init | `terraform -chdir=terraform/reconciliation init -backend=false` | pass (AWS provider 5.x downloaded) |
| Terraform validate | `terraform -chdir=terraform/reconciliation validate` | pass, "The configuration is valid." |
| Terraform plan | not run | **not run** - no account, plan-only by design |
| Prometheus rule load | not run | **not run** - no live Prometheus; `promtool` validates syntax only |
| Alertmanager config load | not run | **not run** - `amtool` validates the file, no running Alertmanager |
| Grafana render | not run | **not run** - no Grafana |
| Kubernetes apply | not run | **not run** - no cluster |

## What is synthetic

| Data | Provenance | Label |
|---|---|---|
| `data/synthetic/prom_usage_7d.json` | `scripts/generate_synthetic_usage.py`, seed 20261117, 168 hourly points, 10 containers | **SYNTHETIC** |
| `data/synthetic/workloads_requests.json` | Same generator, matching Deployments/StatefulSets | **SYNTHETIC** |
| `reports/rightsize-7d.md`, `reports/rightsize-7d.csv` | Generated from the two files above | **SYNTHETIC** |
| `data/synthetic/genai_usage.json` | `scripts/generate_synthetic_genai_usage.py`, seed 42, 30 days, 6 teams x 3 models | **SYNTHETIC** |
| `reports/genai-chargeback.md`, `reports/genai-chargeback.csv` | Generated from `genai_usage.json` x `pricing/genai-price-list.yaml` | **SYNTHETIC** |

## What is not built

- A live EKS cluster or Prometheus. The rules are not loaded anywhere;
  `promtool` validates syntax, not evaluation.
- A production OpenCost allocation exporter that writes the Parquet files the
  reconciliation table expects. The schema contract is documented, but the
  exporter is out of scope.
- Real webhook receivers. URLs use `*.example.invalid`.
- AWS Budgets changes. The baseline's Budgets Terraform remains the account-level
  guardrail; this pack adds Kubernetes-side alerting.
- Calendar month-to-date spend in Prometheus. The budget alert is a 730-hour
  run-rate projection; CUR is the invoice source.
- Savings Plans, RIs, credits, and discount modeling.
- A running Prometheus or Alertmanager. `promtool`/`amtool` validated the
  files via Docker, but neither service is running.

## Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| OpenCost version drops the `node` label | Allocation joins return empty, dashboards read $0 | Documented in `BASELINE.md` and `dashboards/README.md`; change `on(node)` joins in both rule files together |
| `kube_pod_labels` cardinality | Recording-rule evaluation cost | Rules aggregate by workload/team; only one pod-level series (`pod:container_total_hourly_cost:node`) exists |
| Missing `finops.team` labels | Team totals understated | `FinOpsAllocationCoverageLow` alert at <90%; unallocated is reported, never spread |
| Prometheus run rate differs from invoice | Budget alert may fire early or late | Alert text says projection; reconcile monthly with CUR |
| Terraform schema drift | `validate` may pass but `plan`/`apply` fail on real inputs | Module is explicitly unverified; run plan and review before apply |
| Grafana schema drift | Panels may need a Grafana version adjustment | JSON uses schemaVersion 39 and standard panels; import manually if the sidecar rejects it |

## Next steps to make it real

1. Point the overlay at the platform Prometheus and install OpenCost with both
   values files.
2. Confirm `container_cpu_allocation` carries the `node` label. If not, change
   the joins before loading rules.
3. Load the rules, wait one scrape interval, and check
   `cluster:allocation_coverage:ratio`. Fix labels until it is above 90%.
4. Import both dashboards and compare one namespace against the baseline's
   `namespace-showback` board. The totals should agree within scrape timing.
5. Replace the `*.example.invalid` webhooks, then test one synthetic alert with
   `amtool` or a staging Alertmanager.
6. Run `terraform plan` in a non-production account with both switches false to
   confirm a no-op, then review the enabled plan before any apply.
7. Validate one month of reconciliation against a real CUR delivery before
   publishing a variance number.
