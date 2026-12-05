# Validation

This page records what was actually executed, on which environment, and what it
does not prove. It is deliberately narrower than "it works."

## Environment

| Tool | Version |
|---|---|
| OS | Windows 10.0.22631 (x64) |
| Python | 3.13.12 |
| PyYAML | 6.0.3 |
| Terraform | 1.16.2 |
| AWS provider | `~> 5.60`, resolved by `terraform init -backend=false` |
| Helm | 4.3.0 (rendered OpenCost chart 2.5.34) |
| promtool | `prom/prometheus:v3.0.0` via Docker |
| amtool | `prom/alertmanager:v0.27.0` via Docker |
| kubectl | client present, no cluster used |
| Grafana | not available |

## Commands and results

Run from the repository root.

| Command | Result |
|---|---|
| `python -m compileall -q scripts tests` | pass |
| `python -m unittest discover -s tests -v` | pass, 24 tests |
| `python scripts/render_budget_rules.py --check` | pass, "budget artifacts are current (6 teams)" |
| `python scripts/validate_assets.py` | pass: 36 unique recording rules, 24 budget alerts, 6 teams, 2 dashboards, 2 JSON data files, 92 record references |
| `python scripts/check_baseline.py` | pass, 15 baseline files unchanged |
| `python scripts/rightsize_7d.py ...` | pass, 10 rows, report and CSV written |
| `terraform -chdir=terraform/reconciliation fmt -check -recursive` | pass |
| `terraform -chdir=terraform/reconciliation init -backend=false -input=false` | pass, provider initialized |
| `terraform -chdir=terraform/reconciliation validate` | pass, "The configuration is valid." |
| `promtool check rules` via Docker | pass: 17 rules (allocation), 15 (idle), 40 (budget) |
| `amtool check-config` via Docker | pass: route, 1 inhibition, 8 receivers |
| `helm template` with baseline + overlay | pass: 7 resources, including a ServiceMonitor at 60s |
| `helm lint` with baseline + overlay | pass: 1 chart linted, 0 failed |
| `python scripts/verify.py` | pass (see below) |

`python scripts/verify.py` runs compile, baseline drift, unit tests, budget
freshness, asset validation, the synthetic rightsizing report, and
`terraform fmt -check`. It never plans or applies. Add `--terraform` to also run
`init -backend=false` and `validate`.

## Unit tests

| File | Focus | Count |
|---|---|---:|
| `tests/test_rightsize.py` | Quantity parsing, percentile, rounding, savings math, confidence, skips, node-equivalent | 12 |
| `tests/test_budget_render.py` | Team coverage, gauge semantics, baseline offset, receivers, CRD matchers, config rejection | 7 |
| `tests/test_assets.py` | Delimiter balance, matcher regex, dashboard structure, price derivation, full asset validation | 5 |

The full suite has 24 tests. It does not test PromQL evaluation, Grafana
rendering, Alertmanager delivery, or Terraform plan behavior.

## What `validate_assets.py` covers

- Every YAML file under `kubernetes/` parses.
- Every JSON file under `dashboards/` and `data/` parses.
- PrometheusRule groups have names; rules have expressions.
- Parentheses, brackets, and braces are balanced (string-aware).
- Recording-rule name plus label set is unique.
- Every `namespace:...`/`team:...`/`cluster:...` reference resolves to a rule
  defined in this pack or in the baseline recording rules.
- Every budget team has warning, exceeded, and daily-spike alerts.
- The generated budget file never uses `increase()` on a gauge.
- Per-team daily baseline rules use `offset 1d`.
- Alertmanager standalone routes reference existing receivers.
- AlertmanagerConfig routes reference existing receivers.
- `=~` and `!~` matchers compile as regular expressions.
- Every team has a route and a `team-*` receiver in both forms.
- Price-list rates match the stated derivation.
- Dashboard uids are unique, panel ids are unique, `DS_PROMETHEUS` exists, and
  every panel target uses it.

## What it does not cover

- **PromQL semantics.** `promtool check rules` validates syntax and rule
  structure; it does not evaluate the expressions. A join on a missing label
  returns empty, not an error, and only a live Prometheus exposes that.
- **Alertmanager behavior.** `amtool check-config` validates the file; no
  Alertmanager loaded it and no webhook received an alert.
- **Grafana rendering.** JSON schema is checked structurally; Grafana may still
  reject a panel or require a different schema version.
- **Helm merge behavior.** The overlay was rendered with OpenCost chart
  2.5.34 and produced 7 resources, including a ServiceMonitor with the
  `release: kube-prometheus-stack` label and a 60s interval. The baseline's
  top-level `serviceMonitor` key is legacy 1.x; chart 2.x reads
  `opencost.metrics.serviceMonitor`. A future chart version could move it again.
- **Kubernetes admission.** No API server validated the CRDs, labels, or
  namespace existence.
- **Terraform plan.** `validate` checks the provider schema, not whether the
  bucket name is available, the CUR table exists, or IAM allows the calls.
- **AWS cost.** The estimate in `docs/04-aws-reconciliation.md` is a list-price
  estimate, not a bill.

## Synthetic data provenance

`data/synthetic/prom_usage_7d.json` and
`data/synthetic/workloads_requests.json` are generated by
`scripts/generate_synthetic_usage.py` with seed `20261117`.

- Window: 2026-11-10T00:00Z to 2026-11-17T00:00Z, 168 hourly points.
- 10 containers across checkout, payments, search, identity, observability, and
  internal-tools.
- Patterns: steady, diurnal, spiky, rising, near-idle, sparse.
- One container has no requests, to exercise the skip path.
- One container is under-provisioned, to exercise the increase path.

Regenerate and compare:

```bash
python scripts/generate_synthetic_usage.py
python -m unittest discover -s tests -v
```

The generator is deterministic. If the committed files differ after a rerun,
either the generator changed or the files were edited by hand.

## Reproduce from a clean checkout

```bash
python scripts/generate_synthetic_usage.py
python dashboards/build.py
python scripts/render_budget_rules.py
python scripts/rightsize_7d.py \
  --usage data/synthetic/prom_usage_7d.json \
  --requests data/synthetic/workloads_requests.json \
  --prices pricing/price-list.yaml \
  --out reports/rightsize-7d.csv \
  --markdown reports/rightsize-7d.md
python scripts/verify.py
```

Optional real syntax checks (Docker required):

```bash
make promtool
make amtool
```

`make promtool` first exports the PrometheusRule CRDs to plain rule files with
`scripts/export_prometheus_rules.py`, because `promtool` expects a top-level
`groups:` key rather than `spec.groups`.

Expected: every step prints `PASS`; the rightsizing summary reports 10
containers, 9 included, 8 reductions, 1 increase, 1 skipped, $114.10/mo upper
bound, $0.00/mo node-equivalent.

## GenAI chargeback (added 2026-12-05)

| Check | Result |
|---|---|
| `python scripts/generate_synthetic_genai_usage.py` | pass: seed 42, 30 days (2026-11-05 .. 2026-12-04), 6 teams x 3 models, 540 records |
| `python scripts/genai_chargeback.py` | pass: $302.54 over 30 days, $306.75 monthly run-rate, report + CSV written |
| `python -m unittest discover -s tests` | pass: 32 tests, 8 of them GenAI (pricing split, unpriced-model failure, negative-token rejection, total-equals-parts) |
| `python scripts/validate_assets.py` | pass: 40 recording rules, 3 dashboards, 97 record references |
| `promtool check rules` on the GenAI rule file | **not run**: the Docker daemon was not running in this session, so only structural validation was possible |

What this proves: the price list, the usage contract and the cost arithmetic are
consistent, and an unpriced model fails loudly instead of reporting zero. What it
does not prove: that Prometheus accepts the expressions (no `promtool` run), that
the token exporter exists, or that any of these numbers reflect real inference.

## Not run

| Check | Why |
|---|---|
| `terraform plan` / `apply` | No AWS account; plan-only and double-gated by design |
| `amtool alert add` delivery test | No running Alertmanager or webhook |
| `kubectl apply` | No cluster |
| Grafana import/render | No Grafana |
| Load test of recording rules | No Prometheus; cardinality risk is documented, not measured |
| `promtool` on `rules/genai.yaml` | Docker daemon unavailable on 2026-12-05 |
| Any live GenAI gateway / token exporter | None deployed; the usage fixture is synthetic |
