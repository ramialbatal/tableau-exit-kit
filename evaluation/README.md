# Evaluation set

Real Tableau workbooks that the skill is measured on. Only workbooks whose
source repository carries a licence that allows them to be copied are here:
214 of the 569 that the evaluation uses.

| Set | Here | What it is |
|---|---|---|
| `github` | 96 | Public workbooks found on GitHub, of every kind of source |
| `expert` | 71 | Every workbook in four Packt books on Tableau (all MIT) |
| `bigquery` | 25 | Public workbooks whose data is in BigQuery |
| `tableau` | 22 | Tableau's own sample workbooks, from four of its MIT repositories |

Each file is the one its source repository holds at the commit that
`manifest.json` names, so anyone can check it: the git blob of every copied
file from GitHub was compared with the one at that commit, and all match.
`.twb` files are copied unchanged. A `.twbx` is a zip of the workbook and its
data; only the `.twb` inside it is kept, without the data extract or images.
One 68 MB Tableau sample (`geocoding.twbx`) is left out for its size.

`manifest.json` gives, for each file, its source (repository, commit and
path), its licence, the licence file in `licences/` and its SHA-256.
`tests/test_evaluation.py` checks all of it on every CI run, and that the
skill reads every file without a bug.

## Licences

Kept: MIT (183 files), Apache-2.0 (30) and BSD (1). Each repository's licence
text is in `licences/`, as those licences ask. The copyright stays with the
authors named there.

Left out (`not_included.tsv`, 355 files): repositories with no licence file
(342), so all rights are reserved; GPL-3.0 (7) and AGPL (1), which would put
their terms on this repository; Creative Commons (4), whose exact terms were
not checked; and one with a custom notice. They are listed by URL, so the
full set can be fetched again for a private run.

## Running it

```
python tools/coverage.py skill/scripts github evaluation/workbooks/github/*.twb
```

prints which worksheets would migrate if the data were in BigQuery, and what
blocks the rest. `tools/coverage_compiled.py`, with the same arguments, is
stricter: it also builds each sheet's query (stages 3 and 4), with the
column types the workbook records. On 27 December 2026 (the last row on
21 December, when the files not kept here were last fetched):

| Set | Workbooks | Worksheets (not empty) | Nothing blocks them at stage 2 | Query built | Whole workbooks (query built) |
|---|---|---|---|---|---|
| `github` (these 96) | 96 | 693 | 667 (96%) | 632 (91%) | 67 |
| `expert` | 71 | 538 | 502 (93%) | 435 (81%) | 24 |
| `bigquery` (these 25) | 25 | 59 | 56 (95%) | 53 (90%) | 15 |
| `tableau` | 22 | 42 | 38 (90%) | 32 (76%) | 9 |
| These 214 together | 214 | 1,332 | 1,263 (95%) | 1,152 (86%) | 115 |
| All 569, with those not here (21 December) | 566 | 3,817 | 3,486 (91%) | 2,999 (79%) | 251 |

Three of the files not here no longer open at their source's latest commit
(TEK-S002), so 566 of the 569 are counted.

`tests/test_evaluation.py` fails if the number of sheets that would migrate
falls in any of the first four sets.

To look at the pages themselves with no BigQuery,

```
python tools/sample_pages.py out evaluation/workbooks/github/*.twb
```

writes each workbook's page with invented rows (it needs Node and d3). The
numbers mean nothing; the shapes, titles, headers and layout are the page's
own. `tests/test_sample_pages.py` draws every one in a browser and fails on
a page that breaks or a chart that draws nothing.

## What this measures, and what it does not

This counts what the skill can read and turn into SQL. It does not prove the
numbers are right. That comes from three other checks:

1. **Answers worked out by hand.** `tests/test_query.py` runs the generated
   SQL on a small table with awkward values (Nulls, quotes, ties, negative
   numbers) and compares it with answers worked out by hand from Tableau's
   documented rules. Every one of those queries also passes stage 5's own SQL
   check first.
2. **BigQuery.** The same queries were run on a real BigQuery project
   (`tools/sandbox.sql` makes its tables) and gave the same answers as DuckDB.
3. **Tableau itself.** Five workbooks made for it
   (`tools/make_truth_workbook.py`) were opened in Tableau Desktop on the
   same BigQuery data, in two sessions (15 and 16 December 2026): all 65
   sheets match Tableau's numbers. See [`truth/`](../truth/README.md). A
   migrated dashboard still says "unverified" until its own owner gives
   Tableau's numbers for it.
