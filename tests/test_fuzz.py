"""Damaged workbooks: stages 2 to 6 either work or stop with a reason, never
crash. Each run takes a workbook from the evaluation set, makes every source
BigQuery so the later stages have something to build, then removes or
changes a few of the parts the parser reads. A crash here is a bug.

The same loop, run 12,000 times with other seeds,
found nothing on 14 December 2026. CI runs a short, fixed sample."""

import random

import pytest

from exitkit import build, catalogue, checks, loader, parse, query
from exitkit.errors import StopError
from conftest import ROOT

FILES = sorted((ROOT / "evaluation" / "workbooks").glob("*/*.twb"))
PARTS = {"filter", "groupfilter", "column", "column-instance", "zone", "relation", "pane",
         "encodings", "color", "rows", "cols", "calculation", "connection", "named-connection",
         "members", "member", "range", "table", "view", "datasource", "metadata-record", "tag",
         "group", "groups", "window", "card"}
VALUES = ["", "x", "[", "]", "0", "-1", "%null%", "[a].[b]", "true", "3."]
TYPES = {"string": "STRING", "integer": "INT64", "real": "FLOAT64", "date": "DATE",
         "datetime": "DATETIME", "boolean": "BOOL"}


def damaged(seed: int):
    rng = random.Random(seed)
    root = loader.load(rng.choice(FILES)).root
    for nc in root.iter("named-connection"):
        for c in nc.findall("connection"):
            if c.get("class") != "bigquery":
                c.attrib.clear()
                c.attrib.update({"class": "bigquery", "CATALOG": "p", "schema": "s"})
    parents = {child: parent for parent in root.iter() for child in parent}
    pool = [e for e in root.iter() if e.tag in PARTS]
    for _ in range(rng.randint(1, 4) if pool else 0):
        el = rng.choice(pool)
        if el.attrib and rng.random() < 0.6:
            key = rng.choice(sorted(el.attrib))
            if rng.random() < 0.5:
                del el.attrib[key]
            else:
                el.attrib[key] = rng.choice(VALUES)
        elif el in parents and el in list(parents[el]):
            parents[el].remove(el)
    return loader.Loaded(kind=root.tag, root=root, file_name="w.twb", sha256="0", packaged=False)


@pytest.mark.parametrize("seed", range(120))
def test_a_damaged_workbook_never_crashes(seed):
    try:
        inv = parse.build_inventory(damaged(seed))
    except StopError:
        return
    schema = {"schema_version": 1, "datasources": {}}
    for ds in inv["datasources"]:
        tables: dict = {}
        for m in ds["metadata"]:
            tables.setdefault(m.get("parent_name") or "t", {"columns": {}})["columns"][
                m.get("remote_name") or m["local_name"]] = TYPES.get(m.get("local_type"), "STRING")
        schema["datasources"][ds["name"]] = {"tables": tables}
    cat = catalogue.build_catalogue(inv, schema)
    q = query.build_queries(inv, cat)
    plan = checks.plan(inv, cat, q, "p")
    build.build(inv, q, checks.judge(plan, {}), "p", cat)
