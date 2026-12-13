# Demo workbooks

These files are **written by hand** from knowledge of the Tableau file
format. They were not exported from Tableau, and they hold synthetic names
only.

They prove the parser does what it was written to do. On their own they do
not prove the parser matches what Tableau really writes.

That second check is done against Tableau's own public sample files (see
`samples/SOURCES.md`). The forms found there are copied, with synthetic
names, into `tests/test_real_forms.py`. None of those samples connects to
BigQuery, so the BigQuery connection in these demo files is still unchecked
against a real export.

| File | What it covers |
|---|---|
| `demo_sales.twb` | The supported path: one BigQuery table, parameters, calculated fields, filters, a dashboard. One worksheet uses a table calculation and is flagged. |
| `demo_mixed.twb` | The flagged cases: a published source, a non-BigQuery source, relationships, an extract, blending, a user function, a bin, top N, an unknown element. |
| `Sales_DS.tds` | A data source file for the published source in `demo_mixed.twb`. |
