# Translation rules: what is settled and what is not

The rules themselves are in `skill/scripts/exitkit/rules.py`. Every rule has an
exact expected result in `tests/test_translate.py`.

This file lists what each rule assumes about Tableau. A rule marked
**to confirm** follows Tableau's documentation or common knowledge, and has
not yet been checked against numbers from Tableau itself.

## Settled by BigQuery's own behaviour

| Rule | Why |
|---|---|
| `a / b` becomes `SAFE_DIVIDE(a, b)` | BigQuery raises an error on division by zero and fails the whole query. |
| A date compared with a timestamp is first turned into a timestamp | BigQuery does not compare the two types. |
| `DATEADD` on a timestamp with month, quarter, year or week goes through `DATETIME_ADD` | `TIMESTAMP_ADD` does not take those parts. |
| `DATEDIFF` on timestamps goes through `DATETIME_DIFF` | `TIMESTAMP_DIFF` counts whole intervals. `DATETIME_DIFF` counts boundaries crossed. |
| `CEILING` and `FLOOR` use `SAFE_CAST(... AS INT64)` | `CEIL` and `FLOOR` give a decimal number in BigQuery. |
| `DIV(a, b)` becomes `IF(b = 0, NULL, DIV(a, b))` | `DIV` raises an error on zero. |

## Confirmed against Tableau

Checked in Tableau Desktop on BigQuery (`truth/README.md`, 15 and 16 December 2026).

| Rule | What Tableau does |
|---|---|
| A quote written twice in text (`'it''s'`) | One quote (Q1). |
| `MID` from position 0, `MID` and `LEFT` with a computed or negative length | `MID` from 0 starts at the first character; a negative length gives empty text (F1). |
| `a % b` | The remainder; NULL when `b` is 0 (F2). |
| `STR` of a number, a true or false, a date or a date-time | As BigQuery's `CAST` writes it: "1.5", "2" for 2.0, "true", "2025-03-07 10:30:00" (F3). |
| `DATENAME` of a month, a weekday, a quarter | "March", "Friday", "2" (F2, F3). |
| Filters that keep or drop NULL, `FIXED` with dimension and context filters, totals of level of detail values | As section 7.1 of DESIGN.md says (session 1, T and L sheets). |

## Still assumed

These follow Tableau's documentation or common knowledge and have not been
checked against numbers from Tableau itself.

| Rule | What is assumed |
|---|---|
| Division by zero | Tableau gives NULL. |
| `IIF(test, a, b)` with a NULL test | Tableau gives NULL, or the fourth argument. Hence `CASE`, not `IF`. |
| `INT(x)` | Tableau cuts the decimals off, toward zero. Hence `TRUNC`. On text that is not a number it gives NULL. |
| `MIN(a, b)`, `MAX(a, b)` | NULL when either value is NULL, as `LEAST` and `GREATEST` do. |
| `DATEDIFF(part, start, end)` | Counts the boundaries of the part that are crossed. |
| `TRIM(s)` | Translated as BigQuery's `TRIM`, which removes all leading and trailing white space, not only spaces. |
| `CONTAINS`, `=` on text | Case-sensitive, as BigQuery is. |
| `ROUND(x, n)` | Rounds halves away from zero, as BigQuery does. |
| date `+` whole number | Adds days. |
| `TODAY()`, `NOW()` | Translated to BigQuery's clock, which is UTC. Which clock Tableau used is an open question. |
| `MEDIAN`, `PERCENTILE` | Exact, halfway or in proportion between the two nearest values. |
| `TOTAL(COUNTD(x))`, percent of total of a distinct count | Counted again over the rows of the partition, not added up. |
| A table calculation along a sorted field | Follows the order the sheet shows. |
| Weeks with no week start in the data source | The workbook's locale decides; with none, Sunday, as Tableau does in English (US). TEK-N015 says so. |

## Left out on purpose

| Formula | Why it is not translated |
|---|---|
| A backslash in text (`'a\b'`) | How Tableau reads it is not confirmed. |
| `#1/2/2025#` | Day first or month first depends on the locale. Only `#2025-01-02#` is read. |
| `DATE` of text, `DATEPARSE` without a fixed pattern | The result depends on formats that are not confirmed. |

`SPLIT` with a negative part, `FINDNTH`, `MAKEDATE` and `DATEPARSE` are
translated, but Tableau itself cannot run them on BigQuery, so their
answers were checked by hand only.
