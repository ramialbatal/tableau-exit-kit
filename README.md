<div align="center">

<img src="docs/how-it-works.svg" alt="How it works: a Tableau workbook goes in; a live Claude dashboard and a migration report come out, through seven steps: read, translate, build queries, check, build, verify, report. BigQuery is read, never written." width="100%">

**Turn a Tableau workbook into a live Claude dashboard on BigQuery.**
A free, open-source Claude skill.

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

1. Download `tableau-exit-kit.zip` from [Releases](https://github.com/ramialbatal/tableau-exit-kit/releases).
2. In Claude: Customize, Skills, "+", Create skill, Upload a skill. Pick the zip.

## Use

Start a chat, attach your workbook, and say **"Migrate this Tableau workbook."**
Claude asks which BigQuery project should run and pay for the queries.

If the workbook uses data sources published on Tableau Server, Claude asks
for those files too (`.tds` or `.tdsx`). If a `.twbx` is too big to attach,
save it as `.twb` in Tableau: the skill does not need the data inside.

## What you get

- A **live dashboard**: bar, line and text charts, headline numbers, filters
  and parameters, and maps of countries, US states and cities.
- A **migration report** in plain words.

Not yet supported: blending, maps of ZIP codes, counties or custom shapes,
and a few rarer features. See [DESIGN.md](DESIGN.md) for the full list.

## Access, sharing and cost

- **Read-only.** It only runs `SELECT`s. Give the connector a read-only role.
- **Private by default.** The dashboard is yours until you share it.
  Sharing it with live data needs an organization plan; elsewhere, only you see numbers.
- **Each viewer's own access applies.** Someone who cannot read a table sees
  no numbers for the charts that use it.
- **Queries cost money.** They are billed to the project you choose, during
  the migration and every time the dashboard loads. A chart whose query
  would scan more than 100 GB is not migrated.
- **No secrets copied.** Extract data is never opened; usernames, servers
  and tokens are left out.

## How well it works

Tested on about 490 public workbooks (Tableau 8.2 to 2026.3). On four test
workbooks opened in Tableau on the same BigQuery data, all 43 migrated
sheets matched Tableau's numbers. Details: [`truth/`](truth/README.md),
[`evaluation/`](evaluation/README.md).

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
and [us-atlas](https://github.com/topojson/us-atlas) (ISC). Cities:
[GeoNames](https://www.geonames.org/) (CC BY 4.0) via
[geonamescache](https://github.com/yaph/geonamescache) (MIT).

Tableau is a trademark of Salesforce; Claude is a trademark of Anthropic.
This project is not affiliated with or endorsed by either. Licence: [MIT](LICENSE).
