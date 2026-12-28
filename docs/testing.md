# How well it works

## A real end-to-end test (28 December 2026)

A workbook with 7 worksheets and 2 dashboards, live on a public BigQuery
table of 344 rows (`bigquery-public-data.ml_datasets.penguins`), was
migrated and then compared with Tableau. The test started on version 0.6.3
and was checked last on 0.6.8.

- **7 of 7 worksheets migrated** to a live Claude dashboard.
- **6 sheets match Tableau's numbers**, row for row (3, 5, 9, 1, 344 and
  344 rows), with all filter values selected and nothing clicked.
- **1 sheet is empty in Tableau itself**, so there was nothing to compare.
  Tableau sent BigQuery no query for it. The cause is not confirmed.
- **Status: "Verified, except 1 sheet that is empty in Tableau".**
- Click to filter and tap to highlight (points and bars) work on an iPhone.
- Opening the dashboard scans about 109 KB and is billed as about 73 MB,
  because BigQuery bills at least 10 MB per table read. That is under
  $0.01 at the on-demand list price.

One difference seen: when a bar is selected, Tableau recalculates the
average line for the selection. The migrated chart keeps the original line.

This test did not cover maps, highlighting on tables and crosstabs, or
complex calculated fields. The earlier tests below compare the numbers of
maps and calculated fields with Tableau, but not on a live dashboard.

## What the status means

| Status | Meaning |
|---|---|
| Verified | Every sheet's numbers equal Tableau's |
| Verified, except N sheets that are empty in Tableau | Every other sheet matched. You reported the empty ones |
| Unverified | At least one sheet has not been compared. The status says how many match |

A match covers only the filter values it was taken with.

## How the comparison works

The skill reads the queries Tableau itself sent, and their answers, from
BigQuery's job history. Nothing is downloaded or typed.

- Tableau must use the same Google account as the BigQuery connector.
- BigQuery keeps the answers for about 24 hours. After that, the skill can
  run Tableau's queries again.
- If Tableau answers from its cache, open the sheet with
  `?:embed=y&:refresh=yes` in the link, before any `#`.
- Fallback: a file downloaded from Tableau. In this test, downloads on a
  phone came out empty (0 bytes).

## Earlier tests

- **Against Tableau Desktop.** Five test workbooks on the same BigQuery
  data: all 65 sheets show Tableau's numbers (three checked partly by
  hand). A test compares them on every change: [`truth/`](../truth/README.md).
  Four public workbooks on Tableau's Superstore sample data: 34 of 34
  sheets match.
- **On real workbooks.** On 214 public workbooks (Tableau 8.2 to 2026.3),
  86% of the 1,332 sheets would migrate if their data were in BigQuery.
  This counts what the skill can turn into SQL, not whether the numbers
  are right. The workbooks are in [`evaluation/`](../evaluation/README.md).
