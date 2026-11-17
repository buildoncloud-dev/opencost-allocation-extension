-- Manual DDL for the OpenCost allocation export table.
--
-- Terraform creates this table (terraform/reconciliation/main.tf). This file is
-- the readable equivalent for a manual bootstrap or a review of the schema.
-- Replace __CUR_DATABASE__, __ALLOCATION_TABLE__, __ALLOCATION_BUCKET__, and
-- __ALLOCATION_PREFIX__ before running. Athena DDL is not parameterized.
--
-- The allocation exporter is responsible for writing one Parquet object per
-- day under year=/month=/day= partitions. This repository does not ship a
-- production exporter; see docs/04-aws-reconciliation.md for the contract.

CREATE EXTERNAL TABLE IF NOT EXISTS `__CUR_DATABASE__`.`__ALLOCATION_TABLE__` (
  cluster_id        string,
  window_start      timestamp,
  window_end        timestamp,
  namespace         string,
  team              string,
  workload          string,
  node_pool         string,
  cpu_core_hours    double,
  memory_gib_hours  double,
  cpu_cost_usd      double,
  memory_cost_usd   double,
  total_cost_usd    double,
  currency          string,
  source            string
)
PARTITIONED BY (
  year  string,
  month string,
  day   string
)
STORED AS PARQUET
LOCATION 's3://__ALLOCATION_BUCKET__/__ALLOCATION_PREFIX__/'
TBLPROPERTIES (
  'projection.enabled'        = 'true',
  'projection.year.type'      = 'integer',
  'projection.year.range'     = '2025,2035',
  'projection.year.interval'  = '1',
  'projection.month.type'     = 'integer',
  'projection.month.range'    = '1,12',
  'projection.month.digits'   = '2',
  'projection.month.interval' = '1',
  'projection.day.type'       = 'integer',
  'projection.day.range'      = '1,31',
  'projection.day.digits'     = '2',
  'projection.day.interval'   = '1',
  'storage.location.template' = 's3://__ALLOCATION_BUCKET__/__ALLOCATION_PREFIX__/year=${year}/month=${month}/day=${day}/',
  'parquet.compression'       = 'SNAPPY',
  'classification'            = 'parquet'
);
