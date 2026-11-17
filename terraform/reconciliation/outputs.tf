output "enabled" {
  description = "Whether resources were created. False means both switches were not set."
  value       = local.create
}

output "allocation_bucket" {
  description = "S3 bucket for OpenCost allocation exports, or null when disabled."
  value       = local.create ? aws_s3_bucket.allocation[0].bucket : null
}

output "allocation_table" {
  description = "Fully qualified Glue/Athena table name for allocation exports."
  value       = local.create ? "${var.cur_database}.${local.allocation_table}" : null
}

output "named_query_ids" {
  description = "Athena named query ids created for reconciliation."
  value       = { for key, query in aws_athena_named_query.reconciliation : key => query.id }
}

output "verification_status" {
  description = "Honest status marker for this module."
  value       = "UNVERIFIED: offline fmt/validate only; no AWS account, plan, or apply was used."
}
