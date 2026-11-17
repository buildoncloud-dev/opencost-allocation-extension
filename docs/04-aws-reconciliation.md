# Optional AWS reconciliation: OpenCost allocation vs CUR

> ## UNVERIFIED
>
> **No AWS account was used for this module. No `terraform plan` or
> `terraform apply` was run against a real account.**
>
> The only checks performed were `terraform fmt -check -recursive`,
> `terraform init -backend=false`, and `terraform validate`. Validation proves
> the configuration is syntactically valid against the AWS provider schema. It
> does not prove that bucket names are available, IAM permissions are sufficient,
> the CUR table exists, or the join returns sensible numbers.
>
> Treat every command on this page as a procedure to run and verify in your own
> non-production account, not as evidence that it already works.

## Why a reconciliation path

OpenCost answers "who used what, at the current price book." CUR answers "what
did AWS invoice." They will not match exactly. The gap is the useful part:

- OpenCost may miss a namespace, pod, or node.
- CUR may have credits, discounts, shared costs, or untagged resources.
- The price book is a snapshot; the invoice is the effective rate.
- The billing period and the Prometheus window do not align to the second.

The reconciliation path makes the gap visible instead of forcing one number to
pretend to be the other.

## Scope

The module `terraform/reconciliation/` **extends** the baseline CUR stack. It
does not create a second billing pipeline.

| Creates | Does not create |
|---|---|
| S3 bucket for OpenCost allocation exports (public access blocked, SSE, versioning, lifecycle) | A CUR report definition |
| Glue table `opencost_allocation` in the existing CUR database | A second billing S3 bucket |
| Three Athena named queries | A second Glue database |
| | A second Athena workgroup |

It references these baseline resources by variable:

```hcl
cur_database          = "finops_cur"      # baseline cur-athena module
cur_table             = "cur_data"        # baseline athena/ddl/01_create_cur_table.sql
athena_workgroup_name = "finops-poc-wg"   # baseline cur-athena module
```

The table lives in the CUR database so a single Athena query can join allocation
to billing without cross-catalog setup.

## Architecture

```text
OpenCost / allocation exporter
        |
        | Parquet, one object per day
        v
s3://<allocation-bucket>/opencost-allocation/year=YYYY/month=MM/day=DD/
        |
        v
Glue table opencost_allocation (partition projection)
        |
        +-------------------------------+
        |                               |
        v                               v
Athena: monthly reconciliation     Athena: daily variance
        |                               |
        +---------------+---------------+
                        |
                        v
        CUR table cur_data (baseline)
```

The allocation exporter is **not** included. The contract is below; any job that
writes conforming Parquet can feed the table.

## Allocation export schema

| Column | Type | Meaning |
|---|---|---|
| `cluster_id` | string | OpenCost cluster id |
| `window_start` | timestamp | Start of the allocation window |
| `window_end` | timestamp | End of the allocation window |
| `namespace` | string | Kubernetes namespace |
| `team` | string | Attributed team, or `unallocated` |
| `workload` | string | Workload name, or empty |
| `node_pool` | string | Karpenter pool, or empty |
| `cpu_core_hours` | double | CPU core-hours in the window |
| `memory_gib_hours` | double | GiB-hours in the window |
| `cpu_cost_usd` | double | CPU cost |
| `memory_cost_usd` | double | Memory cost |
| `total_cost_usd` | double | Total cost |
| `currency` | string | `USD` |
| `source` | string | `opencost` or exporter identifier |

Partitions: `year`, `month`, `day` as strings. Partition projection covers
2025-2035. The S3 layout is:

```text
s3://<bucket>/<prefix>/year=YYYY/month=MM/day=DD/*.parquet
```

## Prerequisites

1. The baseline CUR/Athena stack is applied and `cur_data` returns rows.
2. EKS cost allocation tags are enabled for the cluster. Without them, CUR has
   no `resource_tags_aws_eks_namespace` and the join collapses to
   `unallocated`. This is the most common reason a reconciliation looks empty.
3. The Athena workgroup exists and has a results location.
4. The caller running Terraform can create S3 buckets, Glue tables, and Athena
   named queries. The module does not create an IAM role.
5. An allocation exporter writes conforming Parquet. This repository does not
   ship one.

## Plan-only commands

```bash
cd terraform/reconciliation

terraform init -backend=false
terraform validate

# Plan against a real non-production account. This is the first command that
# needs credentials. It does not create anything.
terraform plan -refresh=false \
  -var-file=terraform.tfvars \
  -var 'enabled=true' \
  -var 'acknowledge_billable=true' \
  -out reconciliation.tfplan

# Read the plan. Do not apply as part of this repository's workflow.
```

Both switches must be true before any resource is created:

```hcl
enabled              = true
acknowledge_billable = true
```

With either false, `count` is zero and an accidental `apply` is a no-op. This is
intentional: the default state of the repository cannot create a billable
resource.

Expected plan: **10 resources to add** (one bucket, five bucket configuration
resources, one Glue table, three Athena named queries). If the plan shows a CUR
report, a second bucket for billing, or a new workgroup, the module is miswired;
stop and inspect.

## Cost estimate for the optional path

| Item | Estimated monthly cost | Notes |
|---|---:|---|
| S3 allocation exports | ~$0.02 | Small Parquet objects; lifecycle to Standard-IA at 90 days |
| Glue table | $0 | Catalog storage is free at this scale |
| Athena queries | <$0.10 | Parquet + partition projection; sample queries scan MBs |
| Data transfer | ~$0 | Same-region S3 to Athena |
| **Total** | **< $0.15/mo** | Excludes the baseline CUR pipeline and any compute to produce exports |

The baseline CUR pipeline has its own small cost. This module adds only the
allocation bucket and catalog entries.

## Queries

| File | Purpose |
|---|---|
| `athena/reconciliation/01_create_allocation_table.sql` | Manual DDL equivalent of the Terraform table |
| `athena/reconciliation/02_monthly_team_reconciliation.sql` | Monthly allocation vs CUR by namespace, with team attribution and variance status |
| `athena/reconciliation/03_daily_variance.sql` | Daily variance for a window |
| `athena/reconciliation/04_unallocated_untagged.sql` | Three separate coverage findings |

The Terraform named queries substitute `__CUR_DATABASE__`, `__CUR_TABLE__`, and
`__ALLOCATION_TABLE__` at plan time. The SQL files contain literal year/month
filters; edit them for the period under review. Literals are used so partition
projection can prune.

### Why namespace is the join key

CUR's EKS split is namespace-scoped
(`resource_tags_aws_eks_namespace`). Team tags on AWS resources are
account/resource-level and are not comparable to pod-level OpenCost team
attribution. Joining on team would produce a confident, wrong number. The
monthly query joins on namespace and carries team as an attribute.

## Validation checklist for a real account

Run these in order. Stop at the first failure.

1. **Plan is a no-op with switches off.** `terraform plan` should report no
   changes. This proves the gate works.
2. **Plan with switches on shows 10 resources.** Confirm no CUR report, billing
   bucket, database, or workgroup is being created.
3. **Apply only in a sandbox account.** Confirm the bucket has public access
   blocked and encryption enabled.
4. **Check the Glue table.** `SHOW CREATE TABLE finops_cur.opencost_allocation`
   should match the schema above, including `year/month/day` partitions.
5. **Write one sample Parquet object** under a known day partition. A single row
   is enough to test the path.
6. **Query the table.** `SELECT count(*) FROM finops_cur.opencost_allocation`
   should return 1, not an error. If it returns 0, partition projection or the
   location template is wrong.
7. **Run the monthly query.** A namespace with known pods should appear. If
   everything is `unallocated`, EKS cost allocation tags are not enabled or CUR
   has not delivered a new report since they were enabled.
8. **Compare one namespace manually.** Pick a small namespace, compute its CUR
   cost by hand, and compare with the query. A variance under 5% is a reasonable
   first target; do not expect zero.
9. **Check the daily query** against a known deploy or traffic event. A spike
   that the query cannot see means the allocation export is not daily.
10. **Review Cost Explorer** for the new bucket and Athena usage. Confirm the
    actual cost is in the expected range.

## Known gaps

- **CUR 2.0.** The SQL uses legacy CUR column names from the baseline. CUR 2.0
  changes the schema (`line_item_unblended_cost` becomes
  `line_item_unblended_cost` in a different table shape, and tag columns move).
  Adapt the queries before switching.
- **No exporter.** The module expects Parquet that conforms to the schema. It
  does not produce it. A Prometheus-to-Parquet job or an OpenCost export
  integration is required.
- **Namespace join limits.** Pods that CUR cannot attribute to a namespace
  (system daemons, host-network pods, some add-ons) land in `unallocated`. That
  is a finding, not a bug to hide.
- **Shared costs.** Control plane, NAT, cross-AZ transfer, and load balancers are
  not allocated by this schema. They remain a separate shared-cost model.
- **Credits and discounts.** CUR effective cost includes some of these; the
  OpenCost price book does not. A persistent variance in the same direction is
  usually a pricing-term difference, not a usage difference.
- **Team mapping.** `arbitrary(team)` picks one team per namespace. A namespace
  shared by multiple teams needs a namespace-to-team mapping table or pod-level
  attribution in the export.
- **No IAM policy.** The module uses the caller's credentials. In a real
  organization, wrap it in a role with least privilege.
- **No state backend.** Use a backend you control. Do not commit state.
- **No plan evidence.** The lock file was produced by `terraform init`; it is not
  evidence that a plan succeeds in your account.
