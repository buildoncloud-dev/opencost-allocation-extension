-- Monthly reconciliation: OpenCost allocation vs CUR, joined at namespace.
--
-- Why namespace, not team: CUR's EKS cost split is namespace-scoped
-- (resource_tags_aws_eks_namespace). Team tags on AWS resources are
-- account/resource-level and are not comparable to pod-level OpenCost team
-- attribution. Namespace is the only honest join key.
--
-- Prerequisites:
--   * EKS cost allocation tags are enabled for the cluster, so CUR contains
--     resource_tags_aws_eks_namespace.
--   * The allocation export includes one row per namespace/day and an
--     'unallocated' team row when attribution fails.
--
-- Replace the year/month literals for the period under review. They are
-- literals, not functions, so partition projection can prune.

WITH alloc AS (
  SELECT
    namespace,
    arbitrary(team) AS team,
    SUM(total_cost_usd) AS opencost_usd
  FROM "__CUR_DATABASE__"."__ALLOCATION_TABLE__"
  WHERE year = '2026'
    AND month = '11'
  GROUP BY namespace
),
cur_ns AS (
  SELECT
    COALESCE(NULLIF(resource_tags_aws_eks_namespace, ''), 'unallocated') AS namespace,
    COALESCE(NULLIF(resource_tags_user_finops_team, ''), 'unallocated') AS team,
    SUM(
      COALESCE(
        NULLIF(savings_plan_savings_plan_effective_cost, 0),
        NULLIF(reservation_effective_cost, 0),
        line_item_unblended_cost
      )
    ) AS cur_usd
  FROM "__CUR_DATABASE__"."__CUR_TABLE__"
  WHERE year = '2026'
    AND month = '11'
    AND line_item_line_item_type IN ('Usage', 'DiscountedUsage', 'SavingsPlanCoveredUsage')
    AND product_servicecode IN (
      'AmazonEKS',
      'AmazonEC2',
      'AmazonS3',
      'AmazonEBS',
      'ElasticLoadBalancing',
      'AmazonVPC'
    )
  GROUP BY 1, 2
)
SELECT
  COALESCE(a.namespace, c.namespace)                          AS namespace,
  COALESCE(a.team, c.team)                                    AS team,
  ROUND(COALESCE(a.opencost_usd, 0), 2)                       AS opencost_usd,
  ROUND(COALESCE(c.cur_usd, 0), 2)                            AS cur_usd,
  ROUND(COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0), 2) AS variance_usd,
  ROUND(
    100.0 * (COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0))
    / NULLIF(c.cur_usd, 0),
    2
  )                                                           AS variance_pct,
  CASE
    WHEN c.cur_usd IS NULL THEN 'no_cur_rows'
    WHEN a.opencost_usd IS NULL THEN 'no_allocation_rows'
    WHEN ABS(COALESCE(a.opencost_usd, 0) - c.cur_usd) / NULLIF(c.cur_usd, 0) <= 0.05 THEN 'match'
    WHEN ABS(COALESCE(a.opencost_usd, 0) - c.cur_usd) / NULLIF(c.cur_usd, 0) <= 0.15 THEN 'review'
    ELSE 'investigate'
  END                                                         AS reconciliation_status
FROM alloc a
FULL OUTER JOIN cur_ns c
  ON a.namespace = c.namespace
ORDER BY ABS(COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0)) DESC;
