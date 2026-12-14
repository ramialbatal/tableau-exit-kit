-- The BigQuery sandbox data the demos and the BigQuery checks use.
--
-- BigQuery's free sandbox deletes a table 60 days after it is made, and that
-- limit cannot be raised without billing. Run this file again (in the
-- BigQuery console, or with `bq query --use_legacy_sql=false < tools/sandbox.sql`)
-- to make the tables again with exactly the same rows. Replace the project
-- name `tableau-exit-kit` with yours.
--
-- Checked against the tables it remakes: no row differs (EXCEPT DISTINCT
-- both ways, 2026-12-14).

CREATE SCHEMA IF NOT EXISTS `tableau-exit-kit.sales` OPTIONS (location = 'US');
CREATE SCHEMA IF NOT EXISTS `tableau-exit-kit.demo`
  OPTIONS (location = 'US', description = 'Synthetic test data for tableau-exit-kit');

-- 400 orders in 2025: the "demo sales live" dashboard.
CREATE OR REPLACE TABLE `tableau-exit-kit.sales.orders` AS
SELECT
  i AS order_id,
  DATE_ADD(DATE '2025-01-01', INTERVAL MOD(i * 37, 365) DAY) AS order_date,
  ['East', 'North', 'LATAM', 'West', 'South'][OFFSET(MOD(i, 5))] AS region,
  ['Furniture', 'Office Supplies', 'Technology'][OFFSET(MOD(i, 3))] AS category,
  1 + MOD(i * 13, 40) AS customer_id,
  IF(i = 167, 920.5, 20 + MOD(i * 389 - 7 * DIV(i, 7), 3600) / 4) AS sales,
  IF(i = 300, -90.0, (MOD(i * 107 - 4 * DIV(i, 4) - 2, 600) + 2) / 2 - 90) AS profit
FROM UNNEST(GENERATE_ARRAY(1, 400)) AS i;

-- Small tables with the hard cases: empty values, quotes, commas, ties.
CREATE OR REPLACE TABLE `tableau-exit-kit.demo.orders` AS
SELECT * FROM UNNEST(ARRAY<STRUCT<order_id INT64, region STRING, category STRING,
                                  customer_id INT64, sales FLOAT64>>[
  (1, "East", "A", 1, 10.0),
  (2, "East", "B", 1, 20.0),
  (3, "West", "A", 1, 100.0),
  (4, "West", "B", 2, 5.0),
  (5, NULL, "A", 2, 7.0),
  (6, "East", "A", 3, -3.0),
  (7, NULL, "B", NULL, 50.0),
  (8, "O'Neil, \"x\"", "A", 3, 0.0)]);

CREATE OR REPLACE TABLE `tableau-exit-kit.demo.customers` AS
SELECT * FROM UNNEST(ARRAY<STRUCT<id INT64, segment STRING>>[
  (1, "Retail"),
  (2, "Corporate"),
  (4, "Retail")]);

CREATE OR REPLACE TABLE `tableau-exit-kit.demo.ties` AS
SELECT * FROM UNNEST(ARRAY<STRUCT<name STRING, value FLOAT64>>[
  ("P#1", 3.0),
  ("a", 10.0),
  ("b", 10.0),
  ("c", 5.0),
  ("x\\y", 2.0)]);

-- The "demo maps live" dashboard: US states and cities (Puerto Rico is not
-- on the US map), and countries ("Atlantis" is on no map).
CREATE OR REPLACE TABLE `tableau-exit-kit.demo.geo_sales` AS
SELECT * FROM UNNEST(ARRAY<STRUCT<country STRING, state STRING, city STRING,
                                  sales FLOAT64, profit FLOAT64>>[
  ("United States", "Alaska", "Anchorage", 10.0, 1.0),
  ("United States", "Arizona", "Phoenix", 25.0, -2.0),
  ("United States", "California", "Los Angeles", 120.0, 30.0),
  ("United States", "California", "San Diego", 80.0, 12.0),
  ("United States", "Colorado", "Denver", 35.0, 6.0),
  ("United States", "Florida", "Miami", 60.0, 5.0),
  ("United States", "Georgia", "Atlanta", 40.0, -3.0),
  ("United States", "Hawaii", "Honolulu", 12.0, 2.0),
  ("United States", "Illinois", "Chicago", 65.0, 9.0),
  ("United States", "Massachusetts", "Boston", 55.0, 11.0),
  ("United States", "New York", "New York", 150.0, 40.0),
  ("United States", "Ohio", "Columbus", 30.0, 4.0),
  ("United States", "Puerto Rico", "San Juan", 8.0, 1.0),
  ("United States", "Texas", "Austin", 95.0, -8.0),
  ("United States", "Washington", "Seattle", 70.0, 15.0)]);

CREATE OR REPLACE TABLE `tableau-exit-kit.demo.world_sales` AS
SELECT * FROM UNNEST(ARRAY<STRUCT<country STRING, sales FLOAT64>>[
  ("Atlantis", 5.0),
  ("Australia", 150.0),
  ("Brazil", 140.0),
  ("Canada", 120.0),
  ("China", 410.0),
  ("France", 190.0),
  ("Germany", 260.0),
  ("India", 300.0),
  ("Ivory Coast", 25.0),
  ("Japan", 230.0),
  ("Mexico", 80.0),
  ("Singapore", 90.0),
  ("South Africa", 60.0),
  ("United Kingdom", 210.0),
  ("United States", 755.0)]);
