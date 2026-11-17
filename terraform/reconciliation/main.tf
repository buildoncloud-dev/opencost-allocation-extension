# OpenCost -> CUR reconciliation resources.
#
# UNVERIFIED: this module has only been formatted and validated offline. No AWS
# account was used, and no plan or apply was run against a real account.
#
# The module deliberately does NOT create a CUR report, a billing bucket, a
# Glue database, or an Athena workgroup. Those belong to the baseline
# finops-eks-poc/terraform/modules/cur-athena module and are referenced here by
# name. Creating them twice would split the billing source of truth.

locals {
  create           = var.enabled && var.acknowledge_billable
  allocation_table = "opencost_allocation"
}

resource "aws_s3_bucket" "allocation" {
  count = local.create ? 1 : 0

  bucket = var.allocation_bucket
  tags   = merge(var.tags, { Name = "${var.name_prefix}-opencost-allocation" })
}

resource "aws_s3_bucket_ownership_controls" "allocation" {
  count = local.create ? 1 : 0

  bucket = aws_s3_bucket.allocation[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "allocation" {
  count = local.create ? 1 : 0

  bucket                  = aws_s3_bucket.allocation[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "allocation" {
  count = local.create ? 1 : 0

  bucket = aws_s3_bucket.allocation[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "allocation" {
  count = local.create ? 1 : 0

  bucket = aws_s3_bucket.allocation[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = var.kms_key_arn != null ? "aws:kms" : "AES256"
      kms_master_key_id = var.kms_key_arn
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "allocation" {
  count = local.create ? 1 : 0

  bucket = aws_s3_bucket.allocation[0].id

  rule {
    id     = "allocation-retention"
    status = "Enabled"

    filter {
      prefix = ""
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    transition {
      days          = 90
      storage_class = "STANDARD_IA"
    }

    expiration {
      days = 400
    }
  }
}

# The table lives in the existing CUR database. It is a separate table, not a
# second database, so Athena can join allocation to CUR without cross-catalog
# gymnastics.
resource "aws_glue_catalog_table" "allocation" {
  count = local.create ? 1 : 0

  name          = local.allocation_table
  database_name = var.cur_database
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    "classification"            = "parquet"
    "parquet.compression"       = "SNAPPY"
    "projection.enabled"        = "true"
    "projection.year.type"      = "integer"
    "projection.year.range"     = "2025,2035"
    "projection.year.interval"  = "1"
    "projection.month.type"     = "integer"
    "projection.month.range"    = "1,12"
    "projection.month.digits"   = "2"
    "projection.month.interval" = "1"
    "projection.day.type"       = "integer"
    "projection.day.range"      = "1,31"
    "projection.day.digits"     = "2"
    "projection.day.interval"   = "1"
    "storage.location.template" = "s3://${aws_s3_bucket.allocation[0].bucket}/${var.allocation_prefix}/year=$${year}/month=$${month}/day=$${day}/"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.allocation[0].bucket}/${var.allocation_prefix}/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"
    compressed    = true

    ser_de_info {
      name                  = "parquet"
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"

      parameters = {
        "serialization.format" = "1"
      }
    }

    columns {
      name = "cluster_id"
      type = "string"
    }

    columns {
      name = "window_start"
      type = "timestamp"
    }

    columns {
      name = "window_end"
      type = "timestamp"
    }

    columns {
      name = "namespace"
      type = "string"
    }

    columns {
      name = "team"
      type = "string"
    }

    columns {
      name = "workload"
      type = "string"
    }

    columns {
      name = "node_pool"
      type = "string"
    }

    columns {
      name = "cpu_core_hours"
      type = "double"
    }

    columns {
      name = "memory_gib_hours"
      type = "double"
    }

    columns {
      name = "cpu_cost_usd"
      type = "double"
    }

    columns {
      name = "memory_cost_usd"
      type = "double"
    }

    columns {
      name = "total_cost_usd"
      type = "double"
    }

    columns {
      name = "currency"
      type = "string"
    }

    columns {
      name = "source"
      type = "string"
    }
  }

  partition_keys {
    name = "year"
    type = "string"
  }

  partition_keys {
    name = "month"
    type = "string"
  }

  partition_keys {
    name = "day"
    type = "string"
  }
}

locals {
  reconciliation_queries = {
    monthly_team_reconciliation = {
      name = "${var.name_prefix}-monthly-team-reconciliation"
      file = "02_monthly_team_reconciliation.sql"
    }
    daily_variance = {
      name = "${var.name_prefix}-daily-variance"
      file = "03_daily_variance.sql"
    }
    unallocated_and_untagged = {
      name = "${var.name_prefix}-unallocated-untagged"
      file = "04_unallocated_untagged.sql"
    }
  }
}

resource "aws_athena_named_query" "reconciliation" {
  for_each = local.create ? local.reconciliation_queries : {}

  name      = each.value.name
  database  = var.cur_database
  workgroup = var.athena_workgroup_name

  query = replace(
    replace(
      replace(
        file("${path.module}/../../athena/reconciliation/${each.value.file}"),
        "__CUR_DATABASE__",
        var.cur_database
      ),
      "__CUR_TABLE__",
      var.cur_table
    ),
    "__ALLOCATION_TABLE__",
    local.allocation_table
  )
}
