# Checks against Tableau itself

Small workbooks built so that each sheet's numbers show whether the skill
does what Tableau does. They were opened in Tableau Desktop on the sandbox
data in BigQuery, every sheet's numbers were exported, and
`tests/test_truth.py` compares the skill's answers with those exports on
every change.

| Session | Workbooks | Sheets | Result | Exports |
|---|---|---|---|---|
| 15 December 2026 | `truth-1.twb` to `truth-4.twb` | 43 | All match (P1, a sheet with pages, checked by hand) | `tableau-2026-12-15/`, with `comparison.md` |
| 16 December 2026, Tableau 2026.3 | `truth-5.twb`, plus a group made in Tableau | 22 | All match (F1 and F2 partly by hand: Tableau could not run some functions on BigQuery) | `tableau-2026-12-16/` |

65 sheets in all. Separately, four public workbooks on Tableau's Superstore
sample data were opened in Tableau 2026.3 and 34 of 34 migrated sheets
matched (DESIGN.md, v0.26). Their exports are not stored: the workbooks
carry no licence.

The skill's answers for every sheet are in `ANSWERS.md` (made by
`python tools/truth.py answers`). The sessions are recorded below, newest
first.

# Session 2: results (16 December 2026)

Tableau Desktop 2026.3, BigQuery. The exports and Tableau's own save of the
workbook after the session (`truth-5-saved.twb`, sign-in name removed) are in
`tableau-2026-12-16/`; tests/test_truth.py compares them with the code.

- F1, F2: match. Tableau could not run SPLIT with a negative part, FINDNTH,
  MAKEDATE or DATEPARSE on BigQuery (red pills), and LEFT of a negative
  length failed in BigQuery; checked by hand without them.
- F3, now known: STR(1.5) "1.5", STR(2.0) "2", STR(1 = 1) "true",
  DATENAME('quarter') "2", STR of a date-time "2025-03-07 10:30:00".
- T1 to T6, RF1, RT1, RP1, RC1, A1, A2: match.
- P1, P2: Tableau ignored the generated "Percentage of" setting; set by hand,
  the numbers match ours. It saves the setting and a percent of total.
- M1 to M3: the guess was wrong. Tableau took the computer's country
  (Ireland) and placed nothing; with United States, it placed only cities
  whose name no other US place has (5 of 15), and with the state, every
  real pair (11 of 15). It never picks the larger city.
- MV1: Tableau showed every measure of the data source; its save lists them
  all, and on that save ours match.
- G1: a group of East and West; matches.
- "Truth sales 5" did not open ("Unable to update relation"); A1 and A2 were
  rebuilt on a new connection. The generator now writes a date's default
  aggregation as Year, as Tableau does.

# Session 2: what it was to check, and the guesses beforehand

`truth-5.twb`, 21 sheets, plus one group you make yourself in Tableau.
About 45 minutes. Exports go in a new folder, `tableau-exports-2`.

| Sheets | What they check |
|---|---|
| F1 to F3 | Functions: MID from 0, computed MID, LEFT of a negative, SPLIT past the last part, FIND, FINDNTH, DATEPARSE, `%`, SQRT of -1, MAKEDATE of 30 February, DATENAME; and F3, whose answer we do not know yet (STR of 1.5, of 2.0, of true, of a date-time; DATENAME of a quarter) |
| T1 to T6 | Table calculations: dense and modified rank, a moving average, TOTAL of an average, INDEX, LOOKUP |
| P1, P2 | Analysis > Percentage of, column and row |
| RF1, RT1, RP1, RC1 | Relationships: a filter on the other table, a Top N, a percent of total, a fixed label |
| M1 to M3 | Maps of cities: plain, with names several cities share, and with their state |
| A1, A2 | One mark per row (Aggregate Measures off), and a scatter plot |
| MV1 | Measure Values with a Measure Names filter of All |
| G1 (made by hand) | A group: what Tableau writes for one |

Our guesses, to see confirmed or corrected: MID from 0 starts at the first
character; SPLIT past the last part is empty; a city name shared by several
cities goes to the one with ten times the people of the next, else is not
drawn (M2: London is London, England; Springfield, Portland not drawn; Paris
is Paris, France); a filter on the other table's field keeps the rows related
to one that passes it (RF1); Measure Values of All shows the measures the
view depends on (MV1).

For the maps, View Data shows each city's latitude and longitude: that says
which city Tableau chose.

# Session 1 (15 December 2026)

Four small workbooks, 43 sheets. These are the steps followed, kept so a
session can be run again (for example after a change to the skill, or on a
new version of Tableau). It takes about an hour.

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

`truth-2.twb` (relationships, table calculations) was made before the skill
migrated those sheets; Tableau's numbers from this session were used to
build them, and they now match.

## What each workbook checks

| Workbook | Sheets | What |
|---|---|---|
| `truth-1.twb` | 15 | FIXED with dimension and context filters, filters that keep or drop Null, a measure filter, inner and left joins, Top N with a tie, filter values with `#` and `\`, and the demo dashboard's own sheets |
| `truth-2.twb` | 7 | Relationships and table calculations (percent of total, running total, rank) |
| `truth-3.twb` | 9 | Listed, Top N and condition sets, a set of sets, Top N within a list, excluded combinations, a relative date, a Measure Names filter, pages |
| `truth-4.twb` | 12 | Totals of FIXED, INCLUDE and EXCLUDE values, on a shelf and inside a formula; a pivot; a quote written twice in a formula |

The sheets that matter most are L1 to L9 in `truth-4.twb`. They test how a
total of a level of detail value is worked out, which the skill changed on
14 December 2026 from Tableau's documentation. L1 tells the two models apart
at once: East and A shows 27 if the skill is right, and 54 if it is not.

`F3 Last year by month` in `truth-3.twb` uses today's date. Its answer is for
a session held in 2026; in 2027 run `python tools/truth.py answers` first.
