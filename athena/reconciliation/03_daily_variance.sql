-- Daily variance: OpenCost allocation vs CUR by namespace and usage day.
--
-- Use this to catch a one-day spike that a monthly total hides. Replace the
-- partition literals for the window under review.

WITH alloc AS (
  SELECT
    date_trunc('day', window_start) AS usage_day,
    namespace,
    SUM(total_cost_usd) AS opencost_usd
  FROM "__CUR_DATABASE__"."__ALLOCATION_TABLE__"
  WHERE year = '2026'
    AND month = '11'
    AND day BETWEEN '10' AND '16'
  GROUP BY 1, 2
),
cur_daily AS (
  SELECT
    date_trunc('day', line_item_usage_start_date) AS usage_day,
    COALESCE(NULLIF(resource_tags_aws_eks_namespace, ''), 'unallocated') AS namespace,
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
    AND day BETWEEN '10' AND '16'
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
  COALESCE(a.usage_day, c.usage_day)                                AS usage_day,
  COALESCE(a.namespace, c.namespace)                                AS namespace,
  ROUND(COALESCE(a.opencost_usd, 0), 2)                             AS opencost_usd,
  ROUND(COALESCE(c.cur_usd, 0), 2)                                  AS cur_usd,
  ROUND(COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0), 2)    AS variance_usd,
  ROUND(
    100.0 * (COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0))
    / NULLIF(c.cur_usd, 0),
    2
  )                                                                 AS variance_pct
FROM alloc a
FULL OUTER JOIN cur_daily c
  ON a.usage_day = c.usage_day
 AND a.namespace = c.namespace
ORDER BY usage_day DESC, ABS(COALESCE(a.opencost_usd, 0) - COALESCE(c.cur_usd, 0)) DESC;
