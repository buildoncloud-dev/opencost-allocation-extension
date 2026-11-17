variable "enabled" {
  description = "Create the reconciliation resources. Defaults to false."
  type        = bool
  default     = false
}

variable "acknowledge_billable" {
  description = "Second explicit switch. Both this and enabled must be true before any resource is created."
  type        = bool
  default     = false
}

variable "name_prefix" {
  description = "Prefix for resource names and Athena query names."
  type        = string
  default     = "finops-ext"
}

variable "region" {
  description = "Region for the allocation export bucket. CUR itself must live in us-east-1."
  type        = string
  default     = "us-east-1"
}

variable "cur_database" {
  description = "Existing Glue database created by the baseline cur-athena module. Do not create a second one."
  type        = string
  default     = "finops_cur"
}

variable "cur_table" {
  description = "Existing CUR table name created by the baseline DDL (athena/ddl/01_create_cur_table.sql)."
  type        = string
  default     = "cur_data"
}

variable "athena_workgroup_name" {
  description = "Existing Athena workgroup from the baseline cur-athena module."
  type        = string
  default     = "finops-poc-wg"
}

variable "allocation_bucket" {
  description = "Globally unique S3 bucket for OpenCost allocation exports. Required when enabled."
  type        = string
  default     = ""
}

variable "allocation_prefix" {
  description = "S3 prefix for allocation exports. The Glue table location uses this prefix."
  type        = string
  default     = "opencost-allocation"
}

variable "kms_key_arn" {
  description = "Optional KMS key for the allocation bucket. Null uses SSE-S3."
  type        = string
  default     = null
}

variable "tags" {
  description = "Tags applied to created resources."
  type        = map(string)
  default     = {}
}
