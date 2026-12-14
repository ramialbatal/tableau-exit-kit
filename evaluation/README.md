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
blocks the rest. On 14 December 2026:

| Set | Worksheets (not empty) | Would migrate | Whole workbooks |
|---|---|---|---|
| `github` (these 96) | 696 | 403 (58%) | 24 |
| `expert` | 543 | 316 (58%) | 12 |
| `bigquery` | 62 | 53 (85%) | 10 |
| `tableau` | 42 | 20 (48%) | 9 |
| all 402 GitHub workbooks, with those not here | 3,232 | 60% | 85 |

`tests/test_evaluation.py` fails if any of the first four numbers falls.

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
3. **Tableau itself.** Not done yet. Three workbooks made for it
   (`tools/make_truth_workbook.py`) are to be opened in Tableau Desktop and
   their numbers compared with the skill's, with `scripts/verify.py
   --tableau`. Until then, a migrated dashboard says it is "unverified".
