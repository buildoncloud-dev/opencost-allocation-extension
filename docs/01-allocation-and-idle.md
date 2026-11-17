# Allocation and idle cost

This document explains the model behind
`kubernetes/prometheus/rules/allocation.yaml`,
`kubernetes/prometheus/rules/idle.yaml`, and the two extension dashboards. It
assumes the baseline series described in `BASELINE.md` exist.

## Why an extension instead of a new model

The baseline answers a narrow question well: what did each namespace request,
and what does that cost at the current node price. That is enough for showback,
but not for three operational questions:

1. **Who owns this pod when the namespace is shared?** A namespace label is a
   coarse owner. During a migration or a platform namespace, pods can belong to
   different teams.
2. **How much of the cluster is not attributed at all?** A team total that
   silently excludes 20% of pods is worse than no total.
3. **How much capacity is idle versus wasted?** Idle is a cluster property;
   waste belongs to a namespace. They drive different actions.

The extension adds those three views without redefining any baseline series.

## Metric graph

```text
container_cpu_allocation ──┐
                           ├── x node_cpu_hourly_cost  ──> pod:container_cpu_hourly_cost:sum
container_memory_allocation┘                               │
                                                           ├──> pod:container_total_hourly_cost:sum
                                                           │        │
                                                           │        ├── x kube_pod_labels (team) ──> team_labeled
                                                           │        └── unless pod label, x namespace label ──> fallback
                                                           │                         │
                                                           │                         └──> pod:...:attributed
                                                           │                                  │
                                                           │                                  └──> team:...:attributed
                                                           │
                                                           └── with node label ──> pod:...:node
                                                                                        │
node_total_hourly_cost ────────────────────────────────────────────────────────────────┤
                                                                                        ├──> nodepool/nodetype idle
                                                                                        └──> cluster idle
```

All series are USD per hour. Monthly values are run rates (`x 730`), not
calendar month-to-date spend.

## Attribution precedence

The contract from the baseline is preserved:

1. pod label `finops.team`
2. namespace label `finops.team`
3. `unallocated` (reported, never spread)

Implementation in `allocation.yaml`:

- `pod:container_total_hourly_cost:team_labeled` joins pod cost to
  `kube_pod_labels{label_finops_team!=""}` on `(namespace, pod)` and keeps the
  team label.
- `pod:container_total_hourly_cost:namespace_fallback` takes pods that do **not**
  have a pod-level team label (`unless on(namespace, pod)`) and joins them to
  `kube_namespace_labels{label_finops_team!=""}` on `namespace`.
- The two sets are disjoint by construction, so `or` cannot double count.
- `team:container_total_hourly_cost:attributed` sums the union by `team`.

Kube-state-metrics series are collapsed with `max by (...)` before every join.
This prevents a fan-out when more than one scrape target exposes the same pod or
node labels, which would otherwise multiply cost by the number of duplicate
series.

The baseline's `team:container_total_hourly_cost:sum` remains namespace-only.
That is deliberate: changing its meaning would silently alter existing
dashboards. Use the `:attributed` series for the new views and compare the two
when investigating an attribution dispute.

Pods in a namespace with no team label and no pod label are not in
`:attributed`. They stay visible through:

```promql
cluster:unallocated_hourly_cost:sum
cluster:allocation_coverage:ratio
```

## Label slicing

`label:container_total_hourly_cost:sum` groups namespace cost by
`(namespace, team, env, cost_center)` from namespace labels. It is a slicing
view, not the ownership view. If a pod carries a different team label than its
namespace, the team number here will differ from `:attributed`. That is
expected; the dashboard notes it.

`env:container_total_hourly_cost:sum` is the environment rollup used by the
allocation board.

`workload:container_total_hourly_cost:sum` joins pod cost to
`kube_pod_labels{label_app_kubernetes_io_name!=""}`. Workloads that do not set
`app.kubernetes.io/name` are absent from this rollup but still counted in
namespace and coverage totals.

## Coverage

```promql
cluster:allocation_coverage:ratio =
  sum(team:container_total_hourly_cost:attributed)
  / clamp_min(sum(pod:container_total_hourly_cost:sum), 0.0001)
```

`FinOpsAllocationCoverageLow` fires below 90% for 30 minutes. A coverage drop is
a data-quality incident, not a finance incident: fix labels before discussing
the team totals.

## Idle versus waste

These are different metrics and must not be added together.

### Idle

Idle is node capacity that no container allocation consumed:

```promql
cluster:idle_hourly_cost:sum =
  clamp_min(cluster:node_hourly_cost:sum - cluster:allocated_hourly_cost:sum, 0)

cluster:idle_share:ratio =
  cluster:idle_hourly_cost:sum / clamp_min(cluster:node_hourly_cost:sum, 0.0001)
```

Idle has no namespace owner. It is driven by node-pool sizing, Karpenter
consolidation, and the gap between requests and actual node count.

`nodepool:idle_hourly_cost:sum` and `nodetype:idle_hourly_cost:sum` split the
same concept by `karpenter.sh/nodepool` and `node.kubernetes.io/instance-type`.
A pool with no pods is explicitly zero-filled in the subtraction so it appears
as fully idle instead of disappearing.

### Waste (request overhang)

Waste is namespace-owned requested cost that was not used:

```promql
namespace:used_cpu_hourly_cost:sum =
  requested CPU cost x clamp_max(cpu utilization ratio, 1)

namespace:used_total_hourly_cost:sum =
  used CPU cost + used memory cost

namespace:waste_hourly_cost:sum =
  clamp_min(requested total cost - used total cost, 0)
```

This is an approximation: used cost scales requested cost by the utilization
ratio. It is good for ranking namespaces and workloads, not for invoice
reconciliation. A missing utilization ratio is treated as zero usage, which
overstates waste rather than hiding it.

### Why the distinction matters

| Signal | Owner | Typical action |
|---|---|---|
| High idle | platform | Consolidate nodes, tune Karpenter limits, reduce over-provisioned node pools |
| High waste | application team | Lower requests, tune HPA, remove unused replicas |
| High unallocated | platform + team | Fix `finops.team` labels, close coverage gaps |

Adding idle and waste produces a number nobody owns. The dashboards keep them
separate on purpose.

## Dashboards

### Allocation board (`finops-ext-allocation`)

| Panel | Question |
|---|---|
| Attributed run rate | What is attributed to a team right now? |
| Unallocated run rate | How much is not attributed? |
| Allocation coverage | Can I trust the team totals? |
| Node run rate | What does the cluster cost before allocation? |
| Monthly run rate by team | Which team is trending up? |
| Monthly run rate by environment | Is prod/staging/dev split sane? |
| Namespace allocation table | Which namespace costs what, by label? |
| Top 15 workloads | Which workload drives the namespace? |
| Namespace requested vs used | Where is the request overhang? |
| Allocation metric age | Is the data fresh? |

### Idle board (`finops-ext-idle`)

| Panel | Question |
|---|---|
| Idle cost per hour / month | How much capacity is unused? |
| Idle share | Is this a consolidation problem? |
| Idle by node pool | Which pool should shrink? |
| Idle by instance type | Which instance shape is oversized? |
| Top namespace request overhang | Which team is holding requests? |
| Node cost vs allocated cost | Is the gap widening? |

## Runbooks

### Coverage is low

Symptom: `FinOpsAllocationCoverageLow` fires; the allocation board shows a
falling coverage ratio.

1. List namespaces without the team label:

   ```bash
   kubectl get ns -L finops.team | awk 'NR==1 || $2==""'
   ```

2. List pods whose namespace has a team label but whose pod label is empty
   (expected for most pods; only investigate shared namespaces):

   ```bash
   kubectl get pods -A -L finops.team --field-selector=status.phase=Running
   ```

3. Check that kube-state-metrics exposes `kube_namespace_labels` and
   `kube_pod_labels` with the `label_finops_team` label:

   ```promql
   count by (namespace) (kube_namespace_labels{label_finops_team!=""})
   ```

4. Check for a failed `on(node)` join. If `node_cpu_hourly_cost` has no `node`
   label in your OpenCost version, allocation is zero, not just uncovered.

### Idle is high

Symptom: `FinOpsClusterIdleShareHigh` fires above 30% for 6 hours.

1. Confirm the denominator: `cluster:node_hourly_cost:sum` should roughly match
   the node count times the price book.
2. Split by pool: `nodepool:idle_hourly_cost:sum`. A single idle pool is a
   NodePool limit or taint problem, not a cluster-wide problem.
3. Check Karpenter consolidation status and disruption budgets. A pool that
   cannot drain will not consolidate.
4. Compare with requests: if namespaces show low waste but idle is high, the
   cluster is over-provisioned at the node layer.
5. Do not "fix" idle by spreading it across namespaces. It has no owner.

## Known caveats

- **Metric label drift.** OpenCost and kube-state-metrics rename labels between
  versions. The joins are explicit; a silent join failure reads as $0, not an
  error. Check the allocation metric age panel.
- **Cardinality.** `pod:container_total_hourly_cost:node` is the only pod-level
  series. Do not add per-container recording rules without measuring evaluation
  time.
- **Requests are not usage.** Requested cost drives scheduling and chargeback;
  used cost is an approximation derived from utilization.
- **Control-plane and network costs.** The extension allocates node cost. It does
  not allocate the EKS control plane, NAT, or cross-AZ transfer. Those remain in
  the reconciliation path or a separate shared-cost model.
- **Spot pricing.** The price book blends spot and on-demand. A team's share of
  spot capacity changes the effective rate; the default rate is not a contract.
- **No live verification.** These rules have not been loaded into a Prometheus
  instance. `STATUS.md` records that explicitly.
