<div align="center">

# Tableau exit kit

**Turn a Tableau workbook into a live Claude dashboard on BigQuery.**

<img src="docs/how-it-works.svg" alt="How it works: a Tableau workbook goes in; a live Claude dashboard and a migration report come out, through seven steps: read, translate, build queries, check, build, verify, report. BigQuery is read, never written." width="100%">

[![CI](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/ramialbatal/tableau-exit-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

</div>

## How it works

You give Claude a `.twb` or `.twbx` file. The skill's scripts, not Claude's
guesses, do the work:

1. **Read** the workbook and list what can migrate.
2. **Translate** its calculated fields to BigQuery SQL.
3. **Build** one query per chart.
4. **Check** each query on BigQuery: a dry run, then one real run.
5. **Build** a Claude dashboard whose charts query BigQuery live.
6. **Verify** it by running every query again, and against Tableau's own numbers, read from BigQuery's job history or from a download you give.
7. **Report** what migrated, what did not, and why.

A sheet that cannot migrate gets a card on the dashboard saying why. A
formula it cannot translate safely is left out, never guessed.

## You need

- Claude with code execution on (Settings, Capabilities).
- The Google Cloud BigQuery connector in Claude, signed in with an account
  that can read your workbook's datasets.
- Your data in BigQuery. Other warehouses are not supported.

## Install

1. Download [`tableau-exit-kit.zip`](https://github.com/ramialbatal/tableau-exit-kit/releases/latest/download/tableau-exit-kit.zip) from the [latest release](https://github.com/ramialbatal/tableau-exit-kit/releases/latest).
2. In Claude: Customize, Skills, "+", Create skill, Upload a skill. Pick the zip.

## Use

Start a chat, attach your workbook, and say **"Migrate this Tableau workbook."**
Claude shows which BigQuery project will run and pay for each data source's
queries, and asks you to confirm or change it.

If the workbook uses data sources published on Tableau Server, Claude asks
for those files too (`.tds` or `.tdsx`). If a `.twbx` is too big to attach,
save it as `.twb` in Tableau: the skill does not need the data inside.

## What you get

A **live dashboard** that reads and looks like the Tableau one, and a
**migration report** in plain words.

- **Charts in Tableau's own shapes:** bars, lines, areas, dual axes, pies,
  scatter plots, histograms, tree maps, Gantt bars, box plots, crosstabs,
  headline numbers, grids of small charts, and maps (countries, US states,
  counties, ZIP codes, cities).
- **Copied from the workbook:** titles, names, colours, sort order, number
  formats, tooltips, labels, and where each chart stands on a dashboard.
- **The analysis:** calculated fields (level of detail too), table
  calculations, totals and subtotals, reference lines and trend lines,
  sets, groups and bins, joins, unions, relationships and blends.
- **Interaction:** filters, parameters, click to filter, and highlighting.

## Not supported yet

A sheet that cannot migrate gets a card on the dashboard saying why. The
other sheets still migrate, and the report lists everything left out.

**A sheet does not migrate if it uses:**

| Area | Not supported |
|---|---|
| Data | Initial SQL, BigQuery legacy SQL, all the files of a folder, some rarer relationships and blends |
| Maps | Spatial files, and places such as area codes or European regions |
| Analytics | Forecasts, clusters, R or Python scripts (`SCRIPT_`) |
| Formulas | Spatial functions, raw SQL (`RAWSQL_`), `PREVIOUS_VALUE`, a few rarer forms |
| Filters | Wildcard filters and a few rarer kinds |
| Security | User filters and functions such as `USERNAME()`. Set the rule in BigQuery instead |

**The sheet migrates, but these are left out:**

- Actions that open a link, go to another sheet, or change a parameter or a set.
- Some totals: of table calculations, of most level of detail expressions,
  and on blended or related tables. The chart says so.
- A reference line's confidence interval.
- Images, web pages and extensions on a dashboard.
- Stories (their sheets still migrate), and phone and tablet layouts.

**These differ from Tableau.** The numbers are the same.

- **Styling:** fonts, text colours, borders and exact sizes are the
  dashboard's own. Date formats and non-US currency formats too.
- **Filters:** a list filter with more than 200 values, or a value of more
  than 100 characters, stays at the choice saved in the workbook.
- **Click to filter:** one mark at a time, and the dashboard opens with
  nothing chosen.
- **A few chart kinds** (such as a density heat map) are shown as a table.
- **Small things:** custom picture shapes become circles; ZIP codes are dots,
  not areas; a chart inside a tooltip is not drawn; past forty values, the
  smallest share one grey.

## Access, sharing and cost

- **Read-only.** It only runs `SELECT`s. Give the connector a read-only role.
- **Migrate workbooks you trust.** A workbook's names, formulas and comments
  are read by Claude, and a hostile one could be written to mislead it. The
  skill limits the harm: Claude writes no SQL and no dashboard itself, the
  role is read-only, and nothing is shared. For a workbook from someone you
  do not know, use a chat with no other connector switched on (mail, files,
  chat tools). On the dashboard, such text is shown as plain text.
- **Private by default.** The dashboard is yours until you share it.
  Sharing it with live data needs an organization plan; elsewhere, only you see numbers.
- **Each viewer's own access applies.** Someone who cannot read a table sees
  no numbers for the charts that use it.
- **You choose who pays.** Queries are billed to the BigQuery project you
  confirm, and they run each time someone opens the dashboard, so viewers
  need permission to run queries in that project. The report shows how much
  data each opening scans. A chart that would scan more than 100 GB is not
  migrated.
- **No secrets copied.** Extract data is never opened; usernames, servers
  and tokens are left out.

## How well it works

- **Against Tableau itself.** Five test workbooks were opened in Tableau
  Desktop on the same BigQuery data. All 65 sheets show Tableau's
  numbers (three checked partly by hand, where Tableau could not export a
  sheet with pages or run a function on BigQuery). A test compares them on
  every change: [`truth/`](truth/README.md). Four public workbooks on
  Tableau's Superstore sample data were also checked: 34 of 34 sheets match.
- **On real workbooks.** On 214 public workbooks (Tableau 8.2 to 2026.3),
  86% of the 1,332 sheets would migrate if their data were in BigQuery.
  This counts what the skill can turn into SQL, not whether the numbers
  are right. The workbooks are in [`evaluation/`](evaluation/README.md),
  so anyone can rerun it.

## For developers

The skill is the `skill/` folder: `SKILL.md` plus standard-library Python
scripts (3.11+). [DESIGN.md](DESIGN.md) explains every choice.

```bash
python tools/build_skill.py              # build the zip
pip install -e ".[dev]" && python -m pytest -q
```

## Credits and licence

Map outlines: [Natural Earth](https://www.naturalearthdata.com/) and US
Census (public domain) via [world-atlas](https://github.com/topojson/world-atlas)
and [us-atlas](https://github.com/topojson/us-atlas) (ISC). ZIP code
centres: US Census, via us-zips (MIT). Cities:
[GeoNames](https://www.geonames.org/) (CC BY 4.0) via
[geonamescache](https://github.com/yaph/geonamescache) (MIT). Tableau's named
gradients: [chartjs-plugin-colorschemes](https://github.com/nagix/chartjs-plugin-colorschemes) (MIT).

Tableau is a trademark of Salesforce; Claude is a trademark of Anthropic.
This project is not affiliated with or endorsed by either. Licence: [MIT](LICENSE).
