# Code review and evaluation, 14 December 2026

A full review of tableau-exit-kit, in two passes on the same day. Every
module was read line by line: first the parts that decide what runs and what
is trusted (the query builder, stage 5's SQL checker and judge, the file
loader, the Tableau comparison, stage 7), then the rest (the parser, the
formula reader and translator, the catalogue, parameters, the dashboard
builder, the report). Around the reading: lint, dead-code search, line and
branch coverage, the whole corpus compiled and passed through stage 5's
check, and 12,000 damaged workbooks run through stages 2 to 6. What was
found was fixed and tested in the same pass. This page records the facts,
the fixes, and what is still not proven.

> This is a record of the review as it was on 14 and 15 December 2026, and
> its numbers are from then. For the current numbers see
> [`evaluation/README.md`](../evaluation/README.md) and
> [`truth/README.md`](../truth/README.md); for what changed since,
> [DESIGN.md section 19](../DESIGN.md#19-changes-since-v01).

## The code

| Part | Lines | What it does |
|---|---|---|
| `skill/scripts/exitkit/` (19 modules) | 7,130 | The engine, Python standard library only |
| `skill/scripts/exitkit/charts.js` | 444 | Charts and maps on the dashboard page (d3) |
| `skill/scripts/*.py` (8 scripts) | 600 | One command line per stage |
| `tests/` (20 files) | 4,637 | 1,072 tests |
| `tools/` | | Truth workbooks, map data, coverage, sandbox data, packaging |

The runtime needs nothing beyond Python 3.11. Tests use pytest, sqlglot and
DuckDB. CI runs every push on Python 3.11 and 3.13.

**Architecture.** One script per stage, each reading the files the stage
before wrote and writing its own, with a version on every file. Every
script prints one JSON object and exits 0 (ok), 3 (stop, with a reason the
person can act on) or 4 (a bug in the skill). The modules follow the stages:

```
loader  -> parse (inventory)         stage 2  read the workbook safely
calc, formula, rules -> catalogue    stage 3  formulas to BigQuery SQL
query                                stage 4  one query per worksheet
sqlcheck, checks, params             stage 5  check and run each query
build, charts.js, geo                stage 6  the Claude dashboard
parity, verify                       stage 7  compare, give a status
report                               stage 8  the migration report
```

Each later stage trusts nothing it reads: stage 4 to 6 refuse a file from
another version (TEK-S010), and stage 5 checks every query, as written and
with its saved values filled in, before anything runs.

## Checks run in this review

| Check | Result |
|---|---|
| Tests | 1,044 pass, on Python 3.11 and 3.13 |
| Line and branch coverage | 94% overall (15 December). Before: 92%. Lowest: `cli.py` 81% (the crash handler), `parity.py` 85%, `verify.py` 86%, `query.py` 87%; `params.py` now 99%, `report.py` 95% |
| Lint (pyflakes, bugbear) | Clean, but for one harmless default argument (a frozen dataclass) |
| Damaged workbooks | 12,000 real workbooks with parts removed or changed, every source made BigQuery, through stages 2 to 6 (10,000 sheets compiled): no crash. 120 of them run on every CI push |
| Dead code | Two unused constants, removed |
| Unsafe HTML in the page code | None: no `innerHTML`, `eval` or `document.write`; every label is escaped |
| Speed and memory | All 473 GitHub and BigQuery workbooks read and compiled in 4 seconds (median 8 ms each), peak memory 26 MB |
| Corpus through stage 5 | Every query compiled from a real BigQuery workbook passes stage 5, except one workbook whose custom SQL reads a dataset its connection does not name, which is refused by design |

## Found and fixed

| What | Effect before the fix | Fix |
|---|---|---|
| Stage 5's checker took the `FROM` in `EXTRACT(WEEK(SUNDAY) FROM x)` for a table | Every sheet with a week number or a relative week was refused before it ran | The checker finds the bracket that holds a `FROM`. Every query the truth tests run now passes the checker first, so this cannot come back unseen |
| A real parameter saved as `3.` (Tableau's form) was not read | 11 sheets of the corpus (all bin sizes) refused for a missing value | Numbers with a bare point are read |
| A total of a FIXED value was taken over rows | `AVG({FIXED [Customer]: SUM(Sales)})` weighted customers by their number of orders; SUM of a coarser FIXED counted once per order | Totals of level of detail values are worked out at their grain, as Tableau's documentation says (DESIGN.md 7.1). INCLUDE and EXCLUDE built on the same model |
| A filter card changed every sheet on its dashboard that filtered the same field | A sheet with its own filter moved with another sheet's card | A card follows the sheet its zone names; a shared filter's card, every sheet sharing it |
| Stage 5's judge crashed on a byte or row count that was not a number, or on an error text in place of answers | A bug exit instead of a clear failure | Each is a failure with a code |
| The Tableau comparison read `NaN` and `Infinity` as numbers | A crash comparing them | They are not numbers there |
| A `metrics.json` from an earlier version reached stage 4 | A crash inside stage 4 | Refused with TEK-S010 at stages 4 to 6 |
| The scripts of stages 4 to 8 had no test of their own | Wiring errors between stages could pass CI | `tests/test_end_to_end.py` runs all eight stages through their command lines, with BigQuery's answers made by DuckDB on the sandbox data |
| The report described every named step as a FIXED one | A field with INCLUDE, EXCLUDE or a total of level of detail values stopped stage 8 | Each kind of step is written out in words |
| A range parameter's bound saved as `1.` was dropped | A range with no lower or upper limit on the page | Read, as every number Tableau writes |
| Tableau writes a quote inside a text value by repeating it (`'O''Hanrahan'`) | Those formulas were refused | Read, as Tableau's help describes |
| The week start went into SQL as written in the workbook | A crafted workbook could put text into `WEEK(...)` (stage 5 would still have refused another table or statement) | Only a day's name is kept |
| A stored-document or Tableau file of the wrong shape | A crash in stage 7 | Stops with TEK-S010 |
| Two dashboards with names that differ only in punctuation | Two sections with one id on the page | Section ids are unique |

Smaller tidying: every `zip` says whether its lengths must match; one place
works out a total's type; join names are read by the same function as every
other bracketed name; the stage 4 docstring describes the steps it builds.

## Datasets

| Dataset | Size | Used for |
|---|---|---|
| Truth tables in `tests/test_query.py` | 8 orders, 3 customers, with Nulls, quotes, commas, ties, negatives | Answers worked out by hand |
| Sandbox orders (`tools/sandbox.sql`) | 400 orders in 2025, plus small map tables | The demo dashboards, BigQuery checks, the end-to-end test |
| GitHub set | 402 public workbooks from 366 repositories | Coverage |
| Expert set | 71 workbooks from four Packt books | Coverage |
| BigQuery set | 71 public workbooks with a BigQuery source | Coverage, stage 5 on real connection settings |
| Tableau set | 22 of Tableau's own samples | Parser forms |

The 214 whose licences allow it (MIT, Apache-2.0, BSD) are now in
`evaluation/`, each pinned to the commit it came from and checked against
it, with its licence text. The other 355 are listed by URL. See
`evaluation/README.md`.

## Results

If the data were in BigQuery, nothing at stage 2 would stop these
(`tools/coverage.py`; 15 December 2026, after table calculations and
relationships):

| Set | Worksheets | Whole workbooks | Before (14 December) |
|---|---|---|---|
| GitHub, all 402 | 89% | 247 | 60%, 85 |
| Expert | 81% | 19 | 58%, 12 |

Compiled through stage 4, with the column types each workbook records
(`tools/coverage_compiled.py`, a lower bound): GitHub 68% (124 whole),
expert 44% (4 whole). What stage 4 still refuses most: relationship sheets
with a level of detail expression, a set or a Top N filter (44), with a
table calculation (32), or with a filter on another table (25); percent of
total of a calculated field (14).

The sole blockers left at stage 2: maps not drawn yet (61 GitHub, 24
expert), sets, groups and bins in forms not covered (47, 10), table
calculations Tableau writes in ways not read (28, 11).

## Checked against Tableau

The session of 15 December 2026, in Tableau Desktop on the sandbox data:
all 43 sheets the skill migrates in the four truth workbooks show Tableau's
numbers (P1, a sheet with pages, checked by hand: View Data lists every
page). Tableau's exports are in `truth/tableau-2026-12-15/`, and
`tests/test_truth.py` compares every sheet with them. Found in the session
and fixed: four ways the generated test workbooks differed from Tableau's
own, and four ways stage 7 misread Tableau's downloads.

## What is not proven yet

- ~~**G1 (a group) was not checked**~~: checked in the second Tableau
  session (16 December 2026), on a group made in Tableau itself.
- **No real company workbook has been run.** All workbooks so far are public.
- **The page has been tested in a browser by one person only.** A viewer
  with a different account has not opened a shared dashboard yet.
