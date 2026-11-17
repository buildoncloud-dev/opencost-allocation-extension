# Budget alerts and Alertmanager routing

The budget path has one source of truth: `config/budgets.yaml`. Everything under
`kubernetes/prometheus/rules/budget-alerts.yaml` and
`kubernetes/alertmanager/` is generated from it. Do not hand-edit those files.

```bash
python scripts/render_budget_rules.py          # regenerate
python scripts/render_budget_rules.py --check  # fail if committed files are stale
```

## What is generated

| File | Purpose |
|---|---|
| `kubernetes/prometheus/rules/budget-alerts.yaml` | Static budget metrics, recording rules, alerts, and staleness checks |
| `kubernetes/alertmanager/alertmanagerconfig.yaml` | `AlertmanagerConfig` CRD, merge-safe with an existing Prometheus Operator install |
| `kubernetes/alertmanager/alertmanager-config.yaml` | Complete standalone `alertmanager.yaml` example for non-Operator installs |

Six teams are configured: checkout, payments, search, identity, platform,
internal-tools. Each gets four alerts, for 24 total:

| Alert | Condition | For | Severity |
|---|---|---|---|
| `FinOpsTeamBudgetWarning` | projected run rate > 80% of monthly budget | 6h | warning |
| `FinOpsTeamBudgetExceeded` | projected run rate > 100% of monthly budget | 15m | critical |
| `FinOpsTeamDailySpendSpike` | daily cost > multiplier x 7-day baseline, and above a floor | 30m | warning |
| `FinOpsBudgetMetricsStale` | budget utilization series absent for the team | 1h | warning |

## Gauge semantics

OpenCost cost series are **USD per hour gauges**, not counters. `increase()` is
wrong, and `scripts/validate_assets.py` rejects it.

```promql
# Daily spend: average hourly rate over one day, times 24 hours.
team:daily_cost_usd:sum =
  avg_over_time(team:container_total_hourly_cost:attributed[1d]) * 24

# Daily baseline: the previous 7 days, offset by one day so today is excluded.
team:daily_cost_baseline_usd:sum =
  avg_over_time(team:container_total_hourly_cost:attributed[7d] offset 1d) * 24

# Monthly projection: the current 730-hour run rate, not month-to-date actuals.
team:budget_utilization:ratio =
  team:container_total_monthly_cost:attributed
  / on(team) team:budget_monthly_usd:sum
```

The `offset 1d` matters. Without it, today's spike raises its own baseline and
the alert becomes harder to trigger as the spike grows.

Each team can have a different `baseline_lookback_days`. The generator emits one
baseline recording rule per team because a PromQL range selector is part of the
expression, not a label.

## Why the monthly alert is a projection

Prometheus has a run rate, not an invoice. It does not know about credits,
Savings Plans, refunds, support charges, or the calendar boundary of a billing
period. Calling a Prometheus number "month-to-date spend" would be false.

The alert therefore says "projected monthly run rate" in its summary and
description. The invoice comparison lives in
[`04-aws-reconciliation.md`](04-aws-reconciliation.md). Use both:

| Question | Source |
|---|---|
| Are we trending over budget this week? | Prometheus projection |
| What did we actually owe last month? | CUR + Athena |
| Why did the run rate jump today? | OpenCost allocation + deploy events |

## Alertmanager routing

Both generated forms use the same tree:

```text
root (finops-null)
└── finops_layer="budget"
    └── team="checkout"  -> receiver team-checkout
        └── severity="critical" -> receiver finops-pager
    └── team="payments"  -> receiver team-payments
        └── severity="critical" -> receiver finops-pager
    ...
```

- Grouping is by `team` and `alertname`.
- `group_wait` 30s, `group_interval` 5m, `repeat_interval` 4h.
- A critical alert inhibits the warning for the same team **within the budget
  layer**, so a budget breach produces one page and one suppressed warning, not
  two notifications.
- The default receiver is `finops-null` so an unmatched FinOps alert is dropped
  rather than paged to the wrong team. Replace it with your triage receiver if
  you prefer.

### Preferred: AlertmanagerConfig

`alertmanagerconfig.yaml` is a namespaced CRD. The Prometheus Operator merges it
with the existing Alertmanager configuration selected by
`alertmanagerConfigSelector`. This is the safe path when you already run
kube-prometheus-stack.

```bash
kubectl apply -f kubernetes/alertmanager/alertmanagerconfig.yaml
```

Requirements:

- The Alertmanager CR must select AlertmanagerConfig objects in the `monitoring`
  namespace. Check `spec.alertmanagerConfigSelector` and
  `spec.alertmanagerConfigNamespaceSelector`.
- The CRD version must support `matchers` with `matchType`. Older
  prometheus-operator versions use `match` or `regex`; adjust if needed.

### Standalone: do not replace a live file

`alertmanager-config.yaml` is a complete `alertmanager.yaml`, not a fragment.
Replacing an existing config with it will route every non-FinOps alert to
`finops-null`. If you use it, merge only these sections:

- `route.routes[]` entry with `matchers: ['finops_layer="budget"']`
- the `team-*` and `finops-pager` receivers
- the critical-inhibits-warning `inhibit_rules` entry

For a kube-prometheus-stack install, the secret name is normally
`alertmanager-<release>-alertmanager`. Confirm before writing:

```bash
kubectl -n monitoring get secret | grep alertmanager
```

### Placeholder webhooks

All URLs use `*.example.invalid`:

```text
https://alerts.example.invalid/finops/<team>
https://pager.example.invalid/finops
```

Replace them in `scripts/render_budget_rules.py` (the `_webhook` function and
the pager receiver) and regenerate. Do not put real secrets in this repository.

## Runbook

### Alert response

1. Open the allocation board and confirm the team's run rate is real, not a
   scrape gap. Check the allocation metric age panel.
2. Check `cluster:allocation_coverage:ratio`. If coverage dropped, fix labels
   before treating the number as a budget breach.
3. Compare with the last CUR chargeback. A projection above budget with a flat
   invoice usually means the price book or the run-rate window is wrong.
4. For a real overage, identify the top workloads on the allocation board and
   check recent deploys, HPA changes, and node-count changes.
5. If the spend is expected (launch, migration, load test), silence the alert
   with a reason and an expiry. Do not delete the rule.

### Daily spike

1. Find the top workload delta for the team.
2. Check for a new ReplicaSet, a changed HPA target, or a batch job that moved
   into the namespace.
3. Check node count and instance type. A scale-up adds node cost even when pod
   requests did not change.
4. Check for a price-book change. A spot-to-on-demand shift raises the run rate
   without a workload change.
5. If the spike is a one-off, let it resolve; the alert is not a page.

### Missing metrics

1. Check that the recording rule group is loaded:

   ```bash
   kubectl -n monitoring get prometheusrule opencost-budget-alerts -o yaml
   ```

2. Query `team:budget_utilization:ratio` directly. No series means either the
   budget constant or the attributed team series is missing.
3. Check `team:budget_monthly_usd:sum{team="<team>"}`. If it is absent, the
   constants group failed to evaluate.
4. Check `team:container_total_monthly_cost:attributed{team="<team>"}`. If it is
   absent, the team has no attributed pods or the allocation rules are not
   loaded.
5. Fix the root cause. Do not silence a staleness alert for a team you cannot
   measure.

## Tuning

| Parameter | Guidance |
|---|---|
| `monthly_usd` | Set from the last three months of CUR chargeback, not from aspiration. A budget nobody believes produces alert fatigue. |
| `warning_pct` | 80% is a planning signal. Lower it to 70% if the team needs a long lead time. |
| `critical_pct` | 100% is a breach. Do not set it below 100% and call it critical. |
| `daily_spike.multiplier` | 1.5x to 1.8x. Lower values fire on normal weekday/weekend variation. |
| `daily_spike.min_daily_usd` | Roughly half a day of the team's normal spend. This prevents tiny teams from paging on cents. |
| `baseline_lookback_days` | 7 days for weekly seasonality. Use 14 for teams with a strong biweekly batch cycle. |

## Limits

- No calendar month-to-date actuals. Prometheus cannot produce them from a
  gauge without an external accumulator.
- No credits, refunds, Savings Plans, RIs, or support fees.
- No shared-cost allocation (control plane, NAT, cross-AZ). Those are either in
  the reconciliation path or explicitly unallocated.
- No per-namespace budget. The unit is a team. Split a team into namespaces and
  use the allocation board if needed.
- No replacement for AWS Budgets. The baseline's account-level Budgets remain
  the backstop if Prometheus is down.
