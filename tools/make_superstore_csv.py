#!/usr/bin/env python3
"""Tableau's Superstore sample (Sample - Superstore.xlsx, shipped with
Tableau Desktop under My Tableau Repository/Datasources) as three CSV files
for the sandbox's `superstore` dataset: orders, returns, people.

Column names become BigQuery's ("Order ID" -> Order_ID). Older Superstore
versions call three columns otherwise, so those are written twice: Country
and Country_Region, State and State_Province, Person and Regional_Manager.
The data is Tableau's: it goes to the sandbox, not into this repository.

Upload each file in the BigQuery console (Create table, Upload, CSV, auto
detect, one header row), then fix the two columns auto detect gets wrong:
    CREATE OR REPLACE TABLE `tableau-exit-kit.superstore.returns` AS
    SELECT Order_ID, IF(Returned, 'Yes', 'No') AS Returned
    FROM `tableau-exit-kit.superstore.returns`;
and the people table, whose four rows auto detect leaves without names.

Usage: make_superstore_csv.py SAMPLE.xlsx OUT_DIR   (needs openpyxl)
"""
import csv
import re
import sys
from pathlib import Path

import openpyxl

ALIAS = {"Country/Region": "Country", "State/Province": "State", "Regional Manager": "Person"}


def snake(h: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", h).strip("_")


def main(xlsx: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(xlsx, read_only=True)
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        head = list(rows[0])
        extra = [h for h in head if h in ALIAS]
        with (out / f"{ws.title.lower()}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([snake(h) for h in head] + [ALIAS[h] for h in extra])
            for r in rows[1:]:
                r = [v.date().isoformat() if hasattr(v, "date") else v for v in r]
                w.writerow(r + [r[head.index(h)] for h in extra])
        print(ws.title, len(rows) - 1, "rows")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
