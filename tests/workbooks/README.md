# Demo workbooks

These files are **written by hand** from knowledge of the Tableau file
format. They were not exported from Tableau, and they hold synthetic names
only.

They prove the parser does what it was written to do. On their own they do
not prove the parser matches what Tableau really writes.

That second check is done against Tableau's own public sample files (in
`evaluation/workbooks/tableau/`). The forms found there are copied, with synthetic
names, into `tests/test_real_forms.py`. The BigQuery connection has since
been checked against real files too: the public BigQuery workbooks in
`evaluation/` and Tableau's own save of a truth workbook on BigQuery
(`truth/tableau-2026-12-16/truth-5-saved.twb`).

| File | What it covers |
|---|---|
| `demo_sales.twb` | The supported path: one BigQuery table, parameters, calculated fields, filters, a dashboard. One worksheet uses a table calculation in a form not migrated, and is flagged. |
| `demo_mixed.twb` | Harder cases, some flagged and some migrated since: a published source, a non-BigQuery source, relationships, an extract, blending, a user function, a bin, top N, an unknown element. |
| `Sales_DS.tds` | A data source file for the published source in `demo_mixed.twb`. |
