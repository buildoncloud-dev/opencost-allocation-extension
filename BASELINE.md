# Baseline contract

This pack extends the existing `finops-eks-poc` project. It does not rebuild it.

The baseline was read before any extension file was written. No baseline file was
modified, moved, or deleted. The hashes below are checked by
`python scripts/check_baseline.py`, which runs as part of `scripts/verify.py`.

## Files read and pinned

| File | SHA256 |
|---|---|
| `README.md` | `58005aeca2804915cb5b81d8103cb219902976cdfdb007e3b45c205f4a5e8e0c` |
| `STATUS.md` | `308201d8803a9e1f7661f7b8b9586d032cfa6654d6d02e2814851d274ebb3e78` |
| `docs/01-cost-allocation.md` | `b968e20e94e8e948c98f4985411b9b9cfa312403401cf2223638565373cafbec` |
| `docs/assumptions.md` | `2ff05b748b180785d5a96945cf5641d70c3444934ff5f6d0575376e462bab9a9` |
| `kubernetes/opencost/helm-values.yaml` | `b4dd0bec6533f086784a1c48d233c26ccc7cc832eb1600542141be3bffe73121` |
| `kubernetes/opencost/recording-rules.yaml` | `5a5dab27ed3afaa5ff1ea6815131a2c3e8c18472224271f975036b334ceeda70` |
| `kubernetes/opencost/servicemonitor.yaml` | `5514e3b71d7c4e137de861f5e0fecaefa2ee3672383b8677c62034974073c859` |
| `kubernetes/labels/namespaces.yaml` | `ab301a9bec14e4f2f653922f65ef271de5bdec4680c05732eaa14509d4e94531` |
| `dashboards/README.md` | `25ca1f4a321de17a7519785824cedd53404d37261a21b0a10362dfc4be1c3248` |
| `dashboards/namespace-showback.json` | `d2560ba3f48a532d1297877febc25d4600c6c776b0cec6019c07927789de2435` |
| `scripts/rightsize_report.py` | `b51208ae1a2d03b13b749e1d801a62130bcf219919fd0608a91e1b3c7b584121` |
| `scripts/savings_estimate.py` | `f76125cbd1c9fad774a2c935102ab3451f2c4d7f3af94e8fa2025fbb83a4029d` |
| `terraform/modules/cur-athena/main.tf` | `6301cbe2c1e2c0ec2026392cb1665e37e936b5df214f8f95ace612d5b9c59e9b` |
| `terraform/modules/cur-athena/variables.tf` | `514d771bf4d33c64ffcbe0a362071eb291c3f5119630b00999b95bcd0bfb71de` |
| `Makefile` | `b3a604271bf04c0e85a121be42a761da639a3531f5b635f0e98a774adcb341ff` |

Drift check:

> **Re-pinned 2026-12-05.** The baseline's own commit `34fb151` ("docs: delivery
> status and validation matrix", 17 Nov 2026) rewrote `README.md` and `STATUS.md`
> as documentation. Only `README.md` differed from the pin; `STATUS.md` still
> matches. No file the extension consumes changed content, no interface moved,
> and no baseline file was edited by this pack. The hash above is the current
> committed baseline README.

```bash
python scripts/check_baseline.py
```

If the baseline is not a sibling directory, the check prints `SKIP` and the
pack can still be reviewed; the compatibility notes below then describe an
assumed contract rather than a pinned one.

## What the extension reuses

| Baseline asset | How it is reused |
|---|---|
| Price assumptions | `pricing/price-list.yaml` repeats `$0.031611/core-hour` and `$0.004237/GiB-hour`, derived from the same `m6i.2xlarge` basis in `docs/assumptions.md`. |
| OpenCost Helm values | `kubernetes/opencost/values-extension.yaml` is an overlay applied after the baseline values. Helm recursively merges maps, so absent keys are inherited. |
| Recording-rule vocabulary | New rules use the baseline metric names (`namespace:container_total_hourly_cost:sum`, `namespace:cpu_request_utilization:ratio`, `cluster:node_hourly_cost:sum`, and so on) instead of inventing parallel series. |
| Label vocabulary | `finops.team`, `finops.cost-center`, `finops.env`, `app.kubernetes.io/name`; same precedence intent as `docs/01-cost-allocation.md`. |
| Namespace ownership | Team names match the baseline namespace labels: checkout, payments, search, identity, platform, internal-tools. |
| CUR schema | Reconciliation SQL uses the column names from `athena/ddl/01_create_cur_table.sql`, including `resource_tags_aws_eks_namespace` and `resource_tags_user_finops_team`. |
| CUR infrastructure | The Terraform module references the baseline Glue database, CUR table, and Athena workgroup by variable. It does not create a second billing pipeline. |
| Dashboard conventions | `${DS_PROMETHEUS}` datasource variable, ConfigMap provisioning with `grafana_dashboard: "1"`. |

## What is intentionally not duplicated

- No second OpenCost deployment. The extension is a values overlay.
- No second Prometheus. The overlay points OpenCost at the platform Prometheus.
- No redefinition of baseline recording rules. In particular, the baseline's
  `team:container_total_hourly_cost:sum` is namespace-label-only; the extension
  adds `team:container_total_hourly_cost:attributed` with pod-label precedence.
- No second CUR report, billing bucket, Glue database, or Athena workgroup.
- No replacement rightsizing script for the existing VPA-based
  `scripts/rightsize_report.py`. The extension adds a usage-based 7-day report
  because VPA targets and observed p95 answer different questions.
- No change to the baseline synthetic data.

## Compatibility contract

The extension assumes these series exist and keep their names:

| Series | Source | Used for |
|---|---|---|
| `container_cpu_allocation` | OpenCost | Pod CPU allocation |
| `container_memory_allocation_bytes` | OpenCost | Pod memory allocation |
| `node_cpu_hourly_cost` | OpenCost | CPU price per node |
| `node_ram_hourly_cost` | OpenCost | Memory price per node |
| `node_total_hourly_cost` | OpenCost | Node run rate |
| `kube_namespace_labels` | kube-state-metrics | Namespace team/env/cost-center |
| `kube_pod_labels` | kube-state-metrics | Pod team and workload labels |
| `kube_node_labels` | kube-state-metrics | Karpenter pool and instance type |
| `namespace:container_cpu_hourly_cost:sum` | Baseline rule | Requested CPU cost |
| `namespace:container_memory_hourly_cost:sum` | Baseline rule | Requested memory cost |
| `namespace:container_total_hourly_cost:sum` | Baseline rule | Requested total cost |
| `namespace:cpu_request_utilization:ratio` | Baseline rule | Used-cost approximation |
| `namespace:memory_request_utilization:ratio` | Baseline rule | Used-cost approximation |
| `cluster:node_hourly_cost:sum` | Baseline rule | Idle denominator |

Known label caveat: the baseline joins pod cost to node price with
`on(node)`. If an OpenCost version drops the `node` label, the join returns
nothing and every cost panel reads zero. The extension repeats that join in
`allocation.yaml`; change both files together if your version differs.

Known Helm-version caveat: the baseline's top-level `serviceMonitor` key is the
OpenCost chart 1.x location. Chart 2.x reads
`opencost.metrics.serviceMonitor`, so the extension overlay sets that path. The
rendered release with chart 2.5.34 contains a ServiceMonitor with the
`release: kube-prometheus-stack` label and a 60s scrape interval. If you pin a
different chart major version, check this key first.

## If you copy this pack elsewhere

The pack expects to sit beside `finops-eks-poc`:

```text
<workspace>/
  finops-eks-poc/
  opencost-allocation-extension/
```

If you copy it into `finops-eks-poc/extensions/opencost-allocation/`, update the
relative paths in `BASELINE.md`, `scripts/check_baseline.py`, and the Helm
command in `README.md`. The Kubernetes resources and the Python scripts do not
depend on the baseline path; only the hash check and the overlay command do.
