CREATE TABLE sales_sample_stratified_store AS
WITH grp AS (
  SELECT
    `Store ID`,
    CEIL(COUNT(*) * 0.078125) AS target_per_group
  FROM sales
  GROUP BY `Store ID`
),
ranked AS (
  SELECT
    s.*,
    ROW_NUMBER() OVER (
      PARTITION BY s.`Store ID`
      ORDER BY CRC32(CONCAT_WS('|', s.`Invoice ID`, s.`Line`))
    ) AS rn
  FROM sales s
)
SELECT r.*
FROM ranked r
JOIN grp g
  ON r.`Store ID` = g.`Store ID`
WHERE r.rn <= g.target_per_group;
