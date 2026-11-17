# Reconciliation Terraform (plan-only)

> ## UNVERIFIED
>
> No AWS account was used. No `terraform plan` or `terraform apply` was run.
> Only `terraform fmt -check -recursive`, `terraform init -backend=false`, and
> `terraform validate` were executed. See
> [`../../docs/04-aws-reconciliation.md`](../../docs/04-aws-reconciliation.md)
> for the full caveat list and a real-account checklist.

This module adds the OpenCost side of a CUR reconciliation without rebuilding
the baseline billing pipeline.

## Creates

- One S3 bucket for OpenCost allocation exports, with:
  - bucket-owner-enforced ownership
  - all public access blocked
  - versioning
  - SSE-S3 or SSE-KMS
  - lifecycle: abort incomplete multipart after 7 days, Standard-IA at 90 days,
    expire at 400 days
- One Glue table `opencost_allocation` in the existing CUR database, partitioned
  by `year/month/day` with partition projection
- Three Athena named queries:
  - monthly namespace reconciliation with team attribution
  - daily variance
  - unallocated / untagged findings

Expected plan when enabled: **10 resources to add**.

## Does not create

- CUR report definition or billing bucket
- Glue database
- Athena workgroup
- IAM role
- Allocation exporter

Those belong to the baseline `finops-eks-poc` stack or are out of scope.

## Variables

| Variable | Default | Notes |
|---|---|---|
| `enabled` | `false` | First gate |
| `acknowledge_billable` | `false` | Second gate; both must be true |
| `name_prefix` | `finops-ext` | Resource and query names |
| `region` | `us-east-1` | Allocation bucket region; CUR itself must be in us-east-1 |
| `cur_database` | `finops_cur` | Baseline Glue database |
| `cur_table` | `cur_data` | Baseline CUR table |
| `athena_workgroup_name` | `finops-poc-wg` | Baseline workgroup |
| `allocation_bucket` | `""` | Globally unique; required when enabled |
| `allocation_prefix` | `opencost-allocation` | S3 prefix and table location |
| `kms_key_arn` | `null` | Null uses SSE-S3 |
| `tags` | `{}` | Applied to created resources |

## Plan-only workflow

```bash
cp terraform.tfvars.example terraform.tfvars
# edit allocation_bucket and confirm the baseline database/table/workgroup names

terraform init -backend=false
terraform validate

terraform plan -refresh=false \
  -var 'enabled=true' \
  -var 'acknowledge_billable=true' \
  -out reconciliation.tfplan
```

Read the plan. Do not apply from this repository's automation. If the plan shows
anything other than the 10 resources above, stop.

With either gate false:

```bash
terraform plan -refresh=false
# Expected: no changes. The count is zero.
```

## After a real apply

1. Confirm the bucket blocks public access and has encryption enabled.
2. `SHOW CREATE TABLE finops_cur.opencost_allocation` and compare with
   `athena/reconciliation/01_create_allocation_table.sql`.
3. Write one conforming Parquet object under a day partition.
4. `SELECT count(*)` from the table.
5. Run the monthly named query and inspect `reconciliation_status`.
6. Follow the ten-step checklist in
   [`../../docs/04-aws-reconciliation.md`](../../docs/04-aws-reconciliation.md#validation-checklist-for-a-real-account).

## Cost

Under $0.15/month at POC scale: a tiny S3 footprint, a free Glue table, and
Athena queries scanning megabytes of Parquet. The baseline CUR pipeline and any
export compute are separate.

## Lock file

`.terraform.lock.hcl` was produced by `terraform init -backend=false` while
validating the module. It pins provider checksums for this build environment.
Regenerate it in your own environment if your platform differs.

## Known gaps

- CUR 2.0 schema differs from the legacy columns used here.
- The allocation exporter is not included; the Parquet schema is a contract.
- Namespace is the join key; team tags are not comparable to pod attribution.
- Shared costs (control plane, NAT, cross-AZ) are not allocated.
- `arbitrary(team)` picks one team per namespace; shared namespaces need a
  mapping table.
- No IAM role or least-privilege policy is shipped.
