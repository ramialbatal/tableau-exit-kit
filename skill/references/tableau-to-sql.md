# Translation rules: what is settled and what is not

The rules themselves are in `scripts/exitkit/rules.py`. Every rule has an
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

## To confirm against Tableau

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

## Left out on purpose

| Formula | Why it is not translated |
|---|---|
| `DATEPART('week', d)` | Tableau and BigQuery number the weeks of a year differently. |
| `DATETRUNC('week', d)` with no week start set | The first day of the week is a setting of the data source. With none recorded, the week is not guessed. |
| `LEFT`, `RIGHT`, `MID` with a length that is negative or computed | What Tableau returns is not confirmed. |
| `'it''s'` and `'a\b'` | How Tableau reads a doubled quote or a backslash in text is not confirmed. |
| `#1/2/2025#` | Day first or month first depends on the locale. Only `#2025-01-02#` is read. |
| `%` and `^` | Not in the tested list yet. |
| `MEDIAN` | Held back until it is known whether BigQuery has an exact median that works with grouping. |
| `STR`, `DATE` on text | The result depends on formats that are not confirmed. |
