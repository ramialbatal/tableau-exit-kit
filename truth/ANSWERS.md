# Our answers for the truth workbooks

Made by `python tools/truth.py answers`. Each is what the migrated query returns on the sandbox data. Tableau's numbers should be the same.

## truth-1.twb

**Customers**

| Distinct count of Customer Id |
|---|
| 40 |

**Loose Sheet**

| Category | Avg of Customer Sales |
|---|---|
| Furniture | 4702.4875 |
| Office Supplies | 4702.4875 |
| Technology | 4702.4875 |

**Monthly Sales**

| Sum of Sales | Month of Order Date |
|---|---|
| 11524.75 | 2025-01-01 00:00:00 |
| 12410.25 | 2025-02-01 00:00:00 |
| 11512.75 | 2025-03-01 00:00:00 |
| 11488.25 | 2025-04-01 00:00:00 |
| 15058.5 | 2025-05-01 00:00:00 |
| 13173.0 | 2025-06-01 00:00:00 |
| 15240.5 | 2025-07-01 00:00:00 |
| 13060.0 | 2025-08-01 00:00:00 |
| 11033.75 | 2025-09-01 00:00:00 |
| 13657.75 | 2025-10-01 00:00:00 |
| 10317.0 | 2025-11-01 00:00:00 |
| 11843.5 | 2025-12-01 00:00:00 |

**Profit Ratio by Size**

| Order Size | Profit Ratio |
|---|---|
| Big | 0.07819975059517062 |
| Small | 0.23757495361614786 |

**Sales by Region**

| Region | Sum of Sales |
|---|---|
| East | 24004.5 |
| LATAM | 24782.0 |
| North | 25535.5 |
| South | 25658.0 |
| West | 25340.5 |

**T1 FIXED with a dimension filter**

| Category | Avg of Customer Sales |
|---|---|
| A | 46.333333333333336 |
| B | 90.0 |

**T10 Filter value with backslash**

| Name | Sum of Value |
|---|---|
| x\y | 2.0 |

**T2 FIXED with a context filter**

| Category | Avg of Customer Sales |
|---|---|
| A | 11.333333333333334 |
| B | 40.0 |

**T3 Exclude keeps NULL**

| Category | Sum of Sales |
|---|---|
| A | 107.0 |
| B | 55.0 |

**T4 Include with NULL**

| Category | Sum of Sales |
|---|---|
| A | 14.0 |
| B | 70.0 |

**T5 Measure filter**

| Region | Sum of Sales |
|---|---|
| Null | 57.0 |
| East | 27.0 |
| West | 105.0 |

**T6 Inner join**

| Segment | Sum of Sales |
|---|---|
| Corporate | 12.0 |
| Retail | 130.0 |

**T7 Left join**

| Segment | Sum of Sales |
|---|---|
| Null | 47.0 |
| Corporate | 12.0 |
| Retail | 130.0 |

**T8 Top 1 with a tie**

| Name | Sum of Value |
|---|---|
| a | 10.0 |

**T9 Filter value with #**

| Name | Sum of Value |
|---|---|
| P#1 | 3.0 |

## truth-2.twb

**C1 Percent of total, down**

| Category | Sum of Sales | % of Total Sales |
|---|---|---|
| A | 114.0 | 0.6031746031746031 |
| B | 75.0 | 0.3968253968253968 |

**C2 Percent of total, across**

| Category | Sum of Sales | % of Total Sales |
|---|---|---|
| A | 114.0 | 1.0 |
| B | 75.0 | 1.0 |

**C3 Running total**

| Region | Sum of Sales | Running Sum of Sales |
|---|---|---|
| Null | 57.0 | 57.0 |
| East | 27.0 | 84.0 |
| O'Neil, "x" | 0.0 | 84.0 |
| West | 105.0 | 189.0 |

**C4 Rank**

| Region | Sum of Sales | Sales rank |
|---|---|---|
| Null | 57.0 | 2 |
| East | 27.0 | 3 |
| O'Neil, "x" | 0.0 | 4 |
| West | 105.0 | 1 |

**R1 Sales by segment (relationship)**

| Segment | Sum of Sales |
|---|---|
| Null | 47.0 |
| Corporate | 12.0 |
| Retail | 130.0 |

**R2 Customers by segment (relationship)**

| Segment | Number of customers |
|---|---|
| Corporate | 1 |
| Retail | 2 |

**R3 Sales and customers by segment**

| Segment | Sum of Sales | Number of customers |
|---|---|---|
| Null | 47.0 | 0 |
| Corporate | 12.0 | 1 |
| Retail | 130.0 | 2 |

## truth-3.twb

**F1 Top 1 of East and West**

| Region | Sum of Sales |
|---|---|
| West | 105.0 |

**F2 Exclude combinations**

| Category | Region | Sum of Sales |
|---|---|---|
| A | Null | 7.0 |
| A | O'Neil, "x" | 0.0 |
| A | West | 100.0 |
| B | Null | 50.0 |
| B | East | 20.0 |

**F3 Last year by month**

| Sum of Sales | Month of Order Date |
|---|---|
| 15214.0 | 2025-01-01 00:00:00 |
| 13809.25 | 2025-02-01 00:00:00 |
| 16430.0 | 2025-03-01 00:00:00 |
| 15506.5 | 2025-04-01 00:00:00 |
| 17097.5 | 2025-05-01 00:00:00 |
| 16831.0 | 2025-06-01 00:00:00 |
| 16919.25 | 2025-07-01 00:00:00 |
| 16357.75 | 2025-08-01 00:00:00 |
| 15561.5 | 2025-09-01 00:00:00 |
| 15665.5 | 2025-10-01 00:00:00 |
| 13945.5 | 2025-11-01 00:00:00 |
| 14761.75 | 2025-12-01 00:00:00 |

**M1 Measure Names filter**

| Sum of Sales | Category |
|---|---|
| 114.0 | A |
| 75.0 | B |

**P1 Pages**

| Category | Sum of Sales |
|---|---|
| A | 100.0 |
| B | 5.0 |

**S1 Listed set**

| Region | Coast set | Sum of Sales |
|---|---|---|
| Null | false | 57.0 |
| East | true | 27.0 |
| O'Neil, "x" | false | 0.0 |
| West | true | 105.0 |

**S2 Top N set**

| Region | Top 2 regions | Sum of Sales |
|---|---|---|
| Null | true | 57.0 |
| East | false | 27.0 |
| O'Neil, "x" | false | 0.0 |
| West | true | 105.0 |

**S3 Condition set**

| Region | Low regions | Sum of Sales |
|---|---|---|
| Null | false | 57.0 |
| East | false | 27.0 |
| O'Neil, "x" | true | 0.0 |
| West | false | 105.0 |

**S4 Set of sets**

| Region | Top or low | Sum of Sales |
|---|---|---|
| Null | true | 57.0 |
| East | false | 27.0 |
| O'Neil, "x" | true | 0.0 |
| West | true | 105.0 |

## truth-4.twb

**L1 SUM of a coarser FIXED**

| Region | Category | Sum of Region Sales |
|---|---|---|
| Null | A | 57.0 |
| Null | B | 57.0 |
| East | A | 27.0 |
| East | B | 27.0 |
| O'Neil, "x" | A | 0.0 |
| West | A | 105.0 |
| West | B | 105.0 |

**L2 AVG of a finer FIXED**

| Category | Avg of Customer Sales |
|---|---|
| A | 46.333333333333336 |
| B | 64.0 |

**L3 AVG of INCLUDE**

| Region | Avg of Per Customer |
|---|---|
| Null | 28.5 |
| East | 13.5 |
| O'Neil, "x" | 0.0 |
| West | 52.5 |

**L4 AVG of INCLUDE, B left out**

| Region | Avg of Per Customer |
|---|---|
| Null | 7.0 |
| East | 3.5 |
| O'Neil, "x" | 0.0 |
| West | 100.0 |

**L5 SUM of EXCLUDE, B left out**

| Region | Category | Sum of Without Category |
|---|---|---|
| Null | A | 7.0 |
| East | A | 7.0 |
| O'Neil, "x" | A | 0.0 |
| West | A | 100.0 |

**L6 ATTR of EXCLUDE**

| Region | Category | Without Category |
|---|---|---|
| Null | A | 57.0 |
| Null | B | 57.0 |
| East | A | 27.0 |
| East | B | 27.0 |
| O'Neil, "x" | A | 0.0 |
| West | A | 105.0 |
| West | B | 105.0 |

**L7 A mark against its region**

| Region | Category | Against Region |
|---|---|---|
| Null | A | -50.0 |
| Null | B | -7.0 |
| East | A | -20.0 |
| East | B | -7.0 |
| O'Neil, "x" | A | 0.0 |
| West | A | -5.0 |
| West | B | -100.0 |

**L8 AVG of INCLUDE in a formula**

| Region | Average Per Customer |
|---|---|
| Null | 28.5 |
| East | 13.5 |
| O'Neil, "x" | 0.0 |
| West | 52.5 |

**L9 ATTR of a finer FIXED**

| Region | Customer Sales |
|---|---|
| Null | Null |
| East | Null |
| O'Neil, "x" | -3.0 |
| West | Null |

**Q1 A quote written twice**

| Is O'Neil | Sum of Sales |
|---|---|
| Null | 57.0 |
| false | 132.0 |
| true | 0.0 |

**V1 Pivot**

| Pivot Field Names | Pivot Field Values | Sum of Sales |
|---|---|---|
| category | A | 114.0 |
| category | B | 75.0 |
| region | Null | 57.0 |
| region | East | 27.0 |
| region | O'Neil, "x" | 0.0 |
| region | West | 105.0 |

**V2 Pivot rows**

| Pivot Field Names | Count of Order Id |
|---|---|
| category | 8 |
| region | 8 |
