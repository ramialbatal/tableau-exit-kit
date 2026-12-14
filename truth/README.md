# The Tableau session

Four small workbooks, 44 sheets, each built so that one number shows whether
the skill does what Tableau does. Open them in Tableau Desktop, export each
sheet's numbers, and the comparison is run by code. It takes about an hour.

This is the only check that proves the migrated numbers match Tableau's.
Until it is done, every migrated dashboard says "unverified".

## What you need

- **Tableau Desktop.** The free 14-day trial is enough
  (tableau.com/products/trial). Tableau Public does not connect to BigQuery.
- **Your personal Google account**, the one that owns the BigQuery project
  `tableau-exit-kit`. Not a work account.
- **The four workbooks** in this folder: `truth-1.twb` to `truth-4.twb`.

Before you start, check that the sandbox tables are still there: open the
BigQuery console, project `tableau-exit-kit`, and look for the datasets `demo`
and `sales`. The free sandbox deletes tables 60 days after they are made
(next on about 12 February 2027). If they are gone, paste
`tools/sandbox.sql` into the BigQuery console and run it: it makes them again
with exactly the same rows.

## Steps

1. Make a folder on your computer called `tableau-exports`.
2. Open `truth-1.twb` in Tableau Desktop. When it asks, sign in to Google
   with your personal account and allow Tableau to use BigQuery. If it asks
   for a billing project, choose `tableau-exit-kit`.
3. For each sheet tab at the bottom of the window:
   - Click the tab, and wait for the chart to draw.
   - Choose **Worksheet → Export → Data…**, and save as CSV.
     (If your version has no CSV there: **Analysis → View Data…**, the
     **Summary** tab, then **Export All**.)
   - Name the file exactly like the sheet, for example
     `L1 SUM of a coarser FIXED.csv`, in `tableau-exports`.
   - If a sheet shows an error or no chart, take a screenshot instead and
     put it in the same folder with the sheet's name.
4. Do the same for `truth-2.twb`, `truth-3.twb` and `truth-4.twb`.
5. Zip `tableau-exports` and send it in the chat.

Leave every sheet as it opens: do not change a filter, a page or a sort.
The answers expect the values the workbook was saved with.

## What happens next

`python tools/truth.py compare tableau-exports` compares each export with
the skill's answer (in `ANSWERS.md`) and writes `comparison.md`:

| Outcome | Means |
|---|---|
| `verified` | The same numbers |
| `matches_as_displayed` | The same, at the decimal places Tableau shows |
| `failed` | A difference: the row, the column, ours and Tableau's |
| `not_readable` | The file could not be read |

`truth-2.twb` has no answers of ours: its sheets (relationships, table
calculations) are what the skill cannot migrate yet, and Tableau's numbers
are what is needed to build them.

## What each workbook checks

| Workbook | Sheets | What |
|---|---|---|
| `truth-1.twb` | 15 | FIXED with dimension and context filters, filters that keep or drop Null, a measure filter, inner and left joins, Top N with a tie, filter values with `#` and `\`, and the demo dashboard's own sheets |
| `truth-2.twb` | 7 | Relationships and table calculations (percent of total, running total, rank) |
| `truth-3.twb` | 10 | Groups, listed, Top N and condition sets, a set of sets, Top N within a list, excluded combinations, a relative date, a Measure Names filter, pages |
| `truth-4.twb` | 12 | Totals of FIXED, INCLUDE and EXCLUDE values, on a shelf and inside a formula; a pivot; a quote written twice in a formula |

The sheets that matter most are L1 to L9 in `truth-4.twb`. They test how a
total of a level of detail value is worked out, which the skill changed on
14 December 2026 from Tableau's documentation. L1 tells the two models apart
at once: East and A shows 27 if the skill is right, and 54 if it is not.

`F3 Last year by month` in `truth-3.twb` uses today's date. Its answer is for
a session held in 2026; in 2027 run `python tools/truth.py answers` first.
