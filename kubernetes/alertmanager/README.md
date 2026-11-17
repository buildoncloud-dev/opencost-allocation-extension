# Alertmanager configuration

Two generated artifacts serve different installs.

| File | Use when | Merge behavior |
|---|---|---|
| `alertmanagerconfig.yaml` | You run kube-prometheus-stack / Prometheus Operator | Namespaced CRD, merged by the operator; **preferred** |
| `alertmanager-config.yaml` | You run a standalone Alertmanager | Complete file; merge routes into an existing config, do not replace blindly |

Both are generated from `config/budgets.yaml`:

```bash
python scripts/render_budget_rules.py
python scripts/render_budget_rules.py --check
```

## Preferred: AlertmanagerConfig

```bash
kubectl apply -f kubernetes/alertmanager/alertmanagerconfig.yaml
```

Prerequisites:

- The Alertmanager CR selects AlertmanagerConfig objects in the `monitoring`
  namespace. Check `spec.alertmanagerConfigSelector` and
  `spec.alertmanagerConfigNamespaceSelector`.
- The Prometheus Operator version supports `matchers` with `matchType`.

The CRD creates:

- a root route `finops-null`
- a `finops_layer="budget"` parent route
- one child route per team, receiver `team-<team>`
- a nested critical route to `finops-pager`
- an inhibition rule: critical suppresses warning for the same team

## Standalone: merge, do not replace

`alertmanager-config.yaml` is a complete `alertmanager.yaml`. If you already have
one, replacing it sends unrelated alerts to `finops-null`. Merge only:

- the route child with `matchers: ['finops_layer="budget"']`
- the `team-*` and `finops-pager` receivers
- the `inhibit_rules` entry for severity critical/warning with `equal: [team]`

Requires Alertmanager >= 0.26 for the `matchers` syntax.

For kube-prometheus-stack, the secret name is usually
`alertmanager-<release>-alertmanager`. Confirm before writing:

```bash
kubectl -n monitoring get secret | grep alertmanager
```

## Replace the placeholder webhooks

The generated URLs are deliberately non-routable:

```text
https://alerts.example.invalid/finops/<team>
https://pager.example.invalid/finops
```

Change `_webhook()` and the pager receiver in
`scripts/render_budget_rules.py`, then regenerate. Do not commit real secrets.
Use a secret reference or your organization's Alertmanager secret workflow.

## Validate

`amtool` is the right check. It was run via Docker against this file and
reported `SUCCESS` with 8 receivers and 1 inhibition rule:

```bash
docker run --rm -v "$(pwd):/work" -w /work --entrypoint amtool \
  prom/alertmanager:v0.27.0 check-config \
  kubernetes/alertmanager/alertmanager-config.yaml
```

Or natively, if you have the binary:

```bash
amtool check-config kubernetes/alertmanager/alertmanager-config.yaml
```

The repository's `scripts/validate_assets.py` performs a structural check
instead: receiver references, per-team routes, matcher regex compilation, and
inhibition presence. It does not prove delivery.

## Test one alert

After applying, send a synthetic alert to the Alertmanager API (staging only):

```bash
amtool alert add FinOpsTeamBudgetWarning \
  team="checkout" severity="warning" finops_layer="budget" \
  --annotation=summary="test" \
  --alertmanager.url=http://127.0.0.1:9093
```

Confirm the expected receiver receives it, then resolve:

```bash
amtool alert add FinOpsTeamBudgetWarning \
  team="checkout" severity="warning" finops_layer="budget" \
  --annotation=summary="test" \
  --alertmanager.url=http://127.0.0.1:9093 \
  --end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
```

Do not test delivery against a production pager.
