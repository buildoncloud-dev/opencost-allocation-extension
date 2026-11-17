-- Coverage gaps: spend that cannot be reconciled because one side is missing.
--
-- finding = 'unallocated_in_opencost'  -> OpenCost has cost with no team
-- finding = 'no_namespace_tag_in_cur'  -> CUR has EKS cost with no namespace tag
-- finding = 'cur_without_allocation'   -> CUR namespace has no OpenCost rows
--
-- These are separate findings on purpose. Do not merge them into one
-- "unallocated" number: the fixes are different (labels vs cost allocation
-- tags vs exporter coverage).

WITH alloc AS (
  SELECT
    namespace,
    team,
    SUM(total_cost_usd) AS opencost_usd
  FROM "__CUR_DATABASE__"."__ALLOCATION_TABLE__"
  WHERE year = '2026'
    AND month = '11'
  GROUP BY 1, 2
),
cur_tagged AS (
  SELECT
    COALESCE(NULLIF(resource_tags_aws_eks_namespace, ''), '') AS namespace,
    COALESCE(NULLIF(resource_tags_user_finops_team, ''), '')  AS team,
    product_servicecode,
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
  GROUP BY 1, 2, 3
)
SELECT
  'unallocated_in_opencost' AS finding,
  namespace,
  team,
  ROUND(SUM(opencost_usd), 2) AS amount_usd,
  'Fix finops.team on the namespace or pod; check allocation coverage.' AS next_action
FROM alloc
WHERE team = 'unallocated' OR team IS NULL
GROUP BY namespace, team

UNION ALL

SELECT
  'no_namespace_tag_in_cur' AS finding,
  '(none)'                  AS namespace,
  COALESCE(NULLIF(team, ''), 'unallocated') AS team,
  ROUND(SUM(cur_usd), 2)    AS amount_usd,
  'Enable EKS cost allocation tags for the cluster, then wait for a new CUR delivery.' AS next_action
FROM cur_tagged
WHERE namespace = ''
GROUP BY team

UNION ALL

SELECT
  'cur_without_allocation' AS finding,
  c.namespace,
  COALESCE(NULLIF(MAX(c.team), ''), 'unallocated') AS team,
  ROUND(SUM(c.cur_usd), 2) AS amount_usd,
  'Check exporter coverage and the namespace join key before trusting this period.' AS next_action
FROM cur_tagged c
LEFT JOIN alloc a
  ON a.namespace = c.namespace
WHERE c.namespace <> ''
  AND a.namespace IS NULL
GROUP BY c.namespace

ORDER BY amount_usd DESC;
