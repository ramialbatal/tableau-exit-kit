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

## truth-5.twb

**A1 One mark per row**

| Profit | Sales | Category |
|---|---|---|
| -36.5 | 117.25 | Office Supplies |
| 17.0 | 214.5 | Technology |
| 70.5 | 311.75 | Furniture |
| 122.0 | 409.0 | Office Supplies |
| 175.5 | 506.25 | Technology |
| -71.0 | 603.5 | Furniture |
| -17.5 | 699.0 | Office Supplies |
| 34.0 | 796.25 | Technology |
| 87.5 | 893.5 | Furniture |
| 141.0 | 90.75 | Office Supplies |
| 194.5 | 188.0 | Technology |
| -54.0 | 285.25 | Furniture |
| -0.5 | 382.5 | Office Supplies |
| 53.0 | 478.0 | Technology |
| 106.5 | 575.25 | Furniture |
| 158.0 | 672.5 | Office Supplies |
| -88.5 | 769.75 | Technology |
| -35.0 | 867.0 | Furniture |
| 18.5 | 64.25 | Office Supplies |
| 70.0 | 161.5 | Technology |
| 123.5 | 257.0 | Furniture |
| 177.0 | 354.25 | Office Supplies |
| -69.5 | 451.5 | Technology |
| -18.0 | 548.75 | Furniture |
| 35.5 | 646.0 | Office Supplies |
| 89.0 | 743.25 | Technology |
| 142.5 | 840.5 | Furniture |
| 194.0 | 36.0 | Office Supplies |
| -52.5 | 133.25 | Technology |
| 1.0 | 230.5 | Furniture |
| 54.5 | 327.75 | Office Supplies |
| 106.0 | 425.0 | Technology |
| 159.5 | 522.25 | Furniture |
| -87.0 | 619.5 | Office Supplies |
| -33.5 | 715.0 | Technology |
| 18.0 | 812.25 | Furniture |
| 71.5 | 909.5 | Office Supplies |
| 125.0 | 106.75 | Technology |
| 178.5 | 204.0 | Furniture |
| -70.0 | 301.25 | Office Supplies |
| -16.5 | 398.5 | Technology |
| 37.0 | 494.0 | Furniture |
| 90.5 | 591.25 | Office Supplies |
| 142.0 | 688.5 | Technology |
| 195.5 | 785.75 | Furniture |
| -51.0 | 883.0 | Office Supplies |
| 2.5 | 80.25 | Technology |
| 54.0 | 177.5 | Furniture |
| 107.5 | 273.0 | Office Supplies |
| 161.0 | 370.25 | Technology |
| -85.5 | 467.5 | Furniture |
| -34.0 | 564.75 | Office Supplies |
| 19.5 | 662.0 | Technology |
| 73.0 | 759.25 | Furniture |
| 126.5 | 856.5 | Office Supplies |
| 178.0 | 52.0 | Technology |
| -68.5 | 149.25 | Furniture |
| -15.0 | 246.5 | Office Supplies |
| 38.5 | 343.75 | Technology |
| 90.0 | 441.0 | Furniture |
| 143.5 | 538.25 | Office Supplies |
| 197.0 | 635.5 | Technology |
| -49.5 | 731.0 | Furniture |
| 2.0 | 828.25 | Office Supplies |
| 55.5 | 25.5 | Technology |
| 109.0 | 122.75 | Furniture |
| 162.5 | 220.0 | Office Supplies |
| -86.0 | 317.25 | Technology |
| -32.5 | 414.5 | Furniture |
| 21.0 | 510.0 | Office Supplies |
| 74.5 | 607.25 | Technology |
| 126.0 | 704.5 | Furniture |
| 179.5 | 801.75 | Office Supplies |
| -67.0 | 899.0 | Technology |
| -13.5 | 96.25 | Furniture |
| 38.0 | 193.5 | Office Supplies |
| 91.5 | 289.0 | Technology |
| 145.0 | 386.25 | Furniture |
| 198.5 | 483.5 | Office Supplies |
| -50.0 | 580.75 | Technology |
| 3.5 | 678.0 | Furniture |
| 57.0 | 775.25 | Office Supplies |
| 110.5 | 872.5 | Technology |
| 162.0 | 68.0 | Furniture |
| -84.5 | 165.25 | Office Supplies |
| -31.0 | 262.5 | Technology |
| 22.5 | 359.75 | Furniture |
| 74.0 | 457.0 | Office Supplies |
| 127.5 | 554.25 | Technology |
| 181.0 | 651.5 | Furniture |
| -65.5 | 747.0 | Office Supplies |
| -14.0 | 844.25 | Technology |
| 39.5 | 41.5 | Furniture |
| 93.0 | 138.75 | Office Supplies |
| 146.5 | 236.0 | Technology |
| 198.0 | 333.25 | Furniture |
| -48.5 | 430.5 | Office Supplies |
| 5.0 | 526.0 | Technology |
| 58.5 | 623.25 | Furniture |
| 110.0 | 720.5 | Office Supplies |
| 163.5 | 817.75 | Technology |
| -83.0 | 915.0 | Furniture |
| -29.5 | 112.25 | Office Supplies |
| 22.0 | 209.5 | Technology |
| 75.5 | 305.0 | Furniture |
| 129.0 | 402.25 | Office Supplies |
| 182.5 | 499.5 | Technology |
| -66.0 | 596.75 | Furniture |
| -12.5 | 694.0 | Office Supplies |
| 41.0 | 791.25 | Technology |
| 94.5 | 888.5 | Furniture |
| 146.0 | 84.0 | Office Supplies |
| 199.5 | 181.25 | Technology |
| -47.0 | 278.5 | Furniture |
| 6.5 | 375.75 | Office Supplies |
| 58.0 | 473.0 | Technology |
| 111.5 | 570.25 | Furniture |
| 165.0 | 667.5 | Office Supplies |
| -81.5 | 763.0 | Technology |
| -30.0 | 860.25 | Furniture |
| 23.5 | 57.5 | Office Supplies |
| 77.0 | 154.75 | Technology |
| 130.5 | 252.0 | Furniture |
| 182.0 | 349.25 | Office Supplies |
| -64.5 | 446.5 | Technology |
| -11.0 | 542.0 | Furniture |
| 42.5 | 639.25 | Office Supplies |
| 94.0 | 736.5 | Technology |
| 147.5 | 833.75 | Furniture |
| 201.0 | 31.0 | Office Supplies |
| -45.5 | 128.25 | Technology |
| 6.0 | 225.5 | Furniture |
| 59.5 | 321.0 | Office Supplies |
| 113.0 | 418.25 | Technology |
| 166.5 | 515.5 | Furniture |
| -82.0 | 612.75 | Office Supplies |
| -28.5 | 710.0 | Technology |
| 25.0 | 807.25 | Furniture |
| 78.5 | 904.5 | Office Supplies |
| 130.0 | 100.0 | Technology |
| 183.5 | 197.25 | Furniture |
| -63.0 | 294.5 | Office Supplies |
| -9.5 | 391.75 | Technology |
| 42.0 | 489.0 | Furniture |
| 95.5 | 586.25 | Office Supplies |
| 149.0 | 683.5 | Technology |
| 202.5 | 779.0 | Furniture |
| -46.0 | 876.25 | Office Supplies |
| 7.5 | 73.5 | Technology |
| 61.0 | 170.75 | Furniture |
| 114.5 | 268.0 | Office Supplies |
| 166.0 | 365.25 | Technology |
| -80.5 | 462.5 | Furniture |
| -27.0 | 558.0 | Office Supplies |
| 26.5 | 655.25 | Technology |
| 78.0 | 752.5 | Furniture |
| 131.5 | 849.75 | Office Supplies |
| 185.0 | 47.0 | Technology |
| -61.5 | 144.25 | Furniture |
| -10.0 | 241.5 | Office Supplies |
| 43.5 | 337.0 | Technology |
| 97.0 | 434.25 | Furniture |
| 150.5 | 531.5 | Office Supplies |
| 202.0 | 628.75 | Technology |
| -44.5 | 726.0 | Furniture |
| 9.0 | 823.25 | Office Supplies |
| 62.5 | 920.5 | Technology |
| 114.0 | 116.0 | Furniture |
| 167.5 | 213.25 | Office Supplies |
| -79.0 | 310.5 | Technology |
| -25.5 | 407.75 | Furniture |
| 26.0 | 505.0 | Office Supplies |
| 79.5 | 602.25 | Technology |
| 133.0 | 699.5 | Furniture |
| 186.5 | 795.0 | Office Supplies |
| -62.0 | 892.25 | Technology |
| -8.5 | 89.5 | Furniture |
| 45.0 | 186.75 | Office Supplies |
| 98.5 | 284.0 | Technology |
| 150.0 | 381.25 | Furniture |
| 203.5 | 478.5 | Office Supplies |
| -43.0 | 574.0 | Technology |
| 10.5 | 671.25 | Furniture |
| 62.0 | 768.5 | Office Supplies |
| 115.5 | 865.75 | Technology |
| 169.0 | 63.0 | Furniture |
| -77.5 | 160.25 | Office Supplies |
| -26.0 | 257.5 | Technology |
| 27.5 | 353.0 | Furniture |
| 81.0 | 450.25 | Office Supplies |
| 134.5 | 547.5 | Technology |
| 186.0 | 644.75 | Furniture |
| -60.5 | 742.0 | Office Supplies |
| -7.0 | 839.25 | Technology |
| 46.5 | 36.5 | Furniture |
| 98.0 | 132.0 | Office Supplies |
| 151.5 | 229.25 | Technology |
| 205.0 | 326.5 | Furniture |
| -41.5 | 423.75 | Office Supplies |
| 10.0 | 521.0 | Technology |
| 63.5 | 618.25 | Furniture |
| 117.0 | 715.5 | Office Supplies |
| 170.5 | 811.0 | Technology |
| -78.0 | 908.25 | Furniture |
| -24.5 | 105.5 | Office Supplies |
| 29.0 | 202.75 | Technology |
| 82.5 | 300.0 | Furniture |
| 134.0 | 397.25 | Office Supplies |
| 187.5 | 494.5 | Technology |
| -59.0 | 590.0 | Furniture |
| -5.5 | 687.25 | Office Supplies |
| 46.0 | 784.5 | Technology |
| 99.5 | 881.75 | Furniture |
| 153.0 | 79.0 | Office Supplies |
| 206.5 | 176.25 | Technology |
| -42.0 | 273.5 | Furniture |
| 11.5 | 369.0 | Office Supplies |
| 65.0 | 466.25 | Technology |
| 118.5 | 563.5 | Furniture |
| 170.0 | 660.75 | Office Supplies |
| -76.5 | 758.0 | Technology |
| -23.0 | 855.25 | Furniture |
| 30.5 | 52.5 | Office Supplies |
| 82.0 | 148.0 | Technology |
| 135.5 | 245.25 | Furniture |
| 189.0 | 342.5 | Office Supplies |
| -57.5 | 439.75 | Technology |
| -6.0 | 537.0 | Furniture |
| 47.5 | 634.25 | Office Supplies |
| 101.0 | 731.5 | Technology |
| 154.5 | 827.0 | Furniture |
| 206.0 | 24.25 | Office Supplies |
| -40.5 | 121.5 | Technology |
| 13.0 | 218.75 | Furniture |
| 66.5 | 316.0 | Office Supplies |
| 118.0 | 413.25 | Technology |
| 171.5 | 510.5 | Furniture |
| -75.0 | 606.0 | Office Supplies |
| -21.5 | 703.25 | Technology |
| 30.0 | 800.5 | Furniture |
| 83.5 | 897.75 | Office Supplies |
| 137.0 | 95.0 | Technology |
| 190.5 | 192.25 | Furniture |
| -58.0 | 289.5 | Office Supplies |
| -4.5 | 385.0 | Technology |
| 49.0 | 482.25 | Furniture |
| 102.5 | 579.5 | Office Supplies |
| 154.0 | 676.75 | Technology |
| 207.5 | 774.0 | Furniture |
| -39.0 | 871.25 | Office Supplies |
| 14.5 | 68.5 | Technology |
| 66.0 | 164.0 | Furniture |
| 119.5 | 261.25 | Office Supplies |
| 173.0 | 358.5 | Technology |
| -73.5 | 455.75 | Furniture |
| -22.0 | 553.0 | Office Supplies |
| 31.5 | 650.25 | Technology |
| 85.0 | 747.5 | Furniture |
| 138.5 | 843.0 | Office Supplies |
| 190.0 | 40.25 | Technology |
| -56.5 | 137.5 | Furniture |
| -3.0 | 234.75 | Office Supplies |
| 50.5 | 332.0 | Technology |
| 102.0 | 429.25 | Furniture |
| 155.5 | 526.5 | Office Supplies |
| 209.0 | 622.0 | Technology |
| -37.5 | 719.25 | Furniture |
| 14.0 | 816.5 | Office Supplies |
| 67.5 | 913.75 | Technology |
| 121.0 | 111.0 | Furniture |
| 174.5 | 208.25 | Office Supplies |
| -74.0 | 305.5 | Technology |
| -20.5 | 401.0 | Furniture |
| 33.0 | 498.25 | Office Supplies |
| 86.5 | 595.5 | Technology |
| 138.0 | 692.75 | Furniture |
| 191.5 | 790.0 | Office Supplies |
| -55.0 | 887.25 | Technology |
| -1.5 | 84.5 | Furniture |
| 50.0 | 180.0 | Office Supplies |
| 103.5 | 277.25 | Technology |
| 157.0 | 374.5 | Furniture |
| 210.5 | 471.75 | Office Supplies |
| -38.0 | 569.0 | Technology |
| 15.5 | 666.25 | Furniture |
| 69.0 | 763.5 | Office Supplies |
| 122.5 | 859.0 | Technology |
| 174.0 | 56.25 | Furniture |
| -72.5 | 153.5 | Office Supplies |
| -19.0 | 250.75 | Technology |
| 34.5 | 348.0 | Furniture |
| 86.0 | 445.25 | Office Supplies |
| 139.5 | 542.5 | Technology |
| 193.0 | 638.0 | Furniture |
| -53.5 | 735.25 | Office Supplies |
| -2.0 | 832.5 | Technology |
| 51.5 | 29.75 | Furniture |
| 105.0 | 127.0 | Office Supplies |
| 158.5 | 224.25 | Technology |
| -90.0 | 321.5 | Furniture |
| -36.5 | 417.0 | Office Supplies |
| 17.0 | 514.25 | Technology |
| 70.5 | 611.5 | Furniture |
| 122.0 | 708.75 | Office Supplies |
| 175.5 | 806.0 | Technology |
| -71.0 | 903.25 | Furniture |
| -17.5 | 100.5 | Office Supplies |
| 34.0 | 196.0 | Technology |
| 87.5 | 293.25 | Furniture |
| 141.0 | 390.5 | Office Supplies |
| 194.5 | 487.75 | Technology |
| -54.0 | 585.0 | Furniture |
| -0.5 | 682.25 | Office Supplies |
| 53.0 | 779.5 | Technology |
| 106.5 | 875.0 | Furniture |
| 158.0 | 72.25 | Office Supplies |
| -88.5 | 169.5 | Technology |
| -35.0 | 266.75 | Furniture |
| 18.5 | 364.0 | Office Supplies |
| 70.0 | 461.25 | Technology |
| 123.5 | 558.5 | Furniture |
| 177.0 | 654.0 | Office Supplies |
| -69.5 | 751.25 | Technology |
| -18.0 | 848.5 | Furniture |
| 35.5 | 45.75 | Office Supplies |
| 89.0 | 143.0 | Technology |
| 142.5 | 240.25 | Furniture |
| 194.0 | 337.5 | Office Supplies |
| -52.5 | 433.0 | Technology |
| 1.0 | 530.25 | Furniture |
| 54.5 | 627.5 | Office Supplies |
| 106.0 | 724.75 | Technology |
| 159.5 | 822.0 | Furniture |
| -87.0 | 919.25 | Office Supplies |
| -33.5 | 116.5 | Technology |
| 18.0 | 212.0 | Furniture |
| 71.5 | 309.25 | Office Supplies |
| 125.0 | 406.5 | Technology |
| 178.5 | 503.75 | Furniture |
| -70.0 | 601.0 | Office Supplies |
| -16.5 | 698.25 | Technology |
| 37.0 | 795.5 | Furniture |
| 90.5 | 891.0 | Office Supplies |
| 142.0 | 88.25 | Technology |
| 195.5 | 185.5 | Furniture |
| -51.0 | 282.75 | Office Supplies |
| 2.5 | 380.0 | Technology |
| 54.0 | 477.25 | Furniture |
| 107.5 | 574.5 | Office Supplies |
| 161.0 | 670.0 | Technology |
| -85.5 | 767.25 | Furniture |
| -34.0 | 864.5 | Office Supplies |
| 19.5 | 61.75 | Technology |
| 73.0 | 159.0 | Furniture |
| 126.5 | 256.25 | Office Supplies |
| 178.0 | 353.5 | Technology |
| -68.5 | 449.0 | Furniture |
| -15.0 | 546.25 | Office Supplies |
| 38.5 | 643.5 | Technology |
| 90.0 | 740.75 | Furniture |
| 143.5 | 838.0 | Office Supplies |
| 197.0 | 35.25 | Technology |
| -49.5 | 132.5 | Furniture |
| 2.0 | 228.0 | Office Supplies |
| 55.5 | 325.25 | Technology |
| 109.0 | 422.5 | Furniture |
| 162.5 | 519.75 | Office Supplies |
| -86.0 | 617.0 | Technology |
| -32.5 | 714.25 | Furniture |
| 21.0 | 811.5 | Office Supplies |
| 74.5 | 907.0 | Technology |
| 126.0 | 104.25 | Furniture |
| 179.5 | 201.5 | Office Supplies |
| -67.0 | 298.75 | Technology |
| -13.5 | 396.0 | Furniture |
| 38.0 | 493.25 | Office Supplies |
| 91.5 | 590.5 | Technology |
| 145.0 | 686.0 | Furniture |
| 198.5 | 783.25 | Office Supplies |
| -50.0 | 880.5 | Technology |
| 3.5 | 77.75 | Furniture |
| 57.0 | 175.0 | Office Supplies |
| 110.5 | 272.25 | Technology |
| 162.0 | 369.5 | Furniture |
| -84.5 | 465.0 | Office Supplies |
| -31.0 | 562.25 | Technology |
| 22.5 | 659.5 | Furniture |
| 74.0 | 756.75 | Office Supplies |
| 127.5 | 854.0 | Technology |
| 181.0 | 51.25 | Furniture |
| -65.5 | 148.5 | Office Supplies |
| -14.0 | 244.0 | Technology |
| 39.5 | 341.25 | Furniture |
| 93.0 | 438.5 | Office Supplies |
| 146.5 | 535.75 | Technology |
| 198.0 | 633.0 | Furniture |
| -48.5 | 730.25 | Office Supplies |
| 5.0 | 827.5 | Technology |
| 58.5 | 23.0 | Furniture |
| 110.0 | 120.25 | Office Supplies |

**A2 Scatter, totals by customer**

| Sum of Profit | Sum of Sales | Customer Id |
|---|---|---|
| 200.0 | 4807.5 | 1 |
| 715.0 | 5497.0 | 2 |
| 30.0 | 5288.25 | 3 |
| 845.0 | 5077.75 | 4 |
| 140.0 | 4867.25 | 5 |
| 955.0 | 4656.75 | 6 |
| 270.0 | 5348.0 | 7 |
| 1085.0 | 5137.5 | 8 |
| 380.0 | 4927.0 | 9 |
| 895.0 | 4718.25 | 10 |
| 510.0 | 4507.75 | 11 |
| 725.0 | 5197.25 | 12 |
| 620.0 | 4986.75 | 13 |
| 535.0 | 4778.0 | 14 |
| 650.0 | 4667.75 | 15 |
| 565.0 | 4457.25 | 16 |
| 760.0 | 4246.75 | 17 |
| 375.0 | 4938.0 | 18 |
| 890.0 | 4727.5 | 19 |
| 205.0 | 4517.0 | 20 |
| 700.0 | 4308.25 | 21 |
| 15.0 | 4097.75 | 22 |
| 830.0 | 4787.25 | 23 |
| 145.0 | 4576.75 | 24 |
| 940.0 | 4368.0 | 25 |
| 255.0 | 4157.5 | 26 |
| 1070.0 | 3947.0 | 27 |
| 285.0 | 3836.75 | 28 |
| 1080.0 | 4528.0 | 29 |
| 395.0 | 4317.5 | 30 |
| 910.0 | 4107.0 | 31 |
| 525.0 | 4798.25 | 32 |
| 720.0 | 4587.75 | 33 |
| 635.0 | 4377.25 | 34 |
| 550.0 | 5066.75 | 35 |
| 765.0 | 4858.0 | 36 |
| 360.0 | 4647.5 | 37 |
| 875.0 | 5337.0 | 38 |
| 190.0 | 5128.25 | 39 |
| 1005.0 | 4917.75 | 40 |

**F1 Text functions**

| Region | MID from 0 | MID computed | LEFT negative | SPLIT third | SPLIT last | FIND from 2 | FINDNTH second e | Sum of Sales |
|---|---|---|---|---|---|---|---|---|
| Null | Null | Null | Null | Null | Null | Null | Null | 57.0 |
| East | Ea | a |  |  | East | 0 | 0 | 27.0 |
| O'Neil, "x" | O' | 'Neil, " |  |  | "x" | 4 | 0 | 0.0 |
| West | We | e |  |  | West | 2 | 0 | 105.0 |

**F2 Functions with known answers**

| DATEPARSE | Modulo | Modulo by 0 | SQRT of -1 | MAKEDATE 30 Feb | DATENAME month | DATENAME weekday | Sum of Sales |
|---|---|---|---|---|---|---|---|
| 2025-03-07 00:00:00 | -1 | Null | NULL | Null | March | Friday | 189.0 |

**F3 Functions whose answer is not known**

| STR 1.5 | STR 2.0 | STR TRUE | DATENAME quarter | STR of a date-time | Sum of Sales |
|---|---|---|---|---|---|
| 1.5 | 2 | true | 2 | 2025-03-07 10:30:00 | 189.0 |

**M1 Cities**

| City |
|---|
| Anchorage |
| Atlanta |
| Austin |
| Boston |
| Chicago |
| Columbus |
| Denver |
| Honolulu |
| Los Angeles |
| Miami |
| New York |
| Phoenix |
| San Diego |
| San Juan |
| Seattle |

**M2 Ambiguous cities, no state**

| Ambiguous city |
|---|
| Anchorage |
| Atlanta |
| Chicago |
| Columbus |
| Denver |
| Honolulu |
| London |
| Los Angeles |
| New York |
| Paris |
| Phoenix |
| Portland |
| San Diego |
| San Juan |
| Springfield |

**M3 Ambiguous cities with their state**

| Ambiguous city | State |
|---|---|
| Anchorage | Alaska |
| Atlanta | Georgia |
| Chicago | Illinois |
| Columbus | Ohio |
| Denver | Colorado |
| Honolulu | Hawaii |
| London | Massachusetts |
| Los Angeles | California |
| New York | New York |
| Paris | Florida |
| Phoenix | Arizona |
| Portland | Washington |
| San Diego | California |
| San Juan | Puerto Rico |
| Springfield | Texas |

**MV1 Measure Values of All**

| Region | Sum of Sales | Count of Order Id |
|---|---|---|
| Null | 57.0 | 2 |
| East | 27.0 | 3 |
| O'Neil, "x" | 0.0 | 1 |
| West | 105.0 | 2 |

**P1 Percentage of column**

| Category | Region | Sum of Sales |
|---|---|---|
| A | Null | 0.12280701754385964 |
| A | East | 0.25925925925925924 |
| A | O'Neil, "x" | Null |
| A | West | 0.9523809523809523 |
| B | Null | 0.8771929824561403 |
| B | East | 0.7407407407407407 |
| B | West | 0.047619047619047616 |

**P2 Percentage of row**

| Category | Region | Sum of Sales |
|---|---|---|
| A | Null | 0.06140350877192982 |
| A | East | 0.06140350877192982 |
| A | O'Neil, "x" | 0.0 |
| A | West | 0.8771929824561403 |
| B | Null | 0.6666666666666666 |
| B | East | 0.26666666666666666 |
| B | West | 0.06666666666666667 |

**RC1 A label with sales**

| Label | Segment | Sum of Sales |
|---|---|---|
| Total | Null | 47.0 |
| Total | Corporate | 12.0 |
| Total | Retail | 130.0 |

**RF1 Customers with an East order**

| Segment | Number of customers |
|---|---|
| Retail | 1 |

**RP1 Percent of total on relationships**

| Segment | % of Total Sales |
|---|---|
| Null | 0.24867724867724866 |
| Corporate | 0.06349206349206349 |
| Retail | 0.6878306878306878 |

**RT1 Top 1 segment by sales**

| Region | Segment | Sum of Sales |
|---|---|---|
| East | Retail | 30.0 |
| West | Retail | 100.0 |

**T1 Rank dense**

| Region | Sum of Sales | Rank dense |
|---|---|---|
| Null | 57.0 | 2 |
| East | 27.0 | 3 |
| O'Neil, "x" | 0.0 | 4 |
| West | 105.0 | 1 |

**T2 Rank modified**

| Region | Sum of Sales | Rank modified |
|---|---|---|
| Null | 57.0 | 2 |
| East | 27.0 | 3 |
| O'Neil, "x" | 0.0 | 4 |
| West | 105.0 | 1 |

**T3 Moving average**

| Region | Sum of Sales | Moving average |
|---|---|---|
| Null | 57.0 | 57.0 |
| East | 27.0 | 42.0 |
| O'Neil, "x" | 0.0 | 13.5 |
| West | 105.0 | 52.5 |

**T4 TOTAL of AVG**

| Region | Sum of Sales | TOTAL of AVG |
|---|---|---|
| Null | 57.0 | 23.625 |
| East | 27.0 | 23.625 |
| O'Neil, "x" | 0.0 | 23.625 |
| West | 105.0 | 23.625 |

**T5 Index**

| Region | Sum of Sales | Index |
|---|---|---|
| Null | 57.0 | 1 |
| East | 27.0 | 2 |
| O'Neil, "x" | 0.0 | 3 |
| West | 105.0 | 4 |

**T6 Previous**

| Region | Sum of Sales | Previous |
|---|---|---|
| Null | 57.0 | Null |
| East | 27.0 | 57.0 |
| O'Neil, "x" | 0.0 | 27.0 |
| West | 105.0 | 0.0 |
