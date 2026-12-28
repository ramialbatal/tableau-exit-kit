# Tableau Exit Kit: Design

| | |
|---|---|
| Status | Built (skill 0.6.8, the current release); this design is kept up to date with the code |
| Date | First written 13 December 2026; last updated 27 December 2026 |
| Name | `tableau-exit-kit` |

## 1. Summary

A free, open-source Claude skill that migrates Tableau dashboards to Claude
Dashboards, for teams whose data lives in BigQuery.

The promise to the user is one sentence:

> Give me your Tableau workbook, I will migrate it.

One input (the workbook files), no questions up front, and one report at the
end that says what moved, what did not, and which numbers have been checked.
If a decision truly belongs to the user, the skill asks once, in one place,
before anything is created (section 13).

The migration has to feel seamless. That means two things. The common
workbook should migrate without the user rebuilding anything. And when
something cannot migrate, the user is told exactly what and why, with the one
thing they can do about it.

## 2. Goals and non-goals

### Goals

- Migrate a Tableau workbook to Claude Dashboards with no manual rebuilding.
- Cover the workbooks people actually have, not only the easy ones (see the
  census in section 17).
- The same inputs always give the same output (section 9 says which inputs).
- Never show a wrong number silently. Anything uncertain is labelled, on the
  dashboard itself and in the report.
- Never weaken a data access rule that is visible in the workbook, and say
  plainly which rules a workbook cannot show (section 11).
- Simple enough to try in an afternoon.
- Usable by someone who is not technical. The user adds the skill to Claude
  once and gives Claude a workbook. They never see a command line, and there
  is nothing to install: the scripts use only Python's standard library.

### Non-goals for v1

- Sources other than Tableau (Looker, Power BI).
- Warehouses other than BigQuery.
- Pixel-perfect copies of Tableau layouts.
- Ongoing monitoring ("Watch"). Planned for v2.
- Client-facing dashboards for people outside the organization.
- Any paid tier. The skill is free.

## 3. Background: how Claude dashboards work

These platform facts shape the design. They were checked on 13 December 2026
against the Dashboard type's own published instructions. They should be
re-checked before each release, since Claude Dashboards is in beta.

| Fact | Consequence for this design |
|---|---|
| A dashboard is a set of documents in its own store: one per saved query, plus the page that draws them. Claude writes them through a tool call. One document holds at most 256 KB. | We generate both from the workbook. Because Claude carries the text into the store, what is stored is compared with what was generated (section 9). |
| A saved query is one call of one tool on one connector, with fixed arguments. | The skill is written for the Google Cloud BigQuery connector: its query tool and the shape of its answer. |
| By default a live query runs for each viewer, with that viewer's own BigQuery access. | In this mode access control stays in BigQuery. |
| The owner can instead share their connector. Then every query runs with the owner's access, and the results are kept in the dashboard for everyone in the organization who can open it. | In this mode BigQuery rules about the viewer do not apply. The skill never shares a connector, and the report says what sharing would expose (section 11). |
| People outside the organization get no live data. On a personal plan that is everyone but the owner. | Client-facing use is out of scope. Sharing a migrated dashboard needs an organization plan, and the README says so. |
| Only read-only queries may be stored without the person's explicit approval. The platform does not read a call before running it. | The skill is SELECT-only. The hard control is a read-only BigQuery role, not the platform (section 11). |
| A filter is a blank in the query text, filled with the viewer's value. Nothing escapes the value. A rule on each blank limits what it may hold, and anyone who can open the dashboard can send any value the rule allows. | Each Tableau filter needs a rule that pins its values. Some Tableau filters cannot be expressed this way (section 7.3). |
| Changing one character of a query, or of a filter rule, stops a shared query for readers until the sharer approves it again, and removes a Certified mark. | A rerun never rewrites a query that did not change, and the report lists the ones that did. |
| A file attached to a dashboard is readable by everyone who can open it. | We never attach data as files. Live queries only. |
| A dashboard reports its own load errors. It also reports a single displayed number that differs from its source cell. Both only for the page the person has open. Charts, tables and values over several rows are not compared. | The page check is the last verification layer, and a narrow one (section 10). |
| A page waits about two minutes for a query. | Queries need a cost and time guard. |
| An editor can set how old a result may be before the query runs again. | Not set by the skill in this version: each opening runs the queries. |
| The page's scripts get `d3` and the dashboard's own helper. External scripts, modules and iframes are dropped. A displayed number is tied to its source by marks in the HTML. | Chart templates are written for that runtime and carry the marks. |
| The organization can certify exact queries. What is certified is the whole call, with its filter rules. | Certification applies to whole queries, not to single measures. It is not a home for the metric catalogue. Out of scope for v1. |

## 4. Principles

1. **Compiler, not chatbot.** Code does the migration. Claude fills gaps and
   carries the generated text into the dashboard. It does not write SQL or
   pages freehand.
2. **Fail closed.** Anything not understood is left out and reported, never
   guessed. This is an allowlist: the parser has a handler for every part of
   the workbook it accepts. A part with no handler flags the worksheet it
   belongs to.
3. **Read-only by default.** Nothing is written to the warehouse.
4. **No SQL from the model.** Every expression comes from a rule. A formula
   no rule covers is not migrated, and the report says so.
5. **Reproducible.** Stable ordering, canonical formatting and a manifest.
6. **Nothing vanishes.** Everything found in the workbook is accounted for in
   the report: migrated, replaced by a placeholder, or skipped, with a reason.
7. **Like Tableau when the data is bad.** Where Tableau shows Null for a bad
   row and carries on, the migrated query does the same. One bad row never
   blanks a dashboard.

## 5. Pipeline

```mermaid
flowchart LR
  A[Workbook files] --> B[1 Preflight]
  B --> C[2 Parse]
  C --> D[3 Translate]
  D --> E[4 Compile queries]
  E --> F[5 Check SQL]
  F --> G[6 Build dashboards]
  G --> H[7 Verify]
  H --> I[8 Report]
```

| # | Stage | Done by | Input | Output |
|---|---|---|---|---|
| 1 | Preflight | Code (part of stage 2) | Workbook | Go or stop, with a reason |
| 2 | Parse | Code | `.twb` / `.twbx`, optional `.tds` / `.tdsx` | `inventory.json` |
| 3 | Translate | Code, Claude for the schema read | `inventory.json`, `schema.json` | `metrics.json` |
| 4 | Compile queries | Code | `inventory.json`, `metrics.json` | `queries.json`, `queries/*.sql`, filter rules |
| 5 | Check SQL | Code for parsing and judging, Claude for the dry run and the trial run | `queries.json` | `checks.json`: pass or fail per query |
| 6 | Build | Code templates, written to the store by Claude | Checked queries, chart specs | One Claude dashboard, `manifest.json` |
| 7 | Verify | Code | Stored documents, new results, optional Tableau exports | Status per dashboard and per number |
| 8 | Report | Code | Everything above | `migration-report.md` |

The scripts make no network calls. Every call to BigQuery goes through
Claude's connector, so Claude passes the SQL in and the answer back.

### Stage notes

**1. Preflight.** It has no script of its own: stage 2 stops with a code and
a clear message if the workbook does not open or none of its data sources
point at BigQuery, and the run stops after stage 2 if BigQuery is not
connected in Claude. A workbook with some BigQuery sources goes ahead. The
other sources (Excel, Salesforce and so on) are listed and their worksheets
skipped.

**2. Parse.** A workbook is XML (`.twb`), or a zip that contains the XML
(`.twbx`). The parser extracts data sources, joins, custom SQL, calculated
fields, parameters, filters, worksheets, dashboards and their layout zones.
It resolves the internal field names in formulas to real columns. It does not
open embedded data extracts.

The column types come from the warehouse, not from the workbook. The workbook
keeps its own copy of each table's columns, and that copy can be out of date.
At the start of stage 3, the current columns and types of every table the
workbook uses are read through the connector into `schema.json`. A column the workbook uses
that is no longer there is found here, before any SQL is written.

Two cases that v0.1 skipped are read here:

- **An extract of a BigQuery source.** The workbook still holds the
  definition of the BigQuery tables or custom SQL behind the extract. That
  definition is migrated as a live query. Extract filters are applied in the
  query. The report says the numbers now come from live data, not from the
  last extract refresh.
- **A source published on Tableau Server.** Its definition is not in the
  workbook. If the user also gives the downloaded data source file (`.tds`
  or `.tdsx`), it is parsed like an embedded one. If not, the report names
  each missing data source and says to download it and run again.

**3. Translate.** See section 8.

**4. Compile queries.** See section 7.

**5. Check SQL.** Each query must parse as exactly one `SELECT` statement,
reference only the datasets the workbook's own connections name, and pass a
BigQuery dry run. The dry run also gives the bytes it would scan, which feeds
the cost guard: a query over the cap is never run for real, during the
migration or after. A query with filters is dry-run at its default values,
and so is each query that reads a filter card's values or a map's places.

A dry run checks the SQL against the tables. It cannot see an error that
depends on the data, a query that is too slow, or a result that is too large.
So each query that passes is then run once, at its default filter values,
with a job time limit (`jobTimeoutMs`, two minutes by default) that BigQuery
enforces. This trial run records the row count and the time taken.

**6. Build.** One Claude dashboard per workbook. Each Tableau dashboard is a
section of its page, and each worksheet becomes one saved live query plus one
chart drawn from a fixed template. A worksheet that is on no dashboard is not
dropped: it is drawn in a last section of its own.

A chart template is chosen from the worksheet's shelves, not only from its
mark type. Most worksheets are saved with the mark type "Automatic", and
Tableau then picks the chart from what is on the shelves. The builder applies
the same choice for the cases it supports and flags the rest.

**7. Verify.** See section 10.

**8. Report.** See section 6.

## 6. Files the pipeline produces

| File | Purpose |
|---|---|
| `inventory.json` | Everything found in the workbook, in a stable order. The single input to all later stages. |
| `schema-needs.json`, `schema.json` | The tables and columns the workbook uses, and their types as the warehouse has them now. |
| `metrics.json` | The metric catalogue: one entry per field that a migratable worksheet uses, with its Tableau formula, its SQL expression, how the SQL was produced, or the reason it was not translated. JSON, so every stage reads it with the standard library. The report shows it in readable form. |
| `queries.json`, `queries/<sheet>.sql` | Each worksheet's query, its columns and its filter blanks, or the reason it has none. The `.sql` files hold the exact SQL stored in the dashboard. |
| `checks-plan.json`, `checks.json` | What stage 5 asks BigQuery, and its verdict per query, with what one opening scans and costs. |
| `dashboard/plan.json`, `dashboard/writes.json` | The documents of the dashboard, and the ones to write. |
| `manifest.json` | The workbook's Claude dashboard, with a hash of each stored query, so a rerun updates instead of duplicating and leaves unchanged queries alone. |
| `verify-plan.json`, `verify.json` | What stage 7 reads and runs, and its verdict. |
| `migration-report.md` | What migrated, what did not and why, and the verification status of each dashboard. |

Sketch of a catalogue entry:

```yaml
- id: active_customers
  label: Active customers
  data_source: users
  tableau_formula: "COUNTD(IF [Last Login] >= DATEADD('day', -30, TODAY()) THEN [User Id] END)"
  fields: {Last Login: {column: last_login, type: DATE}, User Id: {column: user_id, type: INT64}}
  sql: "COUNT(DISTINCT IF(last_login >= DATE_SUB(CURRENT_DATE(), INTERVAL 30 DAY), user_id, NULL))"
  origin: rules        # rules | column | table
  formula_hash: "sha256:..."
  used_in: [exec_overview/kpi_active, retention/trend]
```

The SQL depends on the column types. If `last_login` were a `TIMESTAMP`, the
same formula would need a different expression, because BigQuery does not
compare a `TIMESTAMP` with a `DATE`.

## 7. Building the query for each worksheet

A Tableau worksheet does not store a query. It stores what is on its shelves,
and Tableau builds the query from that. Translating the formulas is one part.
This stage does the rest, and it is where most wrong numbers would come from.

### 7.1 Order of operations

Tableau applies filters and calculations in a fixed order. The generated SQL
keeps that order with named steps:

```
source    tables or custom SQL, with their joins
base      source, after extract filters, data source filters and context filters
fixed_n   one step per FIXED expression: grouped from base
filtered  base joined to each fixed_n, after dimension filters
lod_n     one step per INCLUDE or EXCLUDE expression: grouped from filtered,
          by the view's dimensions plus (INCLUDE) or minus (EXCLUDE) its own
total_n   one step per total of level of detail values: one value per grain
          row (the view's dimensions with those of its FIXED and INCLUDE
          expressions), then totalled to the view
result    grouped by the worksheet's dimensions, after measure filters
```

A total of level of detail values is not a total over rows. AVG({FIXED
[Customer] : SUM([Sales])}) by Region is the average over the region's
customers, each counted once, whether it sits on a shelf or inside a
formula. When the grain is the view's own (a coarser FIXED, any EXCLUDE),
Tableau ignores the total and shows the value: SUM and AVG give the same.
This follows Tableau's documentation ("Level of Detail Expressions and
Aggregation"), and is to be confirmed in the Tableau session. A level of
detail value used row by row, as in [Sales] - {FIXED ...}, stays a row
value.

The step that matters most: a `FIXED` expression is computed before ordinary
dimension filters and after context filters. So it is always its own grouped
step over `base`, joined back on its dimensions. It is never a window
function in a query that also carries the dimension filters, because SQL
would apply those filters first and change the number.

Top N filters are computed at the same point as `FIXED`: each is a step of
its own over `base`, ranking the field's values by its expression and
keeping the top or bottom N, joined back like `FIXED`. Ties at the edge are
broken by the value itself, so exactly N are kept; what Tableau does with
ties is to be checked against Tableau. A condition filter is a step of the
same kind.

### 7.2 Sources with several tables

- **One table, or custom SQL.** Migrated. A custom SQL query is not a
  table, so its column types cannot be described: stage 3 dry-runs the
  query itself (its parameters at their saved values, after stage 5's
  check) and reads the result's columns. A table function of one of the
  workbook's own datasets may be called from it.
- **Joins.** The join is written in the workbook. It is migrated as written.
- **Relationships.** Tableau chooses the join for each chart from the fields
  the chart uses, and totals each table at its own level before joining.
  Writing a relationship as one flat join counts rows twice. Migrated as
  section 7.5 says.

### 7.3 Filters and parameters

A dashboard filter is a blank in the query text with a rule on its values
(section 3). The rule is also the security boundary. So each Tableau filter
is mapped by kind:

| Tableau filter | In the Claude dashboard |
|---|---|
| A filter with no control shown on the dashboard | Written into the SQL as a constant. Viewers cannot change it. |
| A data source filter or extract filter | Written into the SQL as a constant, in `base`. |
| A list of values with a control | A blank with a rule that lists the allowed values (text, whole numbers, dates, true or false). The list is read from the data when the migration runs. A card that excludes takes the values to leave out. |
| A date or date range with a control | A blank with a date pattern as its rule. |
| A numeric parameter | A blank with a number rule, with the parameter's own minimum and maximum. |
| A text parameter with a fixed list | A blank with a rule that lists the values. |
| A free-text parameter | A blank whose rule allows short text a viewer can type: letters, digits, spaces and a few signs, 100 characters at most, or any length where the saved value is longer. A saved value with other signs cannot be sent, so the parameter is written in at its saved value instead, and the report lists it. |
| A relative date | Written into the SQL as saved. Viewers cannot change it. |
| A wildcard filter | Flagged. |

Known limits, each one reported per filter:

- A value of a list that contains a quote, a backslash, a comma or another
  sign a pick cannot have is sent as "=" and its bytes in hexadecimal, as a
  click's value is, and the query looks for the field in that form too. It
  cannot end the text it is written in, nor be taken for two picks. The
  page and the report show the value's own text. A list with a value of
  more than 100 characters gets no control: the filter stays at its saved
  picks (TEK-N013).
- The rows with no value are the pick "Null", sent as "~".
- A list read from the data is fixed at migration time. A value that appears
  later is missing until the migration is run again.
- Filtering on the page instead of in the query is not used for charts with
  distinct counts or `FIXED` expressions, since those cannot be recomputed
  from grouped rows.
- A Tableau filter that excludes chosen values keeps the rows where the field
  is NULL. In SQL, `NOT IN` drops them. The generated filter keeps them
  explicitly.
- The allowed values are the ones found in the data plus the ones the
  workbook saved as selected, so an empty table does not leave a filter with
  no values.

### 7.4 Table calculations

A table calculation works on the marks, after every filter, so it is a
window function over the query's grouped rows, in the same `SELECT` as the
`GROUP BY`. BigQuery allows a window over a total there
(`SUM(SUM(x)) OVER (...)`). The catalogue writes the window with two markers
for its partition and its order, because those depend on the view; stage 4
fills them in for each worksheet.

Which dimensions it moves along (Tableau's "Compute using"):

| Setting | Moves along | Restarts at |
|---|---|---|
| Table (down), `ordering-type='Columns'` | the dimensions on Rows | those on Columns and the Marks card |
| Table (across), `ordering-type='Rows'` | the dimensions on Columns | those on Rows and the Marks card |
| Specific dimensions, `ordering-type='Field'` | the fields it names, in order | the other dimensions |
| no setting saved | as Table (across), Tableau's default | |

It moves along them in the order the sheet shows: ascending with NULL first,
or as the field is sorted (`looks.order_of`, the order the page draws in).
The ascending order was checked against Tableau on 15 December 2026 (C1 to C4 of `truth-2.twb`).

A table calculation inside another keeps its own setting: its markers are
signed with its name (`rules.tagged`). SQL has no window over a window, so
`windows.py` makes the inner one a column of a query that the outer one reads.

`TOTAL` of a sum adds up the marks' sums. `TOTAL` of a distinct count or a
median cannot, so it is a step of its own (`__part1`), grouped by the fields
the calculation restarts at, over the same rows.

Built: the quick calculations percent of total, running total, percent of
total of a running total, rank (competition, dense, modified, unique),
difference and percent difference from the previous or a later mark; and
in formulas `RUNNING_SUM`, `_AVG`, `_MIN`, `_MAX`, `_COUNT`, `WINDOW_SUM`,
`_AVG`, `_MIN`, `_MAX`, `_COUNT`, `_STDEV`, `_VAR`, `_CORR`, `_COVAR` (whole
or between fixed offsets), `WINDOW_MEDIAN` and `_PERCENTILE` (whole), `TOTAL`,
`RANK`, `RANK_DENSE`, `RANK_MODIFIED`, `RANK_UNIQUE`, `RANK_PERCENTILE`, `INDEX`, `SIZE`, `FIRST`, `LAST` and
`LOOKUP` with a fixed offset. `TOTAL` of an expression is that expression
with each total over the partition (`TOTAL(AVG(x))` is the partition's sum
over its count, not an average of averages).

Refused with TEK-F020 and the reason: a set or level of detail expression on
a table calculation; one along a field sorted in a way the page cannot follow;
a total over the rows of several marks together with a filter on a total,
which hides marks Tableau leaves out of it; `PREVIOUS_VALUE`.

### 7.5 Relationships

Tableau's relationships (2020.2 and later) are not joins. Each measure is a
total over the rows of its own table, so a table is never repeated by
another. A worksheet on a relationship model becomes:

- For each table that has a measure in the view: that table, with the
  view's dimensions of each related table brought to its rows (a `LEFT
  JOIN` to that table's distinct values), grouped by the dimensions. A row
  with no match keeps its values and gets NULL for the other table's
  dimensions. A measure is repeated for each value of a related dimension.
- The tables' results side by side for each mark (`UNION ALL`, then one row
  per mark). A mark one table has and another does not keeps the first's
  values; a count over no rows is 0.
- With only dimensions, the values that exist together (an inner join).

Checked against Tableau on 15 December 2026 (R1 to R3 of `truth-2.twb`):
orders with no customer kept their sales under Null, and showed 0
customers.

A filter on a related table's field that is not in the view keeps the rows
related to one that passes it. Table calculations are windows over the
result. Refused with TEK-F012 and the reason: a dimension of a table related
to the measure's table only through another; a field mixing columns of
several tables; and, on a relationship model, level of detail expressions
that mix tables, sets by a total and conditions on a total. A logical table that is itself a
join or pivot is refused too.

### 7.6 Blends

A sheet with fields of two or more data sources (not relationships, not
joins) blends them: Tableau's own help, "Blend Your Data", is the source.

- The primary data source is the one the view lists first; the others are
  secondary.
- Linking fields: a field of the primary and one of a secondary with the
  same name (as shown, case ignored), or a pair the author drew in Edit
  Blend Relationships (the workbook's datasource-relationships). A link is
  active when its primary field is a dimension of the view (on Rows,
  Columns or the Marks card), at the same date level. A secondary source
  with no active link fails in Tableau too: refused (TEK-F013).
- The query: the primary source's part of the sheet compiled as a sheet of
  its own (its filters, sets, Top N, table calculations); each secondary
  source's fields totalled at its active links, after its own filters;
  the secondary values joined to the primary marks on the links (LEFT
  JOIN, `=`: a Null link value matches nothing). A mark finer than the
  links shows its link's value. A secondary dimension shows its one value
  for the mark, or none ("*" in Tableau).
- Measure Values lists measures of either source, each from its own.
- Links switched on or off by hand are in the worksheet
  (join-lod-include-overrides, join-lod-exclude-overrides, naming the
  secondary field): off drops the link; on, for a field not on the
  sheet, is refused.
- Not migrated (TEK-F013, TEK-F020, TEK-F024): table calculations on
  secondary fields, filters on a secondary source's totals, Top N or sets
  on secondary fields, pages of a secondary field, maps of blended data,
  percentages, Aggregate Measures off.
- To confirm in Tableau (truth session 3): the primary is the first
  listed; a link on a field only on the Filters shelf is not active; Null
  link values do not match; names link case-insensitively.

## 8. Translation

Translation turns one Tableau formula into one BigQuery expression. It works
from the resolved columns and their types, not from the formula text alone.

**Rules (code).** A translator with a fixed, tested list of Tableau
functions and operators and their BigQuery equivalents. The first list:

- Aggregates: `SUM`, `AVG`, `MIN`, `MAX`, `COUNT`, `COUNTD`
- Logic: `IF / ELSEIF / ELSE`, `CASE`, `IIF`, `IFNULL`, `ZN`, `ISNULL`, `IN`
- Dates: `DATEADD`, `DATEDIFF`, `DATETRUNC`, `DATEPART`, `TODAY`, `NOW`, `YEAR`, `QUARTER`, `MONTH`, `DAY`, `DATE` on a date and time
- Strings: `CONTAINS`, `LEFT`, `RIGHT`, `MID`, `LEN`, `UPPER`, `LOWER`, `TRIM`, `REPLACE`
- Numbers: `ROUND`, `ABS`, `CEILING`, `FLOOR`, `DIV`, `INT`, `FLOAT`
- Operators: `+ - * /`, comparison, `AND / OR / NOT`, string `+`, date plus or minus days
- Level of detail: `FIXED`, `INCLUDE`, `EXCLUDE` (as grouped steps, section 7.1)

This list is built, with many more functions since (section 19;
`rules.SUPPORTED_FUNCTIONS` is the whole list). Some forms are left out on
purpose, because what Tableau does is not confirmed: a backslash in text,
dates written in a locale's own form, and `DATE` of text.
`docs/tableau-to-sql.md` lists them, and lists which rules still
have to be confirmed against Tableau.

`MEDIAN` and `PERCENTILE` are read from the sorted list of a mark's values.

Places where the two languages differ and the rule must handle it. Each one
has golden tests:

| Tableau | BigQuery | Rule |
|---|---|---|
| `a / b` gives NULL when `b` is 0 | `a / b` is an error when `b` is 0 | `SAFE_DIVIDE(a, b)` |
| `+` joins strings | `+` is numeric only | `CONCAT` when the operands are strings |
| Date functions take dates and datetimes alike | Separate functions per type, and `TIMESTAMP_ADD` takes no month or year | Choose the function from the column type |
| A date compared with a datetime | A type error | Cast one side, by column type |
| Week start is a setting of the data source | `WEEK` starts on Sunday | Read the setting, use `WEEK(MONDAY)` and so on |
| Fiscal year start is a setting of the data source | No equivalent | Years count from January. A note says so if the setting is another month (TEK-N017). |
| `MIN(a, b)` and `MAX(a, b)` with two arguments | Aggregates take one | `LEAST` and `GREATEST` |
| `INT("abc")`, `FLOAT("abc")` give NULL | `CAST` is an error | `SAFE_CAST` |
| `INT(2.7)` is 2: the decimals are cut off | `CAST(2.7 AS INT64)` is 3: it rounds | `TRUNC` first |
| `IIF(test, a, b)` gives NULL when the test is NULL | `IF(test, a, b)` gives `b` | `CASE WHEN test THEN a WHEN NOT test THEN b END` |
| `CEILING` and `FLOOR` give a whole number | `CEIL` and `FLOOR` give a decimal one | `SAFE_CAST(... AS INT64)` |
| `DATEDIFF` counts the boundaries crossed, on any date type | `TIMESTAMP_DIFF` counts whole intervals | Go through `DATETIME_DIFF` |
| `DATEPART('week', d)` | Weeks of the year are numbered differently | Counted from the data source's week start, as Tableau does |
| `SQRT`, `LN`, `LOG` of a value outside their range give NULL | An error | The `SAFE.` prefix |

The rows on division, failed conversions and out-of-range maths follow one
rule: where Tableau gives NULL and
BigQuery raises an error, the translation uses BigQuery's safe form. A
BigQuery error fails the whole query, so one bad row would blank a chart that
Tableau drew without complaint.

**No second tier.** An earlier design let Claude translate a formula the
rules do not cover. It was not built: Claude never writes SQL.

A formula the rules cannot handle is not migrated (TEK-T001). Its chart is
replaced by a visible placeholder and listed in the report.

## 9. Determinism

The claim is precise: the same workbook, the same billing projects, the same
tool version and the same `schema.json` give byte-identical generated
files (`inventory.json`, `metrics.json`, `queries/`, the page). `manifest.json`
holds the identifiers of the dashboards that were created, so it differs
between users.

- All lists are sorted by a stable key before writing.
- SQL is printed by one formatter with one configuration.
- Pages are generated from templates plus a chart spec, never designed freehand.
- `manifest.json` makes reruns idempotent: update, never duplicate. A query
  whose hash did not change is not written again, because rewriting a shared
  query stops it for readers (section 3).
- The tool version is written into every output file.

**Stored equals generated.** Claude carries each query and the page into the
dashboard's store through a tool call. After writing, the stored documents
are read back and compared with the generated files by hash. A difference
fails the dashboard. This check is itself carried by Claude, so it lowers the
risk of a changed query and does not remove it. The dashboard's own Sources
panel shows every stored query to any reader.

Test for this: run the pipeline twice on the same workbook and require
byte-identical generated files.

## 10. Verification

Four layers. Each one catches a different class of mistake.

| Layer | What it catches | When it runs |
|---|---|---|
| 1. Translator and compiler tests | Wrong rule for a function, wrong order of filters | On every change to the skill (CI) |
| 2. SQL checks, dry run and trial run | Invalid SQL, missing columns, non-SELECT statements, runaway cost, errors that depend on the data, queries too slow or too large for a page | During every migration |
| 3. Parity check | A translation that is valid SQL but gives a different number | When the user provides a Tableau export |
| 4. Page check | A dashboard that fails to load, or a single displayed number that differs from its query's cell | Only while the user has the new dashboard open |

Limits of the page check. It does not compare charts or tables. It runs only
for the page the person has open in a visible tab. If nobody has the
dashboard open, the skill runs each query once itself to confirm it loads,
and the report says the page check was not done. It never proves a number is
right. Only parity does.

Parity rules:

- Counts and integers must match exactly.
- Decimals match within a small relative tolerance (proposed: 1e-6).
- Row counts must match, and rows are compared by key, not by position.
- The comparison is done by a script, with a pass or fail per number.
- A Tableau export can carry display formatting: rounding, units, percent
  signs. The script parses those. A number that can only be compared at the
  precision the export shows is reported as "matches as displayed", not as
  an exact match.
- Live data moves. The report records when the export was taken and when the
  check ran. The user is told to export just before running, and to prefer a
  period that is closed.
- A pass covers the filter values the export was taken with, and no others.
  The report says which.
- Two empty results are "nothing to compare", not a pass.
- An export that cannot be read is "export not readable", not a failure.

Status of each dashboard in the report:

| Status | Meaning |
|---|---|
| Verified | Parity check passed for every number, at the exported filter values. |
| Unverified | Built and loading, but no Tableau export was provided. |
| Partial | Built, but one or more charts are placeholders. Listed in the report. |
| Failed | A parity or page check failed. Details in the report. |
| Incomplete | A step could not finish for a reason outside the workbook: a connector error, a timeout, the cost budget. Running again picks it up. |

The status is also shown on the dashboard itself, in one line under the
title, for every status except Verified. A viewer who was sent the link never
sees the report, so the report alone would leave an unchecked number
unlabelled.

## 11. Security

| Risk | Control |
|---|---|
| The skill changes or deletes warehouse data | The hard control is the BigQuery role: read access only, on the datasets the dashboards need. This is required setup, and the README says so first. The SQL parser allowlist (one `SELECT`, no DDL or DML) is a second layer. It is not enforcement on its own, because Claude carries the SQL from the checker to the connector. |
| Data is exposed to people who should not see it | Live queries only. No data attached as files. Dashboards stay private. The user shares them. While each viewer uses their own connector, their own BigQuery access applies. |
| The owner later shares their connector | Then every viewer sees what the owner can see, and BigQuery rules about the viewer stop applying. The skill never shares a connector. The report says this in plain words for every dashboard, and names the data each one reads. |
| Tableau row-level rules are lost in migration | User filters and user functions are detected. A sheet that uses them is not migrated (TEK-F026): its card and the report say to set the rule in BigQuery, with row access policies. |
| Access rules that are not in the workbook | Tableau Server permissions, rules inside published data sources, and a service account that Tableau connects with are all outside the workbook. The skill cannot see them. The report says so, and says that viewers need their own BigQuery access to the listed tables, which may be more than Tableau gave them. |
| A viewer sends a filter value the page does not offer | Every blank has a rule that pins its values: a list, a date pattern, a number range, or short text with no quote, backslash or backtick. Filters without a control are constants in the SQL (section 7.3). |
| Custom SQL calls a table function | Allowed only for a function of a dataset the workbook names, like a table. A table function is a saved `SELECT`: it cannot change data. Its arguments are checked like the rest of the query. |
| A malicious workbook attacks the parser | Safe XML parsing (no external entities), zip path and size checks, nothing executed. |
| Text in the workbook instructs Claude (prompt injection) | Workbook text reaches Claude in many places: formulas, field and sheet names, comments, the inventory and the report. Quoting it is not a defence. The controls are limits on what a hijacked step could do: the read-only role, no SQL from the model (section 8), stored-equals-generated (section 9), and no ability to share. |
| Secrets or raw data leak from the workbook | Embedded extracts are never opened. Connection usernames, tokens and server details are stripped from `inventory.json` and the report. |
| Queries are expensive, and every viewer runs them | Two guards. A dry-run bytes estimate with a per-query cap (100 GB): queries over the cap are flagged, not stored. And the report gives the estimated bytes per dashboard load, since the cap bounds one query and not the total. Queries that use `TODAY()` are noted: BigQuery does not serve them from its own cache. |
| The skill itself is tampered with | No dependencies outside Python's standard library. Scripts make no network calls. Open source and reviewable. |

## 12. Scope for v1

**In**

- BigQuery connections, both tables and custom SQL (with its parameters and
  calls to table functions), live or extracted
- Data sources with one table, joins, pivots, relationships (section 7.5)
  and blends (section 7.6)
- Published data sources, when the `.tds` or `.tdsx` file is provided
- Calculated fields covered by section 8, with `FIXED`, `INCLUDE` and
  `EXCLUDE` level of detail expressions
- Filters and parameters of the kinds in section 7.3, Top N and condition
  filters, relative dates
- Sets, groups and bins in the forms Tableau commonly writes
- Table calculations (section 7.4)
- Drawings of every common mark on panes, axes and layers as Tableau builds
  them, crosstabs, tables and KPIs; Measure Names and Measure Values.
  Any other form is drawn as a table of the same numbers
- Maps of countries, US states, counties, ZIP codes and cities, and of
  latitude and longitude; in layers, and repeated for other fields

**Flagged, not migrated**

- Sources that are not BigQuery
- Published data sources whose file was not provided
- Unions of joined tables, and all the files of a folder
- Maps of shapes from a spatial file, and of area codes or NUTS regions
- Forecasts, clusters, wildcard filters
- Dashboard actions other than click to filter and highlighting (left out and reported)
- Row-level rules (user filters and user functions), section 11
- Anything in the workbook the parser has no handler for

`tools/coverage.py` and `tools/coverage_compiled.py` measure what this
covers on public workbooks (`evaluation/README.md`), and
`tools/sample_pages.py` draws their pages with invented rows.

## 13. Stop, ask or continue

The promise is no questions up front. Most surprises are handled by carrying
on and reporting. A few are not safe to decide for the user. This section
fixes which is which, so the behaviour is the same on every run and is not
left to Claude's judgment in the moment.

There are three responses.

- **Continue and report.** The default. The item is left out or labelled,
  and the report says why and what the user can do.
- **Ask.** One question, before stage 5's checks: which project each data
  source's queries bill to. Up to that point nothing has run on BigQuery.
- **Stop.** Nothing is built. The message says what is wrong and the one
  thing to do about it.

### When to stop

| Situation | The message tells the user |
|---|---|
| The file is not a workbook, or is damaged (broken zip, XML that does not parse) | To export it again from Tableau |
| The workbook comes from a Tableau version outside the supported range | Which versions are supported |
| No data source points at BigQuery | Which sources were found |
| BigQuery is not connected in Claude | To connect and run again |
| The user can read none of the tables the workbook uses | Which tables, and that read access is needed |
| `manifest.json` cannot be read, or was written by a newer version of the tool | Not to continue. Guessing here would create duplicate dashboards. |
| A script fails, or its output does not pass validation | That this is a bug in the skill, with the error code to report. Claude does not write the missing output by hand. |

### When to ask

| Trigger | Question | If the user does not answer |
|---|---|---|
| Before stage 5's checks | The billing project of each data source's queries, all in one question: by default the project that holds its data, or the billing project the workbook names. The user confirms or changes any of them. | Stop if a data source has no project to bill (TEK-S011) |

Nothing else is asked. A query that would scan more than 100 GB is not run
and not stored (TEK-T204). Earlier designs also asked about row-level rules,
a dashboard edited since the last run and a shared query: none is built.

### What is never asked

Unsupported features, layout and formatting choices, empty data and missing
Tableau exports. These are reported or
labelled. Asking about them would turn a migration into an interview.

A sheet that cannot migrate is a card that says why, so a dashboard where
no chart can migrate is a page of such cards.

### What is never done without asking

Deleting a dashboard, sharing a dashboard or a connector, replacing a
person's edits, and running anything that is not a `SELECT`. The skill has no
step that does the first two at all.

## 14. Edge cases

### Empty and missing data

| Case | What the skill does |
|---|---|
| A query returns no rows | Not an error. The chart shows "No data for this selection". The template has separate states for loading, error and empty. |
| A total over no rows | `SUM` and `AVG` give NULL, shown as a dash. `COUNT` gives 0. NULL is never turned into 0 unless the Tableau formula did so (`ZN`). |
| A table is empty when the migration runs | The dashboards are built. Nothing can be checked, so they are Unverified, and the report lists the empty tables. |
| A filter's list of values comes back empty | The values the workbook saved as selected are used. If there are none, the control is left out and the filter is reported. |
| The Tableau export and the new result are both empty | Recorded as "nothing to compare". It does not count as a pass. |
| A table or column no longer exists | The charts that use it become placeholders that name what is missing. The rest continue. |
| The user cannot read one table | The same, and the report says "no access" and not "missing" where BigQuery's error allows it. |
| A table requires a partition filter the chart does not have | The dry run fails. The chart is a placeholder and the report carries BigQuery's message. |

### Bad or unusual values

| Case | What the skill does |
|---|---|
| One row would raise an error: a division by zero, text that is not a number, a square root of a negative | Tableau shows Null for that row and carries on. BigQuery fails the whole query. The rules use BigQuery's safe forms so the row is Null, as in Tableau (section 8). |
| NULL in a dimension | Grouped as its own row and labelled "Null", as Tableau does. |
| Whole numbers above 2^53, long decimals | Sent to the page as text, not as JavaScript numbers, which would lose digits. The parity check uses decimal arithmetic. |
| Dates | Queries return dates as dates. The page never converts them to the viewer's local time, which can shift the day. |
| `TODAY()` and `NOW()` | BigQuery uses UTC. The report notes each use (open question 6). |
| Not-a-number and infinity | Shown as such. Never shown as 0 or blank. |
| A result with very many rows | Each query asks for one row more than a cap (proposed: 10,000). If that row comes back, the query fails its trial run (TEK-T205): the chart is a card that says so, and the report lists it. |
| Field names with spaces, quotes, reserved words or non-Latin letters | Every identifier is quoted. Result columns get generated names (`c1`, `c2`), and the page maps them to labels. |
| Two fields, sheets or dashboards with the same name, or names unsafe as file names | File names are a cleaned name plus a short hash of the original. |
| Right-to-left and non-English text | Passed through unchanged. The page takes its language from the workbook's locale and lets each label set its own direction. |

### The workbook itself

| Case | What the skill does |
|---|---|
| Calculated fields that no worksheet uses | Not translated. |
| Fields that refer to other calculated fields | Resolved in dependency order. A field that depends on a flagged field is flagged. |
| Initial SQL, `RAWSQL` functions, legacy SQL connections, custom SQL that is not one `SELECT` | Flagged. |
| Parameters inside custom SQL | Become blanks of the kinds in section 7.3, written where Tableau writes the value: text quoted, a date as `DATE '...'`, a whole number kept whole. A parameter that cannot be a filter is written in at its saved value and reported. One of an unknown type is flagged. |
| Number and date formats, sort orders, renamed values (aliases) | Number formats, sort orders and renamed values are applied by the page, with no change to a query (section 19, v0.37). A sort the page cannot do from its own rows is told on the card. Date formats, and number formats that are not certain, keep the page's own style and are not reported. |
| Totals and subtotals | Worked out from the rows in the same query (section 19, v0.41). Left out and reported where that cannot be exact. |
| Reference lines, trend lines, dual axes, forecasts | Reference lines, bands, box plots, trend lines and dual axes are drawn. A confidence interval is left out (TEK-N004). A forecast stops its sheet (TEK-F032). |
| Text, images and web page objects on a dashboard | Text is kept. Images and web pages are left out and reported. |
| Phone and tablet layouts, floating objects | Phone and tablet layouts are ignored. Each sheet stands where the author put it, in rows and columns (section 19, v0.38). |
| A very large workbook | Each worksheet is processed on its own. One failure does not stop the others. |

### The run itself

| Case | What the skill does |
|---|---|
| The run is interrupted | All state is in files, never in Claude's memory of the conversation. A rerun writes into the dashboard `manifest.json` names, never a second one. |
| A connector call fails or times out | The dashboard is Incomplete, not Failed, and a rerun picks it up. |
| A query takes longer than the page's limit in its trial run | The chart is a placeholder with the reason. |
| A page is too big for one stored document | It is split across several files. |
| A dashboard in the manifest has been deleted | A new one is created and the report says so. |
| A worksheet was removed from the workbook since the last run | The Claude dashboard is left as it is and the report says so. The skill never deletes. |
| The Tableau export cannot be read (unknown encoding or delimiter, wrong sheet) | Recorded as "export not readable". It is not a parity failure. |

## 15. How we avoid bugs

- **Nothing vanishes.** Every worksheet found by the parser ends in exactly
  one outcome: migrated, placeholder or skipped. A script adds the counts and
  fails the run if they do not match.
- **Validation between stages.** Each JSON file has a schema and a version.
  A stage refuses input that does not validate.
- **Scripts decide, Claude relays.** Each script exits with an error code
  from a fixed catalogue. Each code has one sentence for the user and one
  action. Claude passes it on. It does not work around a failed script.
- **BigQuery is the authority on valid SQL.** The skill's own checker does
  not cover all of BigQuery's language. A query is accepted only after the dry run.
- **Trial run.** A dry run cannot see errors that depend on the data. Each
  query is run once before it is stored (section 5, stage 5).
- **Truth from Tableau, not only golden SQL.** A golden pair proves the SQL
  did not change. It does not prove the SQL is right. For the rules that are
  easy to get wrong (filter order, `FIXED`, week starts, NULL in filters),
  the expected numbers are recorded once from Tableau itself on the demo
  data and kept in the tests.
- **Awkward demo data.** The synthetic data includes NULLs, zeros, negative
  numbers, empty strings, text with quotes and commas, non-Latin text, dates
  at year boundaries and one empty table.
- **Parser fuzzing.** Damaged and random XML must produce a stop message.
  It must never crash, hang or produce a partial inventory.
- **Real workbooks before each release.** The census set is run again. No
  crash, and the counts add up.
- **Outputs without data.** The files of a run hold steps, codes, SQL and
  counts. Values from the warehouse are only in the answers Claude relays.

## 16. Repository layout

```
tableau-exit-kit/
  README.md
  DESIGN.md
  LICENSE                      # MIT
  skill/                       # what the zip holds
    SKILL.md                   # the playbook Claude follows
    scripts/
      exitkit/                 # the engine: loader, parser, translator, query builder, checks, page, report
      inventory.py             # stage 2
      translate.py             # stage 3
      compile.py               # stage 4
      check_sql.py             # stage 5
      build_dashboard.py       # stage 6
      verify.py                # stage 7
      report.py                # stage 8
      census.py                # counts what a set of workbooks uses
    references/
      error-codes.md           # every stop and flag: code, message, what to do
    assets/geo/                # map outlines, cities and ZIP code centres
  tests/                       # pytest; workbooks/ holds hand-written demo workbooks
  truth/                       # workbooks checked in Tableau, and Tableau's exports
  evaluation/                  # public workbooks the skill is measured on
  docs/                        # the picture for the README; notes on the translation rules
  tools/                       # packaging, coverage, truth workbooks, map data, sandbox data
  .github/workflows/ci.yml
  .github/workflows/release.yml  # a version tag publishes the zip
```

Stack: Python 3.11+, standard library only at run time. The skill must run
wherever Claude runs Python, for a user who cannot install anything. XML is
parsed with the standard library after two checks that make it safe: the file
must be plain UTF-8, and it must not declare a document type or entities
(Tableau files never do). `sqlglot` (BigQuery dialect) and `pytest` are used
by the tests only, with DuckDB. Stage 5 checks SQL with its own
standard-library checker (`sqlcheck.py`), so the skill ships no dependency.

## 17. Open questions

The numbers stay as first written, since other sections refer to them.
Questions 1 to 5 and 7 are answered.

1. **Answered.** Which features do real workbooks use (the census)? See
   `evaluation/README.md` (86% of the 1,332 sheets kept there build a query) and
   section 19 for how that share grew.
2. **Answered.** How consistent is workbook XML across Tableau versions? Which versions do we support? The parser reads public workbooks from versions 8.2 to 2026.3 (`evaluation/`). Answered for BigQuery since: 71 public workbooks that connect to BigQuery, and Tableau's own save of a truth workbook on BigQuery (`truth/tableau-2026-12-16/`).
3. **Answered.** Can the store be written from a file on every Claude surface? On claude.ai with the Artifact connector, yes (`db_write_files`, checked 14 December 2026). On surfaces without that tool, one write is capped at 64 KB and the text passes through Claude.
4. **Answered.** Does BigQuery have an exact median that works with `GROUP BY`? Not as a function: `PERCENTILE_CONT` is a window. `ARRAY_AGG(x ORDER BY x)` with the middle positions gives it. Still to be run on BigQuery itself.
5. **Answered.** Can the parity check use the SQL that Tableau itself sent to BigQuery, read from BigQuery's job history, instead of a Tableau export? Yes: stage 7 takes either a Tableau download or BigQuery's answer to that SQL.
6. Which clock did Tableau use for `TODAY()` and `NOW()`: BigQuery's (UTC) on a live connection, the server's on an extract? If they differ from `CURRENT_DATE()`, a chart can be a day off near midnight.
7. **Answered.** Which characters does Tableau escape with a backslash inside a filter value? Public workbooks show `\#` for `#`, and the parser drops the backslash before any character. Answered: T9 and T10 of the first Tableau session (a value with `#`, one with a backslash) match.
8. Where do the tests that need BigQuery run in CI? By hand they run in the `tableau-exit-kit` sandbox project (see below). CI would need a service account on it.
9. Are the limits right: 100 GB and a two-minute job limit per query, 10,000 rows per result?

Answered since v0.1:

- **Does the BigQuery connector expose a dry run and a bytes cap?** Checked
  on 14 December 2026 with Claude's Google Cloud BigQuery connector. A dry
  run, yes: `execute_sql_readonly` takes `dryRun`, returns the result's
  column types and the bytes it would scan, and rejects an unknown column.
  A bytes cap, no: there is no maximum-bytes setting. The cost guard is
  therefore the dry run's byte count, checked before the real run, plus
  `jobTimeoutMs`. BigQuery bills at least 10 MB per table a query reads.
- **Do the truth queries give the same numbers on BigQuery?** Yes, on
  14 December 2026: all seven truth cases in `tests/test_query.py` (FIXED
  with a dimension filter, FIXED with a context filter, exclude and include
  with NULL, a measure filter, inner and left joins) return the hand-worked
  numbers in the `tableau-exit-kit` sandbox project. Two findings: a FIXED
  average came back as 7.7499999999999991, not 7.75, so the parity check
  must compare decimals with a tolerance (section 10); and BigQuery sorts
  NULL first, DuckDB last, so tests must not rely on where NULL sorts.
- **Does a real workbook run end to end?** Yes: a public workbook from
  GitHub reading `publicdata.samples.gsod` went through stages 2 to 4, its
  query passed the dry run (1.8 GB) and returned one row per year.

- **Which licence?** MIT.
- **Can the skill's dependencies be installed where it runs?** The question
  is avoided: the skill has none at run time.
- **Final name?** `tableau-exit-kit`.

- **How do certified queries work, and should the catalogue target them?**
  What is certified is one whole call with its filter rules. Changing any
  part loses the mark. A measure is not a whole call, so the catalogue does
  not map to certified queries. Out of scope for v1.
- **Can dashboards be built fully from templates?** The page and queries can
  be generated by code. On the surface checked, Claude still has to carry
  them into the store. Hence the stored-equals-generated check. Question 3
  asks whether that can be avoided.

## 18. Milestones

| # | Milestone | Done when |
|---|---|---|
| M0 | Answer the open questions | Section 17 is closed, including the census. **Done** but for questions 6, 8 and 9. |
| M1 | Parser | A demo workbook produces a stable `inventory.json`, an unknown element flags its worksheet, and damaged files produce a stop message. **Done.** Read on 569 public workbooks, 71 of them on BigQuery. |
| M2 | Translator | Golden tests pass for the section 8 list and its differences table. **Done.** Its SQL runs on BigQuery, and the functions of the truth workbooks match Tableau. |
| M3 | Query compiler | Golden tests and truth fixtures pass for filter order, `FIXED` with filters, NULLs and joins. **Done.** Checked against numbers from Tableau itself (`truth/`). |
| M4 | SQL checks and dashboard builder | A demo workbook becomes a loading Claude dashboard, stored equals generated, and an interrupted run resumes without duplicates. **Done**, but for resuming a run interrupted halfway through the writes. |
| M5 | Parity check and report | The demo migration reports Verified. **Done**: stage 7 reads Tableau's downloads, and 65 truth sheets match. |
| M6 | Publish | Public repository, README, one demo workbook. **Done**: released as a zip (0.6.8). |

## 19. Changes since v0.1

### v0.63 (the number Tableau groups a sheet of one number by)

Found in the live test of the job history. For a sheet with no dimension
Tableau sends `SELECT COUNT(...) AS cnt_species_ok, 1.1000000000000001 AS
X__alias__0 ... GROUP BY 2`: a number it makes up, to group by. The match
took that column for a grouping and refused the job. A column that is one
number or one text is now no grouping. A condition a click adds, and a
real column more in the grouping, are refused as before. Where a Refresh
sends no query, SKILL.md now asks for the sheet opened alone with
`:refresh=yes` in its link.

### v0.62 (sheets empty in Tableau, and Tableau's answers from the job history)

Two changes to stage 7, from the first live test.

**A sheet that Tableau itself shows empty** has no number to compare, and
kept the whole dashboard "unverified". The user can now say so in
`tableau.json` (`{"empty_in_tableau": true, "seen_at", "note"}`). It is its
own outcome, `empty_in_tableau`: not a match and not a difference. Only
the user's word makes it: it is never worked out from a missing query or
an answer of no rows. If every other migrated sheet matches, the status is
`verified_except_empty`, shown as "Verified, except N sheets that are
empty in Tableau: ...", on the page and in the report, and never plain
"verified". A failure still wins, and if all sheets are empty it stays
"unverified".

**BigQuery's job history is the main way to get Tableau's numbers**;
downloads stay as the fallback. `scripts/history.py` has three steps.
`--plan` prints one SELECT on `region-<location>`.INFORMATION_SCHEMA
.JOBS_BY_USER: finished SELECT jobs since the time the user refreshed
Tableau, on the workbook's tables, without the connector's own jobs
(label `goog-mcp-server`). `--match` reads each job's SQL as tokens and
pairs it with a worksheet when it has the sheet's columns (by the names
Tableau gives them: `region`, `sum_sales_ok`), the same grouping, and
conditions on exactly the columns of the workbook's saved filters. One job
may answer several sheets. A job with a condition on another column (a
click adds one), a job that is not one plain SELECT on the workbook's own
tables, and a sheet that two different queries fit are all refused, and
said. `--record` writes `tableau.json` from the answers read with
`get_query_results`, with whether each is the original answer or a rerun,
and when; a rerun is taken only with a dry run within `limits.max_bytes`.
The comparison then goes by the columns matched, never by place.

What is compared of a filter is its column, not its values. A wrong job
can therefore only show as a difference, never as a false match: the
numbers themselves are still compared. The text of a job is data: it is
compared, never followed. New code: TEK-S013.

### v0.61 (an answer of Tableau's that two sheets share)

Found in the first live test. Tableau may answer two sheets with one
query: for a scatter plot and a box plot of the same rows, one answer of
`body_mass_g`, `flipper_length_mm`, `species`. The box plot's query has
two of those, under other names (`weight_g`, "Weight (g)"), so the
comparison could not be read. `parity.line_up` now also finds a column by
its "source", the column of the data it is, and leaves Tableau's other
columns out. Only where that is sound: a field taken as it is (`none:`),
in a query of one row per row of the data (`rows_only`). A query that
groups would count the rows of Tableau's finer answer twice, so it has no
source and is refused as before. With more columns in Tableau's answer,
a column not found by name is never taken by its place. Rows keep their
duplicates: 344 penguins are 344 rows on both sides.

The status no longer says nothing was compared when some of it was:
"3 of 7 sheets match Tableau. The others have not been compared with it.",
on the page (`shown` in verify.json, which stage 6 now writes) and in the
report. verify.json has the counts (`matched`, `migrated`).

### v0.60 (the cost counts BigQuery's minimum)

Found in the first live test: seven queries on a table of 29 KB were told
as "109 KB scanned, under $0.01", but on demand BigQuery bills at least
10 MB for each table a query reads and at least 10 MB for a query.
`checks.billed_bytes` is the scan or that minimum, whichever is more; the
cost per run and `cost_per_open` are worked out from it. The scan is still
told as it is, and what is billed beside it: `billed_bytes` in checks.json
and the build plan, a "Billed per run" column in the report, and on the
page where the minimum is more than the scan. It is the least that is
billed: the dry run gives one count for all a query's tables, so a small
table beside a large one may add a little more.

### v0.59 (a tap highlights, on a phone)

Found in the first live test, on a phone. Highlighting by pointing was let
go on `pointerleave`, which a touch screen sends as soon as the finger
lifts: a tap lit nothing. Now the mouse lights by passing and lets go by
leaving, as before, and a finger lights by a tap (`press` in charts.js),
which stays while the page scrolls, until the same tap again or one on an
empty place of a chart. The tap is read from `click`, not `pointerdown`,
which a scroll sends too. Click to filter is as it was. tests/test_touch.py
runs each kind of chart (bars, table, crosstab, map) with a mouse and with
a finger.

### v0.58 (two faults found by review of the cards)

- A text that itself looks like a pick ("~", or "=" and more, such as
  "=7e") was read both as it is and as its code, so the pick of another
  value could take its rows too. Such a text is now read by its code alone.
- The report decoded the values of every list as picks, a workbook
  parameter's too: a parameter with the value "=" or "==" stopped the
  report. The build plan now gives a list's values the names the page
  shows (`names`), and the report tells those.
- The rows with no value no longer count toward the 200 values a list may
  have.

### v0.57 (a list takes a value with a comma or a quote, and "Null")

A card whose field had one value with a comma, a quote or an unusual sign
("O'Brien", "Smith, John") stayed at its saved picks. Such a value is now a
pick like any other, sent as "=" and its bytes in hexadecimal
(`params.choice`), the form a click's value already has. A text field's
condition looks for it both ways: `x IN UNNEST(SPLIT('{{b}}', ','))` or
`CONCAT('=', TO_HEX(CAST(x AS BYTES)))` in the same list. The rule still
lists every allowed pick, and no pick can hold a quote or a comma, so the
blank stays inside its text. Left at their saved picks: a list of more than
200 values, and one with a value of more than 100 characters.

The rows with no value are a pick too, Tableau's "Null": "~", which no text
is (the text "~" is sent as "=7e"). It is offered where the field has such
rows, first in the list. A card that excludes leaves a row out only where
it is a pick, so rows with no value stay unless "Null" is ticked, as in
Tableau (section 7.3).

### v0.56 (more long functions split; no output changes)

In `query.py`: the tables of a relationship model and the ways between
them are a class (`_Related`), and the query on them reads in two steps;
how a field is resolved hands totals of level of detail values, row counts
and date parts each to a function of its own; a blend names what the sheet
shows, the primary's part and a secondary's links. Every stage's output on
every sample, truth and demo workbook is byte for byte what it was.

### v0.55 (a range card keeps the end the workbook saved)

Tableau saves the end of a range on a real number as its double, with up to
seventeen digits ("5.8149999999999995"), and a time to the fraction of a
second. Such a card stayed at its saved choice. The rule of a number's end
now takes those digits, and a real column is compared as FLOAT64, since
NUMERIC keeps nine decimals and would move the end past the row that stands
on it. A time's end takes up to three digits of a second, and its box steps
by the thousandth where the saved end has them. Every range card of the
sample workbooks is now a control.

A card on a true-or-false field is a list like any other, its two values
by Tableau's words for them: True and False, a set's In and Out, or the
names the author gave.

### v0.54 (every sample page is drawn on each change)

`tools/sample_pages.py` writes the page of each sample workbook with
invented rows, to open with no BigQuery. `tests/test_sample_pages.py` draws
all of them in a browser and fails on a page error, on a chart that draws
nothing, or on fewer charts than before (1,263 on 174 pages). The numbers
mean nothing; that a change breaks no sample's drawing is what is checked.
No change to the skill.

### v0.53 (a filter card that excludes is a control)

A card in Tableau's "Exclude" mode was kept at its saved choice. It is now
the same checklist as any list: the ticked values are the ones left out,
struck through as Tableau shows them, and none ticked is every value. Rows
with no value stay in, as Tableau keeps them (section 7.3); where the
workbook leaves those rows out, they stay out and the card is for the other
values. One value at least is kept. A card of one value (a dropdown, a
slider) that excludes stays as saved. Of the 119 filter cards of the sample
workbooks, 107 are controls: one more, a card sixteen sheets share.

### v0.52 (long functions split; no output changes)

The four longest functions of the scripts are split into named steps:
the inventory's (`parse.build_inventory`, 407 lines to 133), the query
builder's (`Worksheet._build`, 373 to 220), the page builder's (`build.build`,
now a small `_Page` class) and the report's (a function per section). SQL
written in several places has one name (`_group_by`, `_join_step`), and so
have a blank column and Tableau's two own fields. Every stage's output on
every sample, truth and demo workbook is byte for byte what it was. Left
for later: `viz` in `charts.js`, one function of a thousand lines whose
steps share some forty values of the layout.

### v0.51 (each drawn page compared with its workbook's file)

Every sample page was drawn and compared with what the workbook's XML says
Tableau shows, read by a separate reader that shares no code with the skill:
the mark of each sheet (Automatic as Tableau's help resolves it), titles,
headers and axis titles, saved colours, sort orders, the sheets, texts and
arrangement of each dashboard, filter cards, click and highlight actions
(with real clicks in a browser) and tooltips. Of 1,176 charts, eleven are a
table where Tableau draws marks (a density, polygons, squares or bars with
nothing to measure them, a pie of one slice), and six are a coloured block
with no data, left empty. What the comparison changed:

- **A tooltip Tableau writes itself** names each field: "State: Texas", then
  "Orders: 19,620". It was the values in a heading and the numbers below.
- **Sheets side by side on a dashboard stay side by side.** A chart with
  panes across took the page's width, whatever the author had laid out; it
  now scrolls in the place the author gave it. Off a dashboard it still
  takes the width.
- **A title its author emptied** is empty: the sheet's name was written.
- **A field in a title, of several values, is "All"**, as Tableau writes a
  dimension; the field's name was written.
- **A range filter's end saved with every digit of its double**
  ("2.7000000000000002") is the same number at its shortest, so the filter
  keeps its card.
- **A fiscal year that does not start in January** is noted (TEK-N017):
  years and quarters count from January. The setting was read and unused.
- **Sections 1 to 18 were read against the code** and brought up to date:
  the second translation tier, the lockfile, the checkpoint of several
  questions and the freshness setting were planned and never built.

Known and left: about one filter card in five stays at its saved choice
(exclusions, ranges of members, values with a comma, sets), each with
TEK-N013; eleven sorts by a number carry a note on the page.

### v0.50 (unions, FIXED of FIXED, more functions)

- **Unions.** `all="true"` on a union is Tableau's ordinary union of the
  tables listed in it, not "all the files of a folder" as was read before. It
  is `FULL OUTER UNION ALL BY NAME`: columns by name, Null where a table lacks
  one, and `Table Name` for the table of each row. A column's type is the
  widest of its kinds of number; other mixtures are refused (TEK-T007).
- **A FIXED that totals another FIXED** reads that one's step. A total of its
  values alone is one value for each of its groups, not one for each row.
- **A set by a condition on its own field** (the last week, say) needs no
  step: each value answers for itself.
- **Functions:** `REGEXP_MATCH`, `REGEXP_EXTRACT`, `REGEXP_REPLACE`, `CHAR`,
  `ASCII`, `PROPER`, `RANDOM`, `CORR`, `COVAR`, `COVARP`, `MAKETIME`,
  `MAKEDATETIME` and the ISO 8601 parts of a date; and dates cut to the hour,
  minute or second. Regular expressions run as BigQuery reads them, as a live
  Tableau connection's do.
- **Found by review, and mended before release:** `-[x] ^ 2` negates first
  and powers read left to right, as Tableau's help has it; a setting saved
  for a calculation inside another alone is followed; a number a sheet is
  only sorted by is in the catalogue, and is left out of the comparison with
  Tableau; a sorter given up leaves no step behind; a union leaves out a
  column whose types do not go together (`unions` in metrics.json); a map
  with no rows keeps its outlines.
- **To confirm on BigQuery:** the union, and `MAKETIME`'s day (1 January 1899).
- Sample sheets compiling: 1,097 before v0.49, 1,151 now.

### v0.49 (map layers, more places)

- A map is one or more **layers** (Tableau's Marks cards), each with its own
  places, mark, colours and words. `maps.py` reads them from the workbook;
  `mapdraw.py` says what the page draws. A layer with fewer fields than
  another is totalled on the page, as a chart's layers are; where its number
  cannot be (an average), the layer is left out and the map says so.
- **Repeated maps:** other fields on Rows and Columns give a map for each
  value, with one frame and one colour scale.
- **Marks:** density, pies, lines and text, beside filled and points.
- **Regions** made from places (a group of states) are drawn as their
  members' outlines, from a hidden column that lists the members.
- **US counties**, by name and state or by FIPS code (US Census outlines), and
  **ZIP codes**, by number or text, with or without the last four digits.
  ZIP codes are dots at their centres: the areas' outlines are too large for
  a page. A filled ZIP map says so.
- A map file too large for one document (256 KB) is stored in parts. Before,
  a city map of many countries could not be.
- **Fixed:** a place field used only in a filter could stop a map; labels no
  longer cover each other; a mark at the edge is no longer cut off.
- **Not done:** shapes from a spatial file, or kept in BigQuery as GEOGRAPHY.

### v0.48 (small forms, and table calculations inside others)

- **Small forms.** Field names written without brackets, combined fields, sets
  of a range or of all values, ISO calendars, and a date part chosen by a
  parameter (a `CASE` with a branch for each part).
- **Along a sorted field.** A running total, a rank's ties or `INDEX()` follow
  the order the sheet shows: down, by a number, or by hand (section 7.4).
- **Inside others.** Each table calculation used by another keeps the setting
  of its own. `windows.py` splits what SQL cannot nest into a query around a
  query. A Pareto line (a running total, then percent of total) is one.
- **Totals that do not add up.** `TOTAL` and percent of total of a distinct
  count, an average or a median read the rows again, in a step of their own.
- **Sorted by a number the sheet does not show**, or one its marks do not add
  up to: the query has a hidden column for it (`sorters`), which the page
  orders by and never shows. Before, 46 sample sheets kept their own order.
- **Functions:** `MEDIAN`, `PERCENTILE`, `STDEV`, `VAR`, `ATTR`, `^`, the
  trigonometry, and the window forms of the statistics.
- **Fixed:** a coloured table with several measures wrote the colour's number
  in every column.
- **Not done:** `PREVIOUS_VALUE`, a total over several marks together with a
  filter on a total, and a filter on a table calculation over relationships.

### v0.47 (highlighting)

- A dashboard's highlight actions work, by pointing or by a click as the
  author chose. The marks with the same values stay as they are on every chart
  the action names; the others are faint. Nothing is asked of BigQuery.
- `clicks.py` (`lights`) pairs the columns of two charts by the name Tableau
  gives a field in an action: its caption, with the part of a date
  (`MONTH(Order Date)`), and `Measure Names`. "All fields" is every one two
  charts share; "Dates and times" those of them that are dates. A chart
  without the field is left as it is.
- `charts.js` keeps what is lit apart from what is chosen by a filter. What the
  pointer lights comes first, then a legend, then a click. A chart changes its
  own light without being drawn again, so its tooltip stays.
- A legend's names light the other charts too, where the action has the field.
- In the sample workbooks 44 highlight actions were read. 33 light at least one
  chart; the others are on sheets that are not migrated, on an empty dashboard,
  or name a field that no chart there has.
- Found by a rehearsal of the whole run on a public table, and mended: a filter
  its author applied to selected worksheets changed only the sheet its card
  names (the sheets now share one blank, by Tableau's `filter-group`; 27 more
  charts of the sample workbooks follow a card); a sheet left out for a formula
  did not say why on its card; and the billing project proposed for Google's
  public data was Google's own, where nobody can run a query.
- **Not done:** Tableau's highlighter box (a field to type a value in), and
  the marks of several clicks at once.

### v0.46 (click to filter)

- A dashboard's filter actions work: a click on a mark, or on a name beside or
  above the marks, keeps the rows with its values on the sheets the action
  names. `clicks.py` reads what a click does, `query.py` puts it in the
  queries and `charts.js` sends the choice.
- Each clicked field is one blank in the other sheets' queries, empty until
  something is chosen, and placed with the dimension filters: after context
  filters, `FIXED` and Top N. Text is sent as hexadecimal and compared so. Any
  name can be chosen, quotes and all, and the rule lets in only hexadecimal, so
  no list of values has to be read. Numbers, dates and true or false have rules
  of their own, and an empty value is `null`.
- Checked against the filters Tableau itself saved in 76 public workbooks with
  actions: of 224 it recorded, 206 name the same fields. The others are
  clicks on a name, which stands for fewer fields, or records of an earlier
  state of the sheet. No sheet ever filters itself (48 of 48).
- Where the clicked field is not on any sheet of the other data source, it is
  translated all the same; where it cannot be, the chart keeps its query and
  its card says that Tableau filters it.
- Clicking again, or on nothing, lets go, unless the action keeps its filter.
  What is not chosen is faint. Enter chooses for the keyboard. An action to
  another dashboard scrolls to it. One that runs from a tooltip's menu runs on
  the click.
- **Not done:** several marks at once; opening with the choice the workbook
  was saved with (TEK-N010); a chart that is empty until a choice is made
  shows everything, and says so; actions from a data source, and the other
  kinds of action (TEK-N008).

### v0.45 (trend lines)

- Trend lines are fitted on the page, by least squares, to the marks shown:
  linear, logarithmic, exponential, power and polynomial, through zero or not,
  one for each pane and colour but for the factors its author left out, with
  95% confidence bands. The fit, the bands, R-squared and the P-value were
  checked against SciPy and 60-digit arithmetic: 42 fits, all within 1e-6.
- As in Tableau's pictures: a line crosses its whole pane and is cut at the
  edge; it never stretches the axis. Dashed over lines, whole over dots. In
  its marks' colour, which wins over the author's, unless the colour only says
  the row's or column's name again. One for all where every mark has a colour
  of its own. Over names it goes from the first to the last.
- R-squared and the P-value are told only where there is one line, as
  Tableau's are of the whole model. The bands are of each line on its own;
  no picture could tell whether Tableau pools them.
- A logarithmic, power or through-zero fit over names is left out and said.

### v0.44 (box plots)

- A box plot is a reference line of its own kind, worked out from the marks
  as the others are. Its box ends at Tukey's hinges (the medians of each half,
  the middle value in both), not at quartiles: measured in Tableau's pictures,
  and what Tableau's users report. Its whiskers go to the last mark within 1.5
  times the box, or to the last mark. Marks under it can be hidden.
- Drawn as in the pictures: half as wide as its column, over the marks, darker
  below the median. The stem of a whisker is drawn only where the other shelf
  has a field; Tableau's pictures of a single box have none.
- A whisker type other than "standard" is read as the one other choice Tableau
  offers, the full extent. No sample workbook has it.
- Small dots along one line grow with their column, as measured.
- **Not drawn:** a box plot's named palettes (`bp_...`) and border styles.

### v0.43 (reference lines)

- Reference lines, bands and distributions, as the workbook has them:
  average, median, least, most, sum, a constant or a parameter; per cell, pane
  or table; percentages of a value, quantiles and standard deviations.
  `parse.py` reads them, `reflines.py` tells the page, and `charts.js` works
  them out from the marks it draws, so they follow the filters. Total rows
  are not counted.
- The value may be another number of the sheet, as a target in a bullet chart.
  The total of a value that cannot be added up is left out and said.
- Copied: the label's words, its place and number format, the line's colour,
  thickness and dashes, and the fills. Tableau keeps a line's look under
  `refline` and a band's under `refband`, where both sides share one.
  The default greys were measured in Tableau's own pictures.
- An axis reaches as far as its lines, unless its ends are fixed.
- **Not drawn:** confidence intervals, Tableau's named palettes
  (`rf_...`) for a distribution, and a line's own tooltip text.

### v0.42 (compared with Tableau's own pictures)

- Every sheet of the sample workbooks that Tableau saved a preview of was put
  beside its chart here, 662 in all, and looked at. The causes of what was
  wrong, each fixed for every workbook:
  - A number on Rows or Columns has an axis, so it is a bar, with nothing
    beside it too. Only one on Text is a plain number.
  - A pie with no angle has slices of one size. Pies alone on a sheet are in
    its middle, whatever axis their author placed them on.
  - With Aggregate Measures off, only bars become dots. Lines stay lines, and
    a number against a number is open circles.
  - A field that names a line labels it once, at its end. A label of several
    lines keeps them. Names under bars go on a few lines where they fit.
  - A square with a size is a tree map only where Tableau chose the mark or
    there is no grid; else it stays in its cell.
  - Crosstabs hide the names their author hid. Words with nothing on Rows and
    Columns are written as words, and names alone as Tableau's "Abc".
  - A card has its sheet's own background, with words that read on it.
- `constant_fields`: the sum of a 1 for each row is no longer taken for one
  number, so a layer that adds up rows adds it too.
- A code review of the engine, with each case it found fixed. Among them:
  - Axes: logarithmic for bars too, never over zero or less (the card says
    so); a date's fixed range; dates never from 1970; two synchronized axes
    are one scale in each pane.
  - A mark is cut to its own pane. A bar that goes past a fixed axis still
    tells its value.
  - A histogram's bars are as wide as the workbook's bin, or its parameter.
  - A blend's totals, and totals over Measure Names, are left out and said.
- `tests/test_drawing.py` draws known rows in a real browser and checks the
  bars, words and notes that come out. It is skipped without Node, d3 and
  Playwright; continuous integration has them.
- What still differs: reference lines, bands and box plots, trend lines, an
  author's own pictures, and what a card's note says.

### v0.41 (totals and subtotals)

- A sheet's own query also returns its totals, with `GROUP BY GROUPING SETS`:
  the same rows and filters, grouped without the names a total is over. So
  an average or a distinct count is worked out again, not added up. The last
  column (`total_level`) says which names a row is a total over, a bit for
  each dimension, so a real empty name is never taken for a total.
- A total is a mark like any other, with "Grand Total" or "Total" (or the
  author's words) for its name, last on its shelf. In a chart, a name on the
  Marks card still splits it. A colour from a number leaves totals out,
  unless the author included them.
- "Total using" (sum, average, minimum, maximum) is of the marks shown, so
  the page works it out.
- Left out, with the reason on the card and in the report (TEK-N011): totals
  of table calculations, percentages and level of detail totals, with a
  filter on a total, with Aggregate Measures off, on blended or related
  tables, and of a field that is also on Color.
- Parity compares marks only, so totals are not compared with Tableau's.
- Not yet run on BigQuery itself: tested in DuckDB, and written to
  BigQuery's documentation.

### v0.40 (one engine)

- `viz.py` and `viz()` draw every chart. The separate code for bars, lines,
  pies and scatter plots is gone, with its kinds (`bar`, `hbar`, `line`,
  `pie`, `scatter`, `panels`). `build.py` only tells a map, a crosstab, a
  headline number and a list from a drawing.
- So what a chart shows is read once: field names over headers, axes with no
  ticks (`quiet`), the sheet's own colour (`ground`, in which a donut's hole
  is painted), labels, tooltips.
- A stack's tooltip tells the piece pointed at, as Tableau's does, not the
  whole stack. Names run A to Z where the sheet has no sort.

### v0.39 (the same shapes)

Every sheet with marks on it is drawn, not listed. The guide is Tableau
itself: public workbooks carry small pictures of their sheets, and each
rule here was read from them.

- **A grid of panes** (`viz.py`, kind `viz`): names on Rows and Columns make
  panes, measures make axes in them, two measures share one when the workbook
  folds them (a dual axis). Each pane of the Marks card is a layer with its
  own mark, colour, size, shape and order. Ranges, log and reversed axes are
  the workbook's. Measure Values is one value column the page makes.
- **Marks:** bar, line, area, Gantt bar, polygon, text, pie, circle, square,
  shape. Automatic is what Tableau picks. Marks with a size and no axis are a
  tree map or bubbles.
- **As in the pictures:** the first name of the legend is furthest from the
  axis; bars fill three quarters of their place unless sized; lines have dots
  only when switched on; bins touch; a pie's slices follow the legend and its
  labels stand outside; Stack Marks off puts bars over each other. A field's
  name stands over its values unless the workbook hides it.
- **Never a wrong number:** a layer with fewer fields than the query is added
  up only where sums, counts, least and most allow it. Any other value must
  be the same on each of its rows, or the layer is left out and the card
  says so.
- A measure on an axis beside Measure Values was missing from the query. It
  is there now.
- **Not drawn:** reference and trend lines, boxes of a box plot, pictures as
  shapes, density.

### v0.38 (copied, not redrawn)

The aim: a reader who knows the Tableau dashboard finds the same one. What
the workbook says is copied; a rule fills in only what Tableau itself does
not write in the file.

- **Copied** (`parse.py`, `looks.py`, `inks.py`): each value's colour, the
  one colour of a sheet's marks, gradients (stops, centre, ends, steps); axis
  titles and hidden axes; sheet, dashboard and text words with their bold and
  italic, and the values in them, which follow the filters; hidden titles;
  filter titles; the order of tabs and of filters; where each sheet and text
  stands, as rows and columns of the same shares (`build.arrange`).
- **Filled in, as Tableau does:** titles it makes up ("Avg. Sales"), and its
  own palette where nobody chose: ten colours in the order of the values,
  nothing first, twenty past ten; blues for a number, orange to blue across
  zero. The public workbooks' saved colours agree.
- **Kept safe:** only `#rrggbb` reaches the page. A colour that would vanish
  on the card gets an outline, and such a number the text's colour.
- **Out of the way:** what a run scans and bills is under "About this page"
  at the foot. The line that says the numbers are not checked stays on top.
- A parameter on Detail is no longer named on the card: Tableau shows
  nothing for it either. The report still lists it.
- **Not copied:** fonts, text colours, backgrounds, borders, a sheet inside
  a tooltip, a plain table's tooltip.
- **Tooltips and labels** (`looks.told_of`, `told` and `label` in
  `charts.js`): the author's words with the mark's values and parameters in
  them; tooltips switched off or emptied stay so. Marks are labelled where
  Tableau labels them: all, the ends of a line, or the least and most. So a
  stack no longer has its total on top, nor a pie its shares, unless the
  sheet does. Labels that would touch are left out. A field taken off the
  sheet leaves its place empty; a value that is on the sheet and not in its
  query, or named in a form not read here, brings back the page's own
  tooltip, which names every number.
- **Crosstabs** (`_cross_spec`, `cross` in `charts.js`): fields across the
  top, measures as rows or columns, highlight tables and plain heat maps.
  Each name is written once over what it heads. A cell shows what is on
  Label; a square with nothing on Label shows its colour, and its number when
  pointed at. A cell that would hold numbers its names do not tell apart
  (a field on Detail or Color only) keeps the sheet a list, and past 300
  columns the page says how many there are.

### v0.37 (sort orders, number formats, renamed values)

- **Why.** A chart sorted largest first in Tableau came out in name order,
  and 25% showed as 0.25. Of the public sheets that build a query, 171 have
  an order of their own, 260 a number format and 66 renamed values.
- **On the page only** (`looks.py`, and `written` and `arrange` in
  `charts.js`). The rows and queries stay as they were.
- **Formats.** The sheet's own (its marks, and its axis), else the field's
  default. Percent of total and percent difference are percentages, as
  Tableau writes them. A count never takes its field's currency. An axis
  shows the decimals its ticks need, so no tick is rounded to a number it
  does not stand at. Read: `c`, `n`, `p`, `*` and US standard currency.
  Not read: dates, other countries' standard currency, and forms such as
  fractions or conditions. An empty section, which would hide a number, is
  ignored.
- **Order.** By hand, downwards, or by a measure of the sheet: its total for
  each value, or within each outer value for a sort made on an axis. A
  field's default order holds where the sheet has none. Legends, stacks and
  pies follow it; a pie without one is drawn largest first.
- **Not done, and told on the card:** a sort by a field the query does not
  return, by one column of a crosstab, or by an average over several marks.
- **Renamed values** show in charts, legends, tables and filter lists; the
  filter still sends the value itself. The parity check (section 10) reads
  Tableau's downloads under the new names too.
- **Wrong numbers fixed.** A running total, index or other calculation along
  a field was refused only when the sheet sorted it with a computed or
  manual sort. A sort made on an axis, a descending one, and a field's
  default order were missed, and the calculation ran in name order: in one
  public sheet a "Top 5" marked the first five years, not the five highest.
  These are now refused. Three of the 1,010 public sheets change: 1,007
  build a query.
- **Numbers on no axis are a table.** A sheet of Measure Values, or of one
  total per name, with the Automatic mark was drawn as bars, one chart per
  measure: a real sheet of 67 measures became 67 charts. 68 public
  sheets change. A table of more than six columns takes the page's width,
  and the headers and the first column stay in sight.
- **Tableau's words.** Tableau is the reference for what a page says, not
  only for its numbers. A sum is headed by its field's name ("Sales", not
  "Sum of Sales"), an average "Avg. Sales"; a set's members are In and Out;
  a month is "March 2025", a quarter "2025 Q1"; a number is written out, not
  shortened to 1.2M; a chart names its measure. Every title is tested
  against Tableau's own exports (`test_titles_are_tableau_s`). The words for
  Min., Max., standard deviation, variance, True and False follow Tableau's
  usual ones: no export has them yet.
- **Long text parameters** are filters too: a saved list of names over 100
  characters gets a box of several lines, and may be emptied.
- **Also:** a scatter plot's legend shows its colours, and its axis title no
  longer lies over the points.

### v0.36 (stacked bars, lines per series, pies)

- **Why.** Of the 1,010 public sheets in `evaluation/` that build a query,
  490 were drawn as tables. Now 377 are. No query changed.
- **Two dimensions, one measure on an axis.** The second on Color: stacked
  bars, or a line per value for a Line mark or a date. Both on one shelf:
  bars side by side, or a line that starts again in each outer value. A
  second dimension on Detail, a measure on Size or Color, or one dimension
  on each shelf stays a table: the drawing would drop something.
- **Automatic on a date part is a line** (`YEAR`, `MONTH` as discrete
  fields), as Tableau's help says; it was drawn as bars.
- **Pies.** One dimension on Color, one measure on Angle. A donut is
  Tableau's pies on an axis of a constant (`MIN(0)`), found from the
  formula. Without an Angle, or on an axis of data, it stays a table.
  Negative values or a zero total show as a table on the page.
- **Totals and shares only where they add up**: sums and counts. A stack of
  averages or distinct counts shows no total, a pie of them no percent.
- **Colour.** At most eight, in the dashboard's own order, never repeated.
  Past that the seven largest series keep a colour and the rest are grey,
  still drawn one by one. A series keeps its colour when a filter takes
  others away.
- **Reading it.** Hover, tap or arrow keys give every value at a place; the
  legend's names fade the other series. Numbers are printed where the
  Tableau sheet has the measure on Label and they fit. A month's number is
  its name, and its first day is "Mar 2025".
- **Checked** in Chromium, light, dark and at phone width: 22 sheets made to
  be awkward, and the 622 bar, line and pie drawings of the public
  workbooks on random data, for text cut off or overlapping. In the former,
  lengths and angles were compared with the numbers.
- Sort orders, number formats and renamed values came in v0.37.

### v0.35 (per-query billing)

- **Each query bills to its own project.** Stage 5 asked for one billing
  project and every query ran in it. Now `check_sql.py --billing` proposes
  a project per data source: the one project that holds its tables, else
  the billing project the workbook's connection names. Claude asks once;
  `--bill "DATA SOURCE=PROJECT"` changes one, `--project` sets one for all
  the others. A data source with neither stops with TEK-S011.
- **Every query carries it.** A sheet's query, its filter cards' values and
  its map places bill to its data source's project (a blend's primary). The
  plan, `checks.json`, each dashboard query's `projectId` and stage 7's run
  list name it, so the dry run, the trial run and every viewer's run bill
  to the same project. The 100 GB cap and dry-run-first rule hold per query.
- **Cost in plain sight.** `checks.json` gives each query's bytes and an
  estimate at the on-demand list price (`limits.price_per_tib_usd`), and
  `cost_per_open`, what one opening of the dashboard scans, per project.
  The report has a Billing section; each chart's card says where it bills
  and what a run scans, and the page's header gives the total per project.

### v0.34 (parameters on the Marks card)

- **A parameter on the Marks card no longer blocks a sheet.** It is one
  value for every mark, on Detail, Tooltip, Label, Color, Size, Shape, Path
  or Angle alike, so it neither splits the marks nor changes a number. It
  was read as a field of another data source (TEK-T102) and the sheet was
  not migrated. Stage 1 now leaves it out of the sheet's fields and flags
  TEK-N016, naming the parameter and the shelf. The chart is migrated
  without it; its card on the dashboard says what is not drawn, and so does
  the sheet's row in the report. A parameter the query uses elsewhere (in
  custom SQL or a formula) is still a filter of the sheet.

### v0.33 (cost guard before any real run)

- **Nothing over the byte cap is run for real.** Stage 5 had Claude run a
  query for real whenever its dry run gave no error, and the 100 GB cap was
  applied afterwards, by the judge. Now SKILL.md has Claude compare the dry
  run's bytes with `limits.max_bytes` first, and skip the real run when it
  is over. The judge fails such a query from the dry run alone.
- **Filter values and map places are dry-run too.** Their queries were run
  with no dry run. They now follow the same rule.
- **A job time limit.** Every real run in stages 5 and 7 sets
  `jobTimeoutMs` to `limits.job_timeout_ms` (two minutes), so BigQuery stops
  a runaway query.

### v0.32 (custom SQL with parameters; table functions)

Sheets that call a BigQuery table function from custom SQL with
parameters. The 214
public workbooks of the evaluation set have one with parameters in custom
SQL, and none on BigQuery, so the census never ranked it.

- **Parameters in custom SQL** become dashboard filters, like parameters in
  formulas: one function (`rules.parameter_sql`) writes a parameter as SQL
  in both. A sheet uses the parameters of its data source's custom SQL.
- **Column types of custom SQL** come from a dry run of the query in
  stage 3 (`dry_run_sql` in `schema-needs.json`). Until now SKILL.md had
  Claude leave custom SQL out of `schema.json`, so its fields had no type
  and every custom SQL sheet stopped at TEK-T004; the query tests hid this
  by giving the source the `orders` table's types.
- **Table functions** of the workbook's own datasets pass stage 5's check.
- **Free text**: a saved value the page's rule would refuse (longer than
  100 characters, or with other signs) keeps the parameter at that value.
  The page could never have sent it.
- **Building a dashboard** with a filter and a parameter kept at its saved
  value in one query no longer fails: only the kept blanks are filled.

### v0.31 (level of detail on one table of a relationship model)

On relationships, a sheet whose every field (in its level of detail
expressions too) is of one table reads that table alone, as Tableau
queries it, and compiles like a sheet on any one table. Coverage of all
public sheets 79.0% -> 79.5% (2,808 of 3,533). A level of detail
expression mixing tables of the model (10 sheets) is still refused: how
Tableau brings its value to the other tables' rows is for a Tableau
session.

### v0.30 (relationship variants)

Coverage of all public sheets 77.9% -> 79.0% (2,792 of 3,533); Superstore
workbooks on BigQuery 77.9% -> 78.2% (574 of 734, 45 whole workbooks),
every query running, the 34 sheets checked against Tableau still matching.

- Tables related through others (orders -> customers -> regions): joined
  along the path, each table's distinct keys and fields once, nearest
  first; a filter on a far table's field is an EXISTS over the path; only
  dimensions, the inner join along it (7.5).
- A filter on a total, on relationships: over the finished marks, each
  total by its column; a total not on the sheet is refused.
- A condition of no table's columns (a parameter's test) goes on every
  table's rows.
- The join-lod-include/exclude-overrides elements are a blend's links
  switched on or off by hand (by the secondary source's field), not
  relationships, as this file used to say. Off: the link is dropped. On,
  for a field not on the sheet: refused (Tableau then blends at that
  finer level and totals back up; how it totals non-additive measures is
  not confirmed).
- Still refused here: a logical table made of a join (10 sheets), level
  of detail expressions on relationships (19), Tableau's "Table"
  direction.

### v0.29 (table calculation variants)

Coverage of all public sheets 77.0% -> 77.9% (2,752 of 3,533). Each new
form checked on hand-worked numbers in DuckDB and its SQL run on BigQuery.

- Percent of total of an aggregate calculation: divided by TOTAL of the
  calculation (the catalogue keeps TOTAL of each aggregate calculation),
  as Tableau's quick calculation does; not the sum of the marks.
- RANK_UNIQUE (ties numbered in the order the calculation walks its
  partition) and RANK_PERCENTILE (ascending: the modified rank less one
  over the marks less one; Tableau's help: 6, 9, 9, 14 -> 0, 0.67, 0.67,
  1). The quick Percentile is the same.
- Quick calculations: Percent of (the previous mark, or another), a moving
  calculation (from and to, the mark included), a difference, percent
  difference or percent of a mark chosen by its value ("Fixed").
- Compute using Cell, Pane (down) and Pane (across): along nothing, or the
  innermost field of Rows or Columns. "Table" (11 sheets) is still refused.
- A filter on a table calculation: last, over the finished marks (an outer
  query); the others' numbers are unchanged. A context filter on one is
  refused.
- BigQuery refuses NULLS LAST in an ascending RANGE window: left out
  there (COUNT skips Null marks, so no number changes).
- To confirm in Tableau (session 3): Pane = the innermost field; the order
  RANK_UNIQUE numbers ties in; RANK_PERCENTILE of a single mark (here
  Null); a moving calculation's options.

### v0.28 (blends)

Blending two or more data sources on a sheet migrates (DESIGN.md 7.6):
the primary's marks, each secondary totalled at its active links and
joined on them. Tested on small tables worked out by hand
(tests/test_blend.py) and its SQL form run on BigQuery. In the public
workbooks blends are rarer than the earlier count said (62 sheets, many
blocked by something else as well): coverage 76.9% -> 77.0%. Four of
its rules are guesses until a Tableau session confirms them (7.6).

### v0.27 (small gaps)

Coverage of all public sheets 75.0% -> 76.6% (2,707 of 3,533); of the
Superstore ones on BigQuery 75.3% -> 77.5%.

- Weeks with no week start in the data source: Tableau takes the
  workbook's locale, else the computer's (help: Date Properties). The
  locale's country decides (Unicode CLDR: Sunday in the US, Canada,
  Japan...; Monday in most of Europe); with no locale, Sunday, Tableau's
  English (US) default, and TEK-N015 says so when the workbook uses weeks.
- The hidden groups "Exclude" and "Keep Only" on marks make
  (user:auto-column) are no blocker: their combinations are in the
  sheet's filter.
- The datagraph element (Tableau 2023.2 on) is read: an axis title from a
  parameter is look only; a dashboard zone shown or hidden by a value is
  shown (TEK-N014); another kind of node is still TEK-F001.
- A discrete Month / Year filter saves July 2021 as 202107 (and an exact
  date as 20210715): read as dates.
- A data source filter scoped to a logical table is read when the source
  has one table; with several, TEK-F012.

### v0.26 (other people's Superstore workbooks on BigQuery)

Pathway step 2. Tableau's Superstore sample data (10,194 orders) loaded into
the sandbox (`superstore` dataset), and the 98
public workbooks built on it repointed there as a company would. (The two
scripts that did this were one-off and are no longer in the repository: the
data and the workbooks they need are not either.) 553 of their 734 sheets (75%) compile; 37
workbooks whole. All 553 queries run on the data, and BigQuery accepts all
89 kinds of query among them. Of the rest, 78 need columns this Superstore
has not (Global Superstore's Market, Shipping Cost), the others the known
gaps (TEK-F020, F024, T102...).

The numbers, against Tableau: four of these workbooks (LOD calculations,
Top N, parameters, quarters, joins of Orders, People and Returns, maps,
bins, ranks) opened in Tableau Desktop 2026.3 on the same Superstore file,
and every migrated sheet's View Data compared:
34 of 34 match. The exports are not stored: the data is Tableau's and the
workbooks carry no licence. What the comparing changed: parity tells apart
two columns of one name by their aggregation, allows float's error at the
rounding edge (149.68499999999997 shown as 149.69), and reads "2023 Q1";
a table's row count is headed "Count of Orders", as Tableau heads it.

BigQuery refused two forms DuckDB had let through; both fixed:

- A table calculation along a computed field (a running total along
  YEAR(Order Date)): BigQuery refuses an expression of a column in a
  window's ORDER BY or PARTITION BY, even one the query groups by. It is
  now written ANY_VALUE(expression), the group's own value. 27 of the 553
  queries had it.
- A filter on a true or false formula (YEAR([Order Date]) = 2014): `a = b
  IN (TRUE)` is a syntax error in BigQuery. A compound expression before
  IN, >= or IS NULL is now in parentheses.

### v0.25 (the second Tableau session)

Tableau Desktop 2026.3 on BigQuery, 16 December 2026 (truth/README.md).
Every sheet of truth-5.twb matches, or was checked by hand where Tableau
could not run the formula on BigQuery. What it changed:

- Cities on a map, as Tableau places them: the map's country comes from a
  country field or the data source's Edit Locations setting; with a state,
  the city of that name in that state; without one, a name that places in
  two regions share is placed nowhere, small towns counted. Tableau does
  not pick the largest (Atlanta, Boston, Denver: not drawn, as small towns
  share their names). Replaces the ten-times rule. The city list keeps
  places of 15,000 people, plus the names smaller places (500 people or
  more) share. Puerto Rico and the other territories count as US states.
- STR of a decimal or a true or false, and DATENAME of a quarter, migrate:
  "1.5", "2" for 2.0, "true", "2" for April; BigQuery's CAST writes them so.
- Percentage of, as Tableau saves it (the setting, and the measure turned
  into a percent of total): worked out once.
- Measure Values of All: Tableau's save lists every measure of the data
  source the sheet shows, so the rule (the measures the view depends on)
  holds; the generated test file had listed only two.
- A group made by hand (categorical-bin) and one mark per row matched.
- Parity reads View Data of a Measure Values sheet (one row per measure).
- Seen, not changed: on BigQuery, Tableau cannot run SPLIT with a negative
  part, FINDNTH, MAKEDATE or DATEPARSE, and LEFT of a negative length
  fails in BigQuery; such workbooks do not exist on BigQuery.

### v0.24 (Percentage of, Measure Names "All", Top N on relationships)

- Analysis > Percentage of (column, row, table): each sum or count as a
  share of the total of the marks with the same fields on Columns, on Rows,
  or of all. An average, a distinct count, a measure with a table
  calculation and the pane modes are refused with TEK-F020.
- A Measure Names filter of "All" hides nothing. With Measure Values, the
  measures it shows are those the view depends on (not counting the ones
  only filtered on).
- A Top N filter on a relationship model: the N values with the highest
  total, worked out on the relationships after the context filters, kept
  as a condition on the field. Not a correlated subquery, as BigQuery
  joins those on equality only; NULL can be one of the N. Run on BigQuery.
- Sheets compiling through stage 4: GitHub 75.9% to 77.1%, expert 60.8% to 61.0%.

### v0.23 (one mark per row; scatter plots)

- A sheet with Aggregate Measures off migrates: no grouping, each measure
  its row's value (a sum, average, minimum, maximum or ATTR of one row is
  that row's value), a filter on a measure kept on its row. Counts, total
  calculations, level of detail values, Top N, sets and table calculations
  on such a sheet are refused with TEK-T101 and the reason.
- A measure on Columns against one on Rows is drawn as Tableau does, a
  scatter plot (coloured by the colour field), aggregated or not. A sheet
  of one mark per row that is not a scatter plot is drawn as a table of its
  rows. Checked by drawing one in a simulated page.
- Sheets compiling through stage 4: GitHub 75.1% to 75.9%, expert 59.9% to 60.8%.

### v0.22 (more functions)

- Translated now: STR (of whole numbers, text, dates and date-times),
  FIND with a start, FINDNTH, STARTSWITH, ENDSWITH, LTRIM, RTRIM, SPACE,
  SPLIT (a fixed token, from the left or the right; an empty string past
  the last), DATEPARSE (a fixed pattern whose letters mean the same in ICU
  and BigQuery; NULL when the text does not fit), DATENAME (year, month,
  weekday), MAKEDATE, WEEK, POWER, SQRT, SQUARE, LN, LOG, EXP, SIGN, PI and
  the `%` of whole numbers. LEFT, RIGHT and MID take computed lengths and
  positions, kept at 0 or more (a position at 1 or more), so BigQuery never
  sees a negative one.
- Where Tableau gives NULL and BigQuery an error (a square root of a
  negative, a modulo by zero, 30 February), the SQL gives NULL (SAFE.).
  Every new form was run on BigQuery on 16 December 2026.
- Still refused, as Tableau's answer is not confirmed: STR of a number with
  decimals or of a true/false, DATENAME of other parts, DATEPARSE of
  quarters. To check in the next Tableau session, with these: MID from
  position 0, SPLIT past the last token, and a city name several cities
  share with no country (see v0.21).
- Joins whose condition holds a constant: Tableau's join calculation
  `1 = 1` (every row with every row) and a column against a fixed value.
- Relationships, more of them: a constant field (a label, a parameter,
  SUM(0)) sits on the measure's table; a filter on a related table's field
  that is not in the view keeps the rows related to one that passes it
  (`EXISTS`); table calculations are windows over the relationship query,
  each total inside them a hidden column of it. Columns now come out in the
  view's order. To check in the next Tableau session: the filter through
  the relationship, and percent of total on a relationship model.
- Sheets compiling through stage 4 (`tools/coverage_compiled.py`): GitHub
  69.9% to 75.1% (2,089 to 2,246), expert 57.3% to 59.9%. The tool now
  leaves out sheets with nothing on them; before, they counted as not
  migrated.

### v0.21 (maps of cities)

- Maps of cities migrate, as points on the world's outlines. The cities:
  GeoNames' 33,912 cities of 15,000 people or more (CC BY 4.0, from the
  geonamescache package, MIT), the same kind of list Tableau holds;
  tools/make_cities.py rebuilds skill/assets/geo/cities.json. A name is
  matched as a country's is, and "St"/"Saint" and "New York"/"New York City"
  are the same city.
- Which city: the row's country and US state when the view has them, else
  Edit Locations' fixed country and state (the data source's
  semantic-values, now read). A name several cities share goes to the
  largest only when it has ten times the people of the next (London,
  England, not London, Ontario); otherwise it is ambiguous and not drawn,
  and the map says so. This rule is ours: Tableau's own for an ambiguous
  name without a country is to be checked in the next session.
- The page holds only the cities of the countries the sheet's names were
  found in at stage 5, so a US map carries about 200 KB of cities, not 3.7 MB.
- tests/test_geo_js.py runs the page's own lookup in Node next to geo.py's,
  for names and for cities with and without a country and state.

### v0.20 (the Tableau session; table calculations and relationships)

- The Tableau session of 15 December 2026: 36 of 36 migrated sheets
  showed Tableau's numbers. Tableau's exports are kept in
  `truth/tableau-2026-12-15/`; `tests/test_truth.py` compares every
  migrated sheet with them.
- Table calculations (section 7.4) and relationships (section 7.5) are
  built, and checked against the session (C1 to C4, R1 to R3).
- Stage 7 reads Tableau's View Data downloads: one-column files, English
  month names, a set's In and Out, `*` for ATTR, and columns the view hides.
- The truth workbooks are written the way Tableau writes them (window
  cards, the exclusions field, `period-type`, directions of table
  calculations); four mistakes found in the session.
- `tools/coverage_compiled.py` counts the sheets that compile through stage
  4, with the column types each workbook records.

### v0.19 (ready for the Tableau session)

- truth/ holds the four truth workbooks, our answers for each sheet
  (ANSWERS.md, answers.json, made by tools/truth.py from the sandbox data,
  and the same numbers BigQuery gave), and the steps of the session
  (truth/README.md). tools/truth.py compare reads Tableau's exports and
  writes the comparison. Workbook 4 is new: totals of FIXED, INCLUDE and
  EXCLUDE values, a pivot, and a quote written twice.
- Fixed: stage 7 read a plain number in a Tableau export ("46.33") as exact,
  so a value Tableau rounds for display failed. A crosstab's numbers are now
  compared at the places they show ("matches as displayed").
- tests/test_truth.py fails if a code change changes one of our answers.

### v0.18 (second review pass)

- The report wrote out every named step as FIXED, so a field with INCLUDE,
  EXCLUDE or a total of level of detail values stopped stage 8. Each kind is
  now written out in words.
- A quote written twice in a formula's text value is one quote, as Tableau's
  help says ('O''Hanrahan').
- A range parameter's bound saved as "1." is read. Only a day's name is kept
  as a data source's week start, since it goes into SQL as WEEK(...).
- Stage 7 stops with TEK-S010 on a stored-document or Tableau file of the
  wrong shape. Section ids on the page are unique.
- tests/test_fuzz.py runs 120 damaged workbooks through stages 2 to 6 on
  every CI push; 12,000 such runs found no crash. Coverage 92%.

### v0.17 (full code review)

- Fixed: stage 5's checker read the FROM in EXTRACT(WEEK(SUNDAY) FROM x)
  as a table, so every sheet with a week number or a relative week was
  refused before it ran. The checker now finds the bracket that holds a
  FROM. Every query the truth tests run now passes the checker first.
- Fixed: a real parameter saved as "3." (Tableau's form for a whole real
  number) was not read, so its sheets were refused at stage 5 for a blank
  with no value. 11 sheets of the corpus, all bin sizes.
- An end-to-end test runs every stage's script on the demo workbook, with
  BigQuery's answers made by DuckDB on the sandbox data; the scripts of
  stages 4 to 8 had no test of their own before.
- Every zip says whether its lengths must match; two unused constants out.

### v0.16 (level of detail totals; INCLUDE and EXCLUDE)

- Fixed: a total of a FIXED value was taken over rows. Tableau takes it over
  the expression's grain: AVG({FIXED [Customer] : SUM([Sales])}) by Category
  averages customers, each once; SUM of a region total by region and
  category shows the region's total, not that total once per order. The
  demo's "Loose Sheet" changes with this. Section 7.1 has the model.
- INCLUDE and EXCLUDE: worked out after dimension filters, at the view's
  dimensions plus or minus their own. A total of them on a shelf or inside a
  formula (AVG(Sales) - AVG({EXCLUDE ...})) is supported; ATTR, the default
  for EXCLUDE, too. Refused: INCLUDE or EXCLUDE used row by row, a filter or
  a set on such a total, EXCLUDE of a field the view shows in another form,
  and a COUNT of a value as coarse as the view. TEK-F028 is retired.
- Every new form checked on DuckDB and BigQuery with the same answers, and
  against numbers worked out by hand. On the corpus, 13 more sheets compile
  and none that compiled before is refused.

### v0.15 (pivots, sandbox data)

- Pivots (columns to rows) over one table or custom SQL query become
  BigQuery's `UNPIVOT INCLUDE NULLS`: each turned column gives a row with
  its name and its value; the other columns stay as they were. A Null value
  keeps its row. This is believed to be Tableau's behaviour, and still needs
  to be checked in the Tableau session. The turned columns must have one
  type, as BigQuery needs (else TEK-T007). A pivot of joined tables, or
  inside a relationship, stays blocked. Checked on BigQuery and DuckDB with
  the same answer. 11 more sheets and 2 more whole workbooks.
- `tools/sandbox.sql` makes the sandbox tables again. The free sandbox
  deletes a table 60 days after it is made and that cannot be raised, so
  the file is how the demos come back. Checked against the tables: no row
  differs.

### v0.14 (code review)

- A filter card belongs to one worksheet (its zone names it), as in Tableau.
  Before, a card changed every sheet on its dashboard that filtered the same
  field, so a sheet with its own filter on that field moved with another
  sheet's card. Now a card changes its own sheet; a card on a shared filter
  ("all using this data source") changes every sheet that shares it, on any
  dashboard, as that filter has one state. A sheet's own card has a blank of
  its own, so the blank names of existing builds change once.
- A card's values and a map's place names are read by one strict reader: an
  answer with more than one column is refused.

### v0.13 (small leftovers)

- Week numbers (the "Week" date part, and DATEPART('week')): Tableau's week 1
  holds 1 January; BigQuery's WEEK(day) numbers the days before the first
  such day as week 0. So `EXTRACT(WEEK(d) FROM x) + IF(EXTRACT(WEEK(d) FROM
  DATE_TRUNC(x, YEAR)) = 1, 0, 1)`. Checked on BigQuery against Tableau's
  definition worked out independently, for 96 dates over 8 years and weeks
  starting Sunday and Monday: no difference. Still needs the data source's
  week start.
- STDEV, STDEVP, VAR and VARP as totals: STDDEV_SAMP, STDDEV_POP, VAR_SAMP,
  VAR_POP. Median and percentile stay blocked: BigQuery has no exact median
  for grouped totals.
- A condition filter among chosen values keeps the values that are both.
- A set on the Filters shelf (a filter with no rule) keeps the set's members;
  on any other field, not compiled.
- Not done: data blending. The blends in the samples mostly join shapes from
  spatial files, which are not drawn either, and the rest join sources that
  would be one BigQuery project.
- The large set goes from 58% to 59% of worksheets (whole workbooks 73 to
  81), the expert set from 54% to 56%.

### v0.12 (maps)

- A survey of the 234 map sheets in the large set came first: about 70% map
  countries, US states or both, with Tableau's generated latitude and
  longitude. Most use the Automatic mark; 211 colour, 132 label and 45 size.
- Maps of countries and of US states are migrated, filled or as points as
  Tableau draws them: the "Map" mark, or Tableau 2020's generated geometry,
  is filled; Automatic is filled when colour shows a measure, points
  otherwise; circles, shapes and squares are points. Real latitude and
  longitude columns are points too.
- Outlines: Natural Earth 1:110m countries and US Census states (both public
  domain), as world-atlas and us-atlas TopoJSON (ISC). Each fits in one
  dashboard file (142 KB and 117 KB). Countries too small for an outline at
  1:110m (Singapore, Malta) are dots, at a centre worked out from Natural
  Earth 1:50m. tools/make_geo.py rebuilds the files and checks every outline
  has a place and every extra name a place.
- Names: every name and code Natural Earth gives a country (1,025 in all,
  ambiguous ones dropped), a checked list of others Tableau users type
  ("Ivory Coast", "DR Congo", "Türkiye"), and US state names and postal
  codes. Python and the page normalize names the same way; a test runs both.
- Quality guard in stage 5: the place names a map will draw are read from
  its own result and matched. Below 90%, or states of a country other than
  the US, the sheet fails with TEK-T208 and stays a placeholder. Otherwise
  the map, and the report, name what is not on it; the US map names the
  territories its projection has no room for.
- Drawing: the frame fits each place's largest piece of land (France, not
  French Guiana), with at least 30 by 15 degrees around nearby places; shades
  of the series colour for a measure, a second for negatives; labels only
  where an outline has room. Checked by drawing every style in a simulated
  page and looking at the result.
- First reading wrong, caught by the survey: a geometry encoding of
  "Geometry (generated)" is Tableau's own filled map, not a spatial file.
- The large set goes from 55% to 58% of worksheets (whole workbooks 51 to
  73), the expert set from 44% to 54%. Still blocked: maps of shapes from a
  spatial file, cities, ZIP codes, counties and other regions, map layers,
  pie and heatmap marks.

### v0.11 (more sets, Measure Names filters)

- A set by a condition on a total ("profit at or below 0") is a step that
  keeps the values for which the condition holds, joined back like a Top N
  set. "Null left out" leaves the Null value out of the set.
- A set made of two sets (union, intersection, "minus") is OR, AND, AND NOT
  of their memberships.
- Numbers written with a trailing dot ("50.", as Tableau writes a set's
  condition) are read as 50.0.
- A Measure Names filter that lists the measures to show hides the others
  on the rows and columns, as in Tableau.
- Checked on BigQuery: a set made of a condition set and another with Null
  left out gives exactly the local answer.
- The large set goes to 55.3% of worksheets (51 whole workbooks), the expert
  set to 44%. What still blocks as sets and groups is mostly clusters
  (Tableau's own k-means, not migratable as SQL), groups whose values hold
  unusual characters, and sets of several fields.

### v0.10 (filter forms, dates, pages, sets)

- Top N among a chosen list: the ranking step only sees the chosen values
  (or all but the left-out ones, Null kept).
- Combinations of values of several fields, as "Keep Only" and "Exclude" on
  marks make them ("Inclusions (A,B)", "Exclusions (A,B)"): a row is kept
  when one combination holds all its values (or, to exclude, when none
  does), compared with IS NOT DISTINCT FROM so a listed Null matches.
- Relative dates ("last 3 months"): whole periods counted from the one today
  falls in, on BigQuery's clock (UTC). Without "include future", nothing
  after today. A relative week needs the data source's week start. Only one
  such filter is in the samples, so how Tableau counts "include future" is
  an assumption to confirm.
- A range card on a date with a time: two date-and-time boxes. The page adds
  the seconds a phone's box leaves out, since BigQuery needs them; a
  timestamp is compared in UTC.
- Pages: one value at a time, a choice with no "(All)", starting at the page
  the workbook was saved on (read from its window). Pages with no saved page
  stay blocked.
- Sets: one that lists its members (or the ones left out) is a formula for
  its membership, Null in or out as Tableau has it. A Top N set is a ranking
  step after context filters, joined back with LEFT JOIN and read as
  `COALESCE(in, FALSE)`. "In/Out" (`io:`) is the set's TRUE or FALSE, and a
  filter on it keeps TRUE or FALSE. Sets made by a condition, or combining
  other sets, stay blocked.
- Unions are not done: every union in the samples joins CSV or Excel files,
  none BigQuery tables.
- Checked on BigQuery: a Top N set, an exclusion of combinations, Top N among
  a list, a listed set and a page give exactly the local answers.
- The large set goes from 53% to 55% of worksheets (whole workbooks 44 to 50);
  the expert set from 43% to 44%.

### v0.9 (quick wins)

- A whole-number parameter is `SAFE_CAST(TRUNC({{p}}) AS INT64)` in the
  query: the dashboard's rule can only say "a number", and Tableau never
  sends decimals there. The number box steps by 1.
- A range card with "Include Null values" keeps its empty rows whatever the
  ends.
- Groups (Tableau's categorical bins) are written as the formula they stand
  for, `IF [f] IN (...) THEN "name" ... ELSE [f] END` (or the "Other" name),
  and translated like any formula. Values holding both kinds of quote, or a
  backslash, stay blocked.
- Measure Names alone, telling apart measures already on the shelves, no
  longer blocks a worksheet. With a Measure Names filter that hides one of
  them, it still does.
- The large set goes from 52% to 53% of worksheets (whole workbooks 40 to
  44); the expert set stays at 43%. No wildcard filters were found in the
  sample workbooks. The unread filter forms there are Top N among a chosen
  list (20 worksheets) and exclusions of combinations picked from a chart
  (23).

### v0.8 (range and number cards)

- A range card on a number or a date becomes two boxes, "from" and "to".
  Each blank is text inside quotes, cast with `SAFE_CAST`, and empty means
  no limit, so Tableau's "all values" stays all values, new rows included.
  The rule is a plain number (15 digits, 9 decimals) or a date from 1900 to
  2099, which also refuses a year half typed.
- A list card on whole numbers or dates is a checklist like one on text: the
  field is compared as BigQuery writes it as text.
- Ranges that keep or drop Null, and ranges on a date with a time, stay at
  their saved values for now.
- On BigQuery, the demo's monthly sales at the saved dates give exactly the
  old query's twelve numbers.

### v0.7 (verify and report)

- Stage 7 checks three things, all in code: the documents stored in the
  Claude dashboard are the ones built (a changed query fails, a page edited
  by hand is only noted); the page's own check and a fresh run of every
  query; and, for each worksheet whose Tableau numbers the user gives,
  parity.
- Parity reads a Tableau download (CSV or crosstab, UTF-8 or UTF-16, with
  its $, %, thousands separators, K, M and B undone) or the answer to
  Tableau's own SQL. Columns are matched by name, then place. Rows by their
  dimension values. A number shown rounded matches "as displayed" within
  half its last digit.
- One status for the dashboard and each Tableau dashboard in it, and a line
  under the title for every status but verified.
- Stage 8 writes `migration-report.md` from the stage files alone, so the
  same run gives the same report.
- First run, on the live demo: every stored document as built, 5 of 5
  queries ran, status Partial (the running total is a placeholder).

### v0.6 (filter cards)

- A Tableau filter card on a text field, on a dashboard, becomes a dashboard
  filter: a checklist, or a single list for Tableau's one-value cards. Its
  query holds `('{{f}}' = '' OR x IN UNNEST(SPLIT('{{f}}', ',')))`, where an
  empty value means every value, as Tableau's "(All)".
- The values a viewer may pick are read once from BigQuery in stage 5 (up to
  200), and the rule is exactly that list. A value added to the data later
  cannot be picked until the dashboard is built again.
- A card stays at its saved picks (TEK-N013) when its field is not text,
  when its values were not read, are more than 200, or hold a comma, quote
  or look-alike, when a saved pick is NULL or no longer in the data, and for
  exclude, range and latest-value filters.
- At its saved picks, the new query gives exactly the numbers of the old one
  on BigQuery.

### v0.5 (code review, December 2026)

- Bug fixed: a text or date parameter's saved value was filled into its
  blank as a full literal ('West', DATE '2024-01-01'), but the blank already
  sits inside quotes, so the trial run got ''West''. The value is now the bare
  text for its blank, the same as the page sends. A saved date that is not a
  plain date is left out, and its query refused, instead of being copied in.
- The query is checked again after its blanks are filled, since the filled
  query is what runs.
- The read-only check now also checks a table after a subquery or `UNNEST`
  in an old-style comma join (`FROM (SELECT ...) s, other.t`), which it
  skipped before.
- The judge fails, and does not crash, on a connector answer of an
  unexpected shape.
- Not compiled instead of wrong SQL: a latest-value filter on a `FIXED`
  field, and a range of values with neither end.
- Shared helpers in one place: the reason a worksheet stopped, a data
  source's connections, the date function prefixes.
- Speed and memory: parsing all 476 sample workbooks takes about 24 seconds
  (the slowest 0.5 s), peaking at about 15 MB of Python objects.

### v0.4

- Built: the parser (M1) and the rule-based translator (M2).
- New goal: usable by someone who is not technical. No dependencies at run
  time, and the skill ships as one zip.
- The catalogue is `metrics.json`, not `metrics.yml`.
- More differences between Tableau and BigQuery found while writing the
  rules: `IIF` with a NULL test, `INT` cutting decimals, whole-number
  `CEILING` and `FLOOR`, boundary counting in `DATEDIFF`, week numbers.
- Licence and name settled.

### v0.3

- New section 13: when the skill stops, when it asks, and what it never
  asks. One checkpoint at most, before anything is created.
- New section 14: edge cases for empty data, bad values, odd workbooks and
  interrupted runs.
- New section 15: how bugs are kept out.
- Column types come from the warehouse (`schema.json`), not the workbook.
- A trial run of each query before it is stored.
- Safe forms wherever Tableau gives NULL and BigQuery raises an error.
- New status: Incomplete. New files: `schema.json`, `decisions.json`.

### v0.2

- New stage and section for building each worksheet's query (section 7).
  v0.1 translated formulas only.
- `FIXED` is always its own grouped step. The window-function option is gone.
- Translation uses column types. Added operators and a table of differences.
- Fail closed is now an allowlist in the parser.
- Extracts of BigQuery sources and provided published data sources are in
  scope. Relationships are flagged.
- Filters are mapped by kind, with their limits stated.
- Section 3 corrected: two access modes, the limits of the page check, how
  filters and certified queries work, what a rerun does to shared queries.
- Security controls reworded to say what actually enforces each one.
- Verification: status on the dashboard itself, a Partial status, and what a
  parity pass does and does not cover.
- The lockfile key includes columns, types and tool version.
- `views.sql` holds row-level fields only.
