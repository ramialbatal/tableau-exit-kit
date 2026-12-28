# Error codes

Generated from `skill/scripts/exitkit/errors.py`. Do not edit by hand.

## Stops

Nothing is built.

| Code | What it means | What to do |
|---|---|---|
| TEK-S001 | The file could not be opened. | Check the path and that the file still exists, then run again. |
| TEK-S002 | The file is not a Tableau workbook or data source. | Give a .twb or .twbx workbook, or a .tds or .tdsx data source. |
| TEK-S003 | The packaged file is damaged or unsafe to open. | Export the workbook again from Tableau. |
| TEK-S004 | The package does not hold exactly one workbook or data source. | Export the workbook again from Tableau as a single .twbx file. |
| TEK-S005 | The workbook XML is damaged and cannot be read. | Export the workbook again from Tableau. |
| TEK-S006 | The file declares XML entities or a document type, which Tableau files never do. | Do not use this file. Export the workbook again from Tableau. |
| TEK-S007 | The file is larger or more deeply nested than the limits allow. | Split the workbook, or raise the limit if you trust the file. |
| TEK-S008 | The XML is not a Tableau workbook or data source. | Give a file exported from Tableau. |
| TEK-S009 | No data source in this workbook points at BigQuery. | This version migrates BigQuery sources only. The sources found are listed in the inventory. |
| TEK-S010 | A file from an earlier step is missing or cannot be read. | Run the earlier step again. Do not write or repair the file by hand. |
| TEK-S011 | A data source's queries have no billing project, or the one given is not a BigQuery project id. | Ask the user which BigQuery project that data source's queries should bill to, then plan again with --bill. |
| TEK-S012 | A data source named for billing is not one of the workbook's BigQuery data sources. | Use a name or caption from the billing list that check_sql.py --billing prints. |
| TEK-S013 | BigQuery's job history cannot be asked: the time, the location or the tables are not usable. | Give the time with its time zone (2026-01-31T09:30:00+01:00) and the location of the data (us, eu, europe-west2). If no worksheet passed stage 5, there is nothing to compare. |

## Blocks

The worksheet that owns the item is not migrated.

| Code | What it means | What to do |
|---|---|---|
| TEK-F001 | The workbook holds a part this version does not understand. | Report the part named in the detail so a handler can be added. |
| TEK-F002 | A known part carries a setting this version does not understand. | Report the setting named in the detail so a handler can be added. |
| TEK-F010 | The data source is not BigQuery. | Move the data to BigQuery, or rebuild these charts by hand. |
| TEK-F011 | The data source is published on Tableau Server and its file was not provided. | Download the data source from Tableau Server (.tds or .tdsx) and run again with it. |
| TEK-F012 | The data source uses relationships between tables in a way this version does not migrate. | The detail says what. Relationships are migrated for measures of one table by dimensions of a related one; for the rest, use a join or a custom SQL query. |
| TEK-F013 | The worksheet blends data sources in a way this version does not migrate. | The detail says what. Blends are migrated when each secondary source links to the primary on a field of the sheet; filters or pages on a secondary source's fields are not. Combine the sources in one query. |
| TEK-F014 | The connection runs initial SQL. | Not migrated. Move what the initial SQL does into the tables or a view. |
| TEK-F015 | The connection uses BigQuery legacy SQL. | Switch the connection to standard SQL in Tableau and export again. |
| TEK-F016 | The data source combines tables in a way this version does not migrate. | The detail says what. Joins, pivots and unions of tables are migrated; unions of joined tables and all the files of a folder are not. Use a custom SQL query. |
| TEK-F020 | The worksheet uses a table calculation this version does not migrate. | The detail says what. Running totals, rank, percent of total, differences and most table functions are migrated. |
| TEK-F021 | The worksheet uses a filter kind this version does not migrate. | The detail says what. Lists, ranges, Top N, conditions and relative dates are migrated; wildcard filters and rarer forms are not. |
| TEK-F022 | A field is aggregated or split in a way this version does not migrate. | The detail names the aggregation. |
| TEK-F023 | The worksheet uses Measure Names or Measure Values in a way this version does not migrate. | Measure Names and Measure Values are migrated when the sheet lists its measures under Measure Values. The detail names the field. |
| TEK-F024 | The worksheet is a map this version does not migrate. | The detail says why. Maps of countries, US states, counties, ZIP codes and cities, and of latitude and longitude, are migrated; maps of other places, of shapes from a spatial file, and with a number on rows or columns are not. |
| TEK-F025 | The worksheet uses a set, a bin or a group in a form this version does not migrate. | The detail says what. Most sets, bins and groups are migrated; clusters are not. A calculated field with CASE can replace a group. |
| TEK-F026 | The worksheet depends on who is viewing it (a user filter or user function). | The sheet is not migrated. Set the rule in BigQuery, with row access policies. |
| TEK-F027 | A calculated field passes raw SQL to the database. | Not migrated. Rewrite the field with Tableau functions. |
| TEK-F030 | The worksheet refers to a data source or field that is not in the workbook. | Open the workbook in Tableau, fix the broken reference and export again. |
| TEK-F031 | The worksheet uses the Pages shelf in a form that is not migrated. | A sheet with one field on Pages shows the page saved in the workbook. Pages of several fields, or with no saved page, are not migrated. Use a filter in place of the page control. |
| TEK-F032 | The worksheet shows a forecast. | Not migrated. Tableau works out forecasts itself, so no query can return them. |
| TEK-T001 | A formula uses a function or operator outside the tested rules. | The field is not translated. The detail names the function. |
| TEK-T002 | A formula could not be read. | Open the field in Tableau and check that it is valid, then export again. |
| TEK-T003 | A formula combines types in a way the rules do not cover. | The detail names the types. Add an explicit conversion in Tableau, or rebuild this field by hand. |
| TEK-T004 | A field's column was not found in the warehouse. | The column may have been renamed or removed since the workbook was saved. |
| TEK-T005 | A formula uses a construct this version does not migrate. | The detail names the construct. |
| TEK-T006 | A column has a type this version does not migrate. | Arrays, records, bytes, time-of-day, geography and JSON columns are not migrated. |
| TEK-T007 | A pivot or a union puts columns of different types into one column. | BigQuery needs one type for the column. Pivot or union only columns of one type, or cast them in a custom SQL query. |
| TEK-T101 | The worksheet shows one mark per row (Aggregate Measures is off) with something this version does not migrate that way. | The detail says what: a count, a total calculation, a level of detail value, a Top N, a set or a table calculation. |
| TEK-T102 | A field on the worksheet cannot be written as part of a query. | The detail names the field or how it is totalled. |
| TEK-T103 | A filter on the worksheet cannot be written as SQL. | The detail names the filter kind or value. |
| TEK-T104 | The data source's tables cannot be written as SQL. | The detail names the part: a join, custom SQL with a parameter of an unknown type, or a table with no name. |
| TEK-T201 | The query is not a single read-only SELECT. | Custom SQL must be one SELECT. The detail names what was found. |
| TEK-T202 | The query reads a table outside the datasets the workbook names. | The detail names the dataset, or a table function that is not in one of them. Check the workbook's connection, or the custom SQL. |
| TEK-T203 | BigQuery rejected the query in a dry run. | The detail gives BigQuery's message. A column or table may have changed since the workbook was saved. |
| TEK-T204 | The query would scan more data than the limit allows. | Every viewer runs it on each load. Narrow it in Tableau with a filter, or raise the limit on purpose. |
| TEK-T205 | The query failed, or returned too many rows, when it was run once. | The detail gives BigQuery's message or the row count. |
| TEK-T206 | BigQuery's answer does not have the columns the query names. | This is a bug in the skill if it ever happens. Report it. |
| TEK-T208 | The map's places are not all known places of their kind. | This version draws maps of countries, US states, counties, ZIP codes and cities. The detail names values it does not find. The sheet stays as a placeholder rather than a map that leaves places out. |

## Notes

The item is left out or changed. The worksheet still migrates.

| Code | What it means | What to do |
|---|---|---|
| TEK-N001 | Phone and tablet layouts are ignored. | The default layout is used. |
| TEK-N002 | A dashboard object is left out. | Images, web pages and extensions are not migrated. |
| TEK-N003 | The connection has settings that were not read. | Only their names are listed. Values are never copied. |
| TEK-N004 | A reference line's confidence interval is left out. | The marks and the other reference lines are drawn. Add it by hand on the new dashboard if needed. |
| TEK-N005 | The data source is an extract. It is migrated as a live query. | Numbers will come from live data, not from the last extract refresh. |
| TEK-N006 | A calculated field is not used by any worksheet. | It is not translated. |
| TEK-N007 | A custom SQL query contains parameters. | Each becomes a dashboard filter where it can. One that cannot is written in at its saved value, and the report lists it. |
| TEK-N008 | Some dashboard actions are not migrated. | Click to filter and highlighting are. Links and actions that change a parameter or a set are not. |
| TEK-N009 | A story is not migrated. | Its sheets and dashboards are migrated on their own. |
| TEK-N010 | What a click had chosen when the workbook was saved is left out. | The chart opens unfiltered. Click on the other chart to filter it. |
| TEK-N012 | A trend line of a kind this version does not know is left out. | The chart's own numbers are unchanged. Add the line by hand on the new dashboard if needed. |
| TEK-N013 | A filter card stays at the choice saved in the workbook. | Its values could not be read as a list a viewer can pick from. The detail says why. |
| TEK-N011 | A sheet's totals or subtotals are left out. | They could not be worked out exactly: the detail says why. The other numbers are unchanged. Add totals by hand on the new dashboard if needed. |
| TEK-N015 | Weeks start on Sunday: the workbook does not say. | Neither the data source nor the workbook's locale sets a week start, so Tableau takes it from the computer that opens the workbook. The migration uses Sunday, as Tableau does in English (US). Set the week start in Tableau (Date Properties) before migrating if the dashboard's weeks start on Monday. |
| TEK-N017 | Fiscal years are shown as calendar years. | A data source's fiscal year starts in the month the detail names. The migration counts years and quarters from January, so a fiscal year or quarter on a sheet differs from Tableau's. |
| TEK-N016 | A parameter on the Marks card is left out. | It is one value for every mark, so the chart's numbers are unchanged. The new chart does not draw or show it (as a color, label, size or tooltip line). The detail names the parameter and the shelf. |
| TEK-N014 | A dashboard part that a value shows or hides is always shown. | Tableau shows or hides it by a parameter or a field (dynamic zone visibility); the new dashboard shows it. Its numbers are unchanged. |

## Bugs

The skill itself failed. Claude reports it and does not work around it.

| Code | What it means | What to do |
|---|---|---|
| TEK-B001 | The skill failed in a way it should not. | This is a bug in the skill. Report the code and the step. Do not write the missing output by hand. |
| TEK-B002 | A file written by the skill does not pass its own checks. | This is a bug in the skill. Report the code and the step. Do not edit the file by hand. |
