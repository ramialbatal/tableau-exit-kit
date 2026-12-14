<div align="center">

<img src="docs/banner.svg" alt="tableau-exit-kit: Tableau walks out with its suitcase, the charts jump out and run through the door that Claude holds open" width="760">

**A free, open-source Claude skill that migrates Tableau dashboards to Claude Dashboards,
for teams whose data lives in BigQuery.**

<sub>Also called: Tableau migration, BI migration, dashboard migration, Tableau to BigQuery SQL, Tableau workbook converter.</sub>

[![CI](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-4b6bfb)](https://agentskills.io)
[![Warehouse: BigQuery](https://img.shields.io/badge/warehouse-BigQuery-0969da)](#scope-of-v1)
[![Tried on Tableau 8.2 to 2026.3](https://img.shields.io/badge/tried%20on-Tableau%208.2%20to%202026.3-8250df)](#status)
[![Status: early](https://img.shields.io/badge/status-early-bc4c00)](#status)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[Status](#status) · [Use it](#use-it) · [Before you start](#before-you-start) · [What it will not do](#what-it-will-not-do) · [For developers](#for-developers)**

</div>

You do not need to know Python or a command line. You add the skill to
Claude once, then give Claude your workbook in a chat.

## Status

Early. Two of the eight steps are built:

| Step | State |
|---|---|
| Read the workbook and say what can and cannot migrate | Built |
| Translate its formulas to BigQuery SQL | Built |
| Rebuild each chart's query, check it, build the dashboards, verify, report | Not built yet |

So today you get an assessment of your workbook and its formulas in
BigQuery SQL. You do not get dashboards yet. See [DESIGN.md](DESIGN.md) for
the plan.

What it has been tested on: 19 workbooks and 20 data source files from
Tableau's own public samples, written by Tableau 8.2 to 2026.3. None of them
connects to BigQuery, so the BigQuery connection settings and the generated
SQL have not yet been checked against a real BigQuery workbook.

## Use it

1. **Get the skill.** Download `tableau-exit-kit.zip` from this repository's
   Releases page.
2. **Add it to Claude.** In Claude, open Customize, then Skills. Press "+",
   then "Create skill", then "Upload a skill", and choose the zip. If you do
   not see Skills, turn on code execution in Settings, under Capabilities.
3. **Give Claude your workbook.** Start a chat, attach your `.twb` or `.twbx`
   file and say: *Migrate this Tableau workbook.*

Claude reads the file and tells you, in plain words, which worksheets can
move as they are, which cannot, and why.

Two tips:

- If your workbook uses data sources published on Tableau Server, Claude
  will ask you to download those too (`.tds` or `.tdsx`).
- A `.twbx` can be large because it carries a copy of the data. If it is too
  large to attach, save the workbook as `.twb` in Tableau. That file has no
  data in it, and it is all the skill needs.

## Before you start

- To translate formulas, connect BigQuery in Claude with a role that can
  only read the datasets your dashboards need. This is what keeps the
  migration read-only.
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

The skill is the `skill/` folder: a playbook for Claude (`SKILL.md`) and
Python scripts that Claude runs. The scripts use only the standard library,
so they run wherever Claude runs Python. Python 3.11 or later.

```bash
python skill/scripts/inventory.py tests/workbooks/demo_sales.twb --out out
```

```bash
python skill/scripts/translate.py --inventory out/inventory.json --schema tests/schemas/demo_sales.schema.json --out out
```

```bash
python tools/build_skill.py
```

The tests need `pytest` and `sqlglot`:

```bash
python -m pytest -q
```

Tableau and the Tableau logo are trademarks of Salesforce. Claude and the Claude
logo are trademarks of Anthropic. They appear here only to say which products this
tool works with. This project is not affiliated with, or endorsed by, either company.

Licence: [MIT](LICENSE).

## Map data

Maps of countries and US states draw outlines from
[Natural Earth](https://www.naturalearthdata.com/) (public domain) and the US
Census Bureau's cartographic boundaries (public domain), as packaged in
TopoJSON by [world-atlas](https://github.com/topojson/world-atlas) and
[us-atlas](https://github.com/topojson/us-atlas) (ISC licence, Mike Bostock).
`tools/make_geo.py` rebuilds `skill/assets/geo` from those sources.
