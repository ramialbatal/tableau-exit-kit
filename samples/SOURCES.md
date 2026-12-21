# Sample files

Workbooks and data sources downloaded on 13 December 2026 from Tableau's own
public repositories on GitHub, all under the MIT licence. They are used to
tune the parser on files that Tableau really wrote.

This folder is in `.gitignore`. Copies of the workbooks, pinned to a commit
and with their licences, are now in `evaluation/` (set `tableau`).

| Folder | Repository | Branch |
|---|---|---|
| `document-api-python/` | github.com/tableau/document-api-python | master |
| `server-client-python/` | github.com/tableau/server-client-python | development |
| `tabcmd/` | github.com/tableau/tabcmd | main |
| `connector-plugin-sdk/` | github.com/tableau/connector-plugin-sdk | master |

Each file keeps its path inside its repository. One large file was skipped
(`samples/show_workbook_info/geocoding.twbx`, 68 MB).

What they cover: 19 workbooks and 20 data source files, written by Tableau
versions 8.2 to 2026.3.

What they do not cover: none of them connects to BigQuery. The BigQuery
connection settings the parser reads were checked later on real files: the
public BigQuery workbooks in `evaluation/` (set `bigquery`) and Tableau's own
save of a truth workbook on BigQuery (`truth/tableau-2026-12-16/`).

To run the parser's checks against them:

```bash
python -m pytest -q tests/test_real_forms.py
```

```bash
python skill/scripts/census.py samples --out out
```
