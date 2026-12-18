<div align="center">

<img src="docs/banner.svg" alt="tableau-exit-kit: Tableau walks out with its suitcase, the charts jump out and run through the door that Claude holds open" width="760">

**A free, open-source Claude skill that migrates Tableau dashboards to Claude Dashboards,
for teams whose data lives in BigQuery.**

<sub>Also called: Tableau migration, BI migration, dashboard migration, Tableau to BigQuery SQL, Tableau workbook converter.</sub>

[![CI](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-4b6bfb)](https://agentskills.io)
[![Warehouse: BigQuery](https://img.shields.io/badge/warehouse-BigQuery-0969da)](#scope-of-v1)
[![Tried on Tableau 8.2 to 2026.3](https://img.shields.io/badge/tried%20on-Tableau%208.2%20to%202026.3-8250df)](#status)
[![Status: early, end to end](https://img.shields.io/badge/status-early%2C%20end%20to%20end-bc4c00)](#status)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[Status](#status) · [Use it](#use-it) · [Before you start](#before-you-start) · [What it will not do](#what-it-will-not-do) · [For developers](#for-developers)**

</div>

You do not need to know Python or a command line. You add the skill to
Claude once, then give Claude your workbook in a chat.

<p align="center">
  <img src="docs/how-it-works.svg" alt="How it works: one line runs from your Tableau workbook (.twb or .twbx), shown by the Tableau logo, to a live Claude dashboard and a migration report, shown by the Claude logo, through seven steps: read, translate, build queries, check, build, verify, report. Translate, check and verify read BigQuery, which is never written to." width="100%">
</p>

## Status

Early, but complete end to end: all eight steps are built.

| Step | What it does |
|---|---|
| Read | Reads the workbook and says what can migrate and why the rest cannot |
| Translate | Turns its calculated fields into BigQuery SQL |
| Build queries | Writes the query for each chart, keeping Tableau's order of filters |
| Check | Dry-runs and runs every query once on BigQuery before anything is stored |
| Build | Creates a live Claude dashboard: charts, filters, maps, one card per sheet it could not migrate |
| Verify | Reads the dashboard back, runs every query again, and compares with Tableau's numbers if you give them |
| Report | Writes a plain report of what migrated, what did not and why, and who can see what |

What migrates today: bar, line and text charts and headline numbers;
calculated fields, including FIXED; filters of every common kind, including
Top N, conditions and relative dates; groups, sets and bins; parameters and
Tableau's filter controls, as dashboard filters; maps of countries, US
states and cities; table calculations (running totals, rank, percent of total and
most table functions) and relationships between tables. What does not yet:
maps of ZIP codes, counties or shapes from spatial files, blending, and a few rarer
features. Every sheet that does not migrate gets a
card on the dashboard that says why.

What it has been tried on: about 490 public workbooks (19 of Tableau's own
samples, 71 from expert Tableau books and 402 from GitHub), written by
Tableau 8.2 to 2026.3. If their data were in BigQuery, nothing in 89% of the
sheets in the GitHub set would stop them (247 workbooks whole), and in 81%
in the expert set (19 whole); `tools/coverage.py` counts this. Compiling
them through to SQL, with the column types each workbook records, 68% and
44% come out (`tools/coverage_compiled.py`; a lower bound, as those types
are a guess where the workbook records none).

**Checked against Tableau itself.** On 15 December 2026 four test
workbooks were opened in Tableau Desktop on the same BigQuery data, and
every sheet's numbers exported: all 43 sheets the skill migrates show
Tableau's numbers (one, a sheet with pages, checked by hand), including level of detail totals, sets, pivots, table
calculations and relationships. The workbooks, Tableau's exports and the
comparison are in [`truth/`](truth/README.md); a test compares them on
every change.

The 214 public workbooks whose licences allow it
are in [`evaluation/`](evaluation/README.md), with their sources pinned and
their licences alongside, so anyone can rerun the numbers.

## Use it

1. **Get the skill.** Download `tableau-exit-kit.zip` from this repository's
   Releases page.
2. **Add it to Claude.** In Claude, open Customize, then Skills. Press "+",
   then "Create skill", then "Upload a skill", and choose the zip. If you do
   not see Skills, turn on code execution in Settings, under Capabilities.
3. **Connect BigQuery.** In Claude, connect the Google Cloud BigQuery
   connector with an account that can read the datasets your workbook uses.
   Without it, Claude can still read the workbook and tell you what would
   migrate.
4. **Give Claude your workbook.** Start a chat, attach your `.twb` or `.twbx`
   file and say: *Migrate this Tableau workbook.* Claude asks you once which
   BigQuery project the dashboard's queries should run and bill in.

You get a Claude dashboard, private to you until you share it, and a
migration report. Each chart runs live on BigQuery with the access of the
person viewing it.

Two tips:

- If your workbook uses data sources published on Tableau Server, Claude
  will ask you to download those too (`.tds` or `.tdsx`).
- A `.twbx` can be large because it carries a copy of the data. If it is too
  large to attach, save the workbook as `.twb` in Tableau. That file has no
  data in it, and it is all the skill needs.

## Before you start

- Connect BigQuery in Claude with a role that can only read the datasets
  your dashboards need. This is what keeps the migration read-only.
- Each viewer's own BigQuery access applies. Someone without access to a
  table sees no numbers for the charts that read it.
- To share a migrated dashboard with live data, you need an organization
  plan. On a personal plan only you see the numbers.

## What it will not do

- Write to your warehouse. It is read-only.
- Share anything. Dashboards stay private until you share them.
- Guess. A formula it cannot translate safely is left out and reported.
- Hide doubt. A dashboard whose numbers were not checked against Tableau says so on the page.
- Read your data extracts or copy your passwords. Embedded data is never
  opened, and connection usernames, servers and tokens are left out.

It asks you something at most once, before it creates anything, and only for
decisions that are yours: access rules, cost, or replacing someone's edits.
Everything else it handles and reports.

## Scope of v1

Tableau to Claude Dashboards, BigQuery only. Details in
[DESIGN.md](DESIGN.md#12-scope-for-v1).

## For developers

The skill is the `skill/` folder: a playbook for Claude (`SKILL.md`), Python
scripts that Claude runs, and the map outlines (`skill/assets/geo`). The
scripts use only the standard library, so they run wherever Claude runs
Python. Python 3.11 or later. [DESIGN.md](DESIGN.md) explains every choice.

The stages that need no warehouse, on the demo workbook:

```bash
python skill/scripts/inventory.py tests/workbooks/demo_sales.twb --out out
python skill/scripts/translate.py --inventory out/inventory.json --schema tests/schemas/demo_sales.schema.json --out out
python skill/scripts/compile.py --inventory out/inventory.json --metrics out/metrics.json --out out
```

The rest call BigQuery through Claude's connector, so Claude runs them; see
`skill/SKILL.md`. Build the zip with:

```bash
python tools/build_skill.py
```

The tests need `pytest`, `sqlglot` and `duckdb` (they run the generated SQL
on a small dataset whose answers were worked out by hand):

```bash
python -m pytest -q
```

Tools for maintainers: `tools/coverage.py` (what blocks the sheets of a set
of workbooks), `tools/make_truth_workbook.py` (workbooks for checking
against Tableau itself) and `tools/make_geo.py` (rebuilds the map files).

## Map data

Maps of countries and US states draw outlines from
[Natural Earth](https://www.naturalearthdata.com/) (public domain) and the US
Census Bureau's cartographic boundaries (public domain), as packaged in
TopoJSON by [world-atlas](https://github.com/topojson/world-atlas) and
[us-atlas](https://github.com/topojson/us-atlas) (ISC licence, Mike Bostock).
`tools/make_geo.py` rebuilds `skill/assets/geo` from those sources.

Maps of cities place each city from [GeoNames](https://www.geonames.org/)
(CC BY 4.0), cities of 15,000 people or more, as packaged by
[geonamescache](https://github.com/yaph/geonamescache) (MIT licence, Ramiro
Gómez). `tools/make_cities.py` rebuilds `skill/assets/geo/cities.json`.

Tableau and the Tableau logo are trademarks of Salesforce. Claude and the Claude
logo are trademarks of Anthropic. They appear here only to say which products this
tool works with. This project is not affiliated with, or endorsed by, either company.

Licence: [MIT](LICENSE).
