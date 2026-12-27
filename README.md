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
6. **Verify** it by running every query again, and against Tableau's numbers if you give them.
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

- A **live dashboard**: bars (stacked and side by side), lines, pies and
  donuts, scatter plots, tables, headline numbers, filters
  and parameters, calculated fields (level of detail too), table
  calculations, sets, groups and bins, joins, relationships and blends, and
  maps of countries, US states, counties, ZIP codes and cities, with layers.
- A **migration report** in plain words.

## Not supported yet

**These stop a sheet from migrating.** It gets a card on the dashboard that
says why; the other sheets still migrate.

- **Data:** all the files of a folder, initial SQL, BigQuery legacy
  SQL, and some rarer relationships and blends.
- **Maps:** shapes from a spatial file, and places such as area codes or
  European regions. ZIP codes are dots at their centre, not filled areas.
- **Analytics:** forecasts, clusters, and R or Python scripts (`SCRIPT_`
  functions).
- **Filters:** wildcard filters and a few rarer forms.
- **Functions:** spatial functions and raw SQL (`RAWSQL_`), among others.
- **Table calculations:** `PREVIOUS_VALUE`, and a few rarer forms.
- **Row-level security:** sheets that use user filters or functions such as
  `USERNAME()`. Set the rule in BigQuery instead.

**These are left out; the sheet still migrates.** The report lists them.

- Dashboard actions other than click to filter and highlighting: links, going
  to another sheet, and changing a parameter or a set.
- A reference line's confidence interval.
- Totals of table calculations (running totals, percent of total), of most
  level of detail expressions, and on blended or related tables. The other
  totals and subtotals are drawn. Where one is left out, the chart says so.
- Images, web pages and extensions on a dashboard.
- Stories (their sheets still migrate), and phone and tablet layouts.

**These look different.** The numbers are the same.

- Charts are drawn in Tableau's own shapes: bars, stacks, lines, areas, dual
  axes, grids of small charts, histograms, scatter plots, dots, Gantt bars,
  polygons, pies and donuts, tree maps, bubbles and maps. A few layouts, such
  as a heat map by density, are still a table with the same numbers.
- Reference lines, bands, distributions and box plots are drawn from the
  numbers on the chart, so they follow the filters. A line of a value the
  chart does not have is left out, and the card says so. A distribution or a
  box in a colour palette of Tableau's is in greys.
- Click to filter works as in Tableau: click a mark or a name on one chart and
  the others follow; click it again, or an empty spot, to let go. One mark is
  chosen at a time, and each click runs the other charts' queries again. A
  dashboard opens with nothing chosen.
- Highlighting works as the author set it, by pointing or by a click: the same
  values stay bright on every chart that has the field, and the rest fades. It
  runs no query.
- A filter card is a control of the dashboard: a list of text, whole numbers,
  dates or true and false (also one that excludes, and with "Null" for
  empty values), or a range. It stays at
  the choice saved in the workbook, and the report says so, when its field
  has more than 200 values or a value of more than 100 characters.
- Trend lines are fitted on the page to the marks shown: straight,
  logarithmic, exponential, power and polynomial, with their confidence bands.
- An author's own picture shapes are plain circles.
- Colours, a sheet's background, titles, axis titles, texts, the order of sheets and filters, and
  where each sheet stands on a dashboard are copied from the workbook, and so
  are hand-written tooltips and labels, and which marks have a label. Fonts,
  text colours, borders and sizes to the pixel are not, nor are
  a sheet drawn inside a tooltip, or a plain table's tooltip.
- A crosstab with more fields on Detail than its names show is a plain
  list, one row per value.
- Past forty values, a chart's smallest share one grey, unless the workbook
  gives them colours. Each is still drawn on its own.
- Sort order, number formats (such as $ or %) and renamed values are carried
  over, with exceptions: a sort the page cannot work out from its own rows
  becomes name order, and the card says so. Date formats, and currency formats that
  follow a country other than the US, use the dashboard's own style.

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
- **Queries cost money.** Each data source's queries are billed to the
  project you confirm for it, during the migration and every time the
  dashboard loads. Viewers need permission to run queries in that project.
  The dashboard and the report show how much data each opening scans.
  A chart whose query would scan more than 100 GB is not migrated.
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
