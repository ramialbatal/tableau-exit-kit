# Tableau Exit Kit

A free, open-source Claude skill that migrates Tableau dashboards to Claude
Dashboards, for teams whose data lives in BigQuery.

> Give me your Tableau workbook, I will migrate it.

**Status:** early. The first of the pipeline's working stages is built: the
skill reads a workbook and reports what can and cannot migrate. It does not
build dashboards yet. See [DESIGN.md](DESIGN.md) for the plan and its
milestones.

The parser has been tuned on 19 workbooks and 20 data source files from
Tableau's own public samples, written by Tableau 8.2 to 2026.3. It reads all
of them without meeting a part it does not know. None of those samples
connects to BigQuery, so the BigQuery connection settings have not yet been
checked against a real export.

Not affiliated with Tableau, Salesforce or Anthropic.

## Try it

```bash
python skill/scripts/inventory.py tests/workbooks/demo_sales.twb --out out
```

```bash
python -m pytest -q
```

Needs Python 3.11 or later and `defusedxml` (`pytest` for the tests).

## Before you start

- Connect BigQuery in Claude with a role that can only read the datasets
  your dashboards need. This is what keeps the migration read-only.
- To share a migrated dashboard with live data, you need an organization
  plan. On a personal plan only you see the numbers.

## How it will work

1. You export your Tableau workbook (`.twb` or `.twbx`). If it uses data
   sources published on Tableau Server, download those too (`.tds` or `.tdsx`).
2. The skill reads it and lists every data source, formula, filter and chart.
3. Each chart's query is rebuilt as BigQuery SQL by tested rules. Anything else is flagged.
4. Each Tableau dashboard is rebuilt as a Claude dashboard with live queries.
5. You get a report: what migrated, what did not, and which numbers are verified.

It asks you something at most once, before it creates anything, and only for
decisions that are yours: access rules, cost, or replacing someone's edits.
Everything else it handles and reports.

## What it will not do

- Write to your warehouse. It is read-only.
- Share anything. Dashboards stay private until you share them.
- Guess. A formula it cannot translate safely is left out and reported.
- Hide doubt. A dashboard whose numbers were not checked against Tableau says so on the page.

## Scope of v1

Tableau to Claude Dashboards, BigQuery only. Details in
[DESIGN.md](DESIGN.md#12-scope-for-v1).
