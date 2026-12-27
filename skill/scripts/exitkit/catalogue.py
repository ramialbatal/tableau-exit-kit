"""Stage 3: build the metric catalogue from the inventory and the warehouse schema.

One entry per field that a migratable worksheet uses: a plain column, or a
calculated field with its BigQuery expression. A field the rules cannot
translate keeps its entry, with the reason, and the worksheets that use it
are counted as not translated. Nothing vanishes.
"""

from __future__ import annotations

import hashlib
import re

from . import INVENTORY_SCHEMA_VERSION, TOOL_VERSION, calc, clicks, canon, parse, rules
from .errors import CATALOGUE, BugError, StopError

CATALOGUE_SCHEMA_VERSION = 2       # 2: row_level, and INCLUDE, EXCLUDE and totals as steps
WAREHOUSE_SCHEMA_VERSION = 1


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------

def check_inventory(inv) -> None:
    """The inventory is written by stage 2. If it does not pass stage 2's own
    checks here, it was changed or cut short on the way."""
    if not isinstance(inv, dict) or inv.get("schema_version") != INVENTORY_SCHEMA_VERSION:
        raise StopError("TEK-S010", "inventory.json is not from this version of the skill")
    try:
        parse.validate_inventory(inv)
    except BugError as e:
        raise StopError("TEK-S010", f"inventory.json: {e.detail}") from None


def check_catalogue(cat) -> None:
    """metrics.json is written by stage 3. One from another version of the
    skill is refused: its entries may lack what this version reads."""
    if not isinstance(cat, dict) or cat.get("schema_version") != CATALOGUE_SCHEMA_VERSION \
            or not isinstance(cat.get("fields"), list):
        raise StopError("TEK-S010", "metrics.json is not from this version of the skill: run stage 3 again")


def check_schema(schema) -> None:
    def need(cond, what):
        if not cond:
            raise StopError("TEK-S010", f"schema.json: {what}")

    need(isinstance(schema, dict), "not an object")
    need(schema.get("schema_version") == WAREHOUSE_SCHEMA_VERSION, "schema_version")
    need(isinstance(schema.get("datasources"), dict), "datasources")
    for ds in schema["datasources"].values():
        need(isinstance(ds, dict) and isinstance(ds.get("tables"), dict), "tables")
        for table in ds["tables"].values():
            need(isinstance(table, dict) and isinstance(table.get("columns"), dict), "columns")
            need(all(isinstance(k, str) and isinstance(v, str)
                     for k, v in table["columns"].items()), "column types")


SINGLE = ("table", "text", "union")       # what a query reads as one table


def _relations(rel) -> list:
    """The tables, custom SQL queries and unions of a data source, in
    document order."""
    if not rel:
        return []
    if rel.get("type") in SINGLE:
        return [rel]
    return [r for child in rel.get("relations", []) for r in _relations(child)]


def stored(rel) -> list:
    """(key, table or custom SQL query, the union it is in or None): what
    there is to read in the warehouse. The key names it in schema.json."""
    return [(f"{r['name']}/{x.get('name')}", x, r) if r["type"] == "union" else (r.get("name") or "", x, None)
            for r in _relations(rel) for x in (r["relations"] if r["type"] == "union" else [r])]


def pivot_of(ds: dict) -> dict | None:
    """The data source's pivot (columns to rows), when it has one."""
    rel = ds["connection"]["relation"]
    return rel if rel and rel.get("type") == "pivot" else None


def connections(ds: dict) -> dict:
    """A data source's named connections, by name."""
    return {c.get("name"): c for c in ds["connection"]["connections"]}


def _table_path(rel: dict, connection: dict) -> str | None:
    """project.dataset.table for a table relation, as far as the workbook says."""
    parts = [p for part in rel.get("table_parts", []) for p in part.split(".")]
    if not parts:
        return None
    if len(parts) == 1 and connection.get("dataset"):
        parts = [connection["dataset"]] + parts
    if len(parts) == 2 and connection.get("project"):
        parts = [connection["project"]] + parts
    return ".".join(parts)


def schema_needs(inv: dict) -> dict:
    """What schema.json has to describe: every table the workbook reads, and
    the columns it uses. Whoever reads the warehouse works from this list."""
    out = {}
    for ds in inv["datasources"]:
        if not parse._is_bigquery(ds):
            continue
        conns = connections(ds)
        tables = {}
        for key, rel, union in stored(ds["connection"]["relation"]):
            conn = conns.get(rel.get("connection")) or next(iter(conns.values()), {})
            name = (union or rel).get("name")
            columns = sorted({m["remote_name"] for m in ds["metadata"]
                              if m.get("parent_name") == name and m.get("remote_name")
                              and not (union and m["remote_name"] == TABLE_NAME)}
                             | {c["column"] for c in ((pivot_of(ds) or {}).get("pivoted") or [])
                                if c["table"] == name})
            tables[key] = {
                "table": _table_path(rel, conn) if rel["type"] == "table" else None,
                "custom_sql": rel["type"] == "text",
                "billing_project": conn.get("billing_project"),
                "columns": columns,
            } | (_dry_run(rel, inv) if rel["type"] == "text" else {})
        out[ds["name"]] = {"tables": tables}
    return {"schema_version": WAREHOUSE_SCHEMA_VERSION, "datasources": out}


def _dry_run(rel: dict, inv: dict) -> dict:
    """A custom SQL query is not a table, so its columns' types are read by a
    dry run of the query itself: BigQuery returns the result's columns
    without reading any data. Its parameters are filled at their saved
    values, and the query must pass stage 5's check before Claude sends it.
    Otherwise there is no dry run, and the reason says why."""
    from .checks import allowed_datasets, default_values
    from .query import NotCompiled, decode_custom_sql
    from .sqlcheck import Refused, check, fill_blanks
    pars = _blank_names(inv["parameters"])
    saved = {"parameters": [{"name": n, "blank": p.blank, "type": p.kind} for n, p in pars.items()]}
    try:
        sql = fill_blanks(decode_custom_sql(rel.get("sql_raw") or "", pars), default_values(inv, saved))
        check(sql, allowed_datasets(inv))
    except (NotCompiled, Refused) as e:
        return {"dry_run_sql": None, "reason": f"{e.code} {e.detail}".strip()}
    return {"dry_run_sql": sql}


# --------------------------------------------------------------------------
# Resolving the columns of one data source
# --------------------------------------------------------------------------

def _union_left_out(ds: dict, tables: dict) -> dict:
    """Table key -> its columns a union cannot hold: those whose types in
    the union's tables do not go together."""
    made, out = _union_tables(ds, tables), {}
    for key, _rel, union in stored(ds["connection"]["relation"]):
        if union is None or key not in tables:
            continue
        kinds = {c.lower(): bq for c, bq in made[union["name"]]["columns"].items()}
        mixed = sorted(c for c in tables[key]["columns"] if kinds[c.lower()] == MIXED)
        if mixed:
            out[key] = mixed
    return out


def _warehouse_kind(bq_type: str):
    base = re.split(r"[(<]", bq_type.strip().upper(), maxsplit=1)[0].strip()
    return rules.WAREHOUSE_KINDS.get(base)


def _resolve_columns(ds: dict, schema_ds: dict | None) -> dict:
    """Field name -> rules.Column, or the Untranslatable that explains why not."""
    tables = (schema_ds or {}).get("tables", {})
    pivot = pivot_of(ds)
    parts = {key for key, _rel, union in stored(ds["connection"]["relation"]) if union}
    tables = {k: v for k, v in tables.items() if k not in parts} | _union_tables(ds, tables)
    if pivot is not None:
        tables.update(_pivot_table(pivot, tables))
    relation_names = [r.get("name") or "" for r in _relations(ds["connection"]["relation"])]
    several = len(relation_names) > 1
    meta = {m["local_name"]: m for m in ds["metadata"] if m.get("local_name")}
    cmap = {m["column"]: m["source"] for m in ds["column_map"] if m.get("column")}
    declared = {c["name"]: c for c in ds["columns"]}

    names = sorted(set(meta) | {n for n, c in declared.items()
                                if c["formula"] is None and c["datatype"] != "table"})
    out = {}
    for name in names:
        try:
            out[name] = _resolve_one(name, declared.get(name), meta.get(name),
                                     cmap.get(name), tables, several)
        except rules.Untranslatable as e:
            out[name] = e
    return out


MIXED = "columns of different types, turned or put together"
TABLE_NAME = "Table Name"       # a union's own column: the table each row is from
NUMBERS = {"INT64": 0, "INTEGER": 0, "NUMERIC": 1, "BIGNUMERIC": 2, "FLOAT64": 3, "FLOAT": 3}


def _union_tables(ds: dict, tables: dict) -> dict:
    """Each union as a table: the columns of all its tables, by name. A
    column one of them lacks is Null for its rows."""
    out = {}
    for key, _rel, union in stored(ds["connection"]["relation"]):
        if union is None or key not in tables:
            continue
        cols = out.setdefault(union["name"], {"columns": {TABLE_NAME: "STRING"}})["columns"]
        for name, bq in tables[key]["columns"].items():
            name = next((c for c in cols if c.lower() == name.lower()), name)
            kinds = {bq.strip().upper(), cols.get(name, bq).strip().upper()}
            # Different kinds of number together are the widest of them.
            cols[name] = bq if len(kinds) == 1 else max(kinds, key=NUMBERS.get) if kinds <= set(NUMBERS) else MIXED
    return out


def _pivot_table(pivot: dict, tables: dict) -> dict:
    """The two columns a pivot makes, as a table of the pivot's name: the
    names are text; the values take the type of the columns turned, which
    must all have one type, as BigQuery's UNPIVOT needs."""
    kinds = set()
    for c in pivot["pivoted"]:
        bq = ((tables.get(c["table"]) or {}).get("columns") or {}).get(c["column"])
        kinds.add(bq.strip().upper() if bq else None)
    cols = {pivot["names_column"]: "STRING"}
    if len(kinds) == 1 and None not in kinds:
        cols[pivot["values_column"]] = kinds.pop()
    elif None not in kinds:
        cols[pivot["values_column"]] = MIXED
    return {pivot.get("name") or "": {"columns": cols}} if pivot["pivoted"] else {}


def _sorted_by(inv: dict) -> set:
    """(data source, column) of each field a sheet is sorted by."""
    out = set()
    for ws in inv["worksheets"]:
        own = {(i["datasource"], i["name"]): i["column"] for i in ws.get("instances") or []}
        for s in ws.get("sorts") or []:
            ref = parse.field_ref(s["settings"].get("using") or s["settings"].get("measure-to-sort-by"))
            column = own.get((ref["datasource"], ref["name"])) if ref else None
            if column and ref["datasource"] in ws["datasources"]:
                out.add((ref["datasource"], column))
    return out


def _total_of(tr, col_name: str) -> str | None:
    """TOTAL() of an aggregate calculation: the calculation worked out over
    a table calculation's partition, as a percent of total of it needs
    (Tableau's quick "Percent of Total" divides by TOTAL of the field).
    None when TOTAL of it does not translate."""
    ctx = rules.Context()
    try:
        tree = calc.parse("TOTAL([" + col_name.replace("]", "]]") + "])")
        out = tr.expr(tree, ctx)
    except (rules.Untranslatable, calc.FormulaError):
        return None
    if ctx.fixed:
        return None
    return out.text


def _resolve_one(name, declared, meta, mapped, tables, several) -> rules.Column:
    if meta and meta.get("remote_name"):
        table, remote = meta.get("parent_name"), meta["remote_name"]
    elif mapped and len(mapped) >= 2:
        table, remote = mapped[-2], mapped[-1]
    else:
        table, remote = None, name
    if table not in tables:
        # No table named: accept the column only if exactly one table has it.
        holders = [t for t, body in tables.items() if remote in body["columns"]]
        if len(holders) != 1:
            raise rules.Untranslatable("TEK-T004", name)
        table = holders[0]
    bq_type = tables[table]["columns"].get(remote)
    if bq_type == MIXED:
        raise rules.Untranslatable("TEK-T007", name)
    if bq_type is None:
        raise rules.Untranslatable("TEK-T004", name)
    kind = _warehouse_kind(bq_type)
    if kind is None:
        raise rules.Untranslatable("TEK-T006", f"{name}: {bq_type.strip().upper()[:40]}")

    sql = rules.quote_identifier(remote)
    if several:
        sql = f"{rules.quote_identifier(table)}.{sql}"

    # The type Tableau was told to use, when it differs from the warehouse's.
    tableau = (declared or {}).get("datatype") or (meta or {}).get("local_type")
    if tableau in rules.TABLEAU_FITS and kind not in rules.TABLEAU_FITS[tableau]:
        if tableau == "date" and kind in ("datetime", "timestamp"):
            sql, kind = f"DATE({sql})", "date"
        elif tableau == "datetime" and kind == "date":
            sql, kind = f"DATETIME({sql})", "datetime"
        else:
            raise rules.Untranslatable(
                "TEK-T003", f"{name}: {tableau} in Tableau, {bq_type.strip().upper()[:40]} in the warehouse")
    return rules.Column(sql=sql, kind=kind, warehouse_type=bq_type.strip().upper())


def _blank_names(parameters: list) -> dict:
    """A filter blank's name is letters, digits and _, and unique."""
    out, taken = {}, set()
    for par in sorted(parameters, key=lambda p: p["name"]):
        base = re.sub(r"[^a-z0-9_]+", "_", par["name"].lower()).strip("_") or "p"
        if base[0].isdigit():
            base = "p_" + base
        blank, n = base, 2
        while blank in taken:
            blank, n = f"{base}_{n}", n + 1
        taken.add(blank)
        kind = rules.PARAMETER_KINDS.get(par.get("datatype"))
        if kind:
            out[par["name"]] = rules.Parameter(blank=blank, kind=kind)
    return out


# --------------------------------------------------------------------------
# The catalogue
# --------------------------------------------------------------------------

def _formula_hash(formula: str, fields: dict) -> str:
    body = canon.to_json({"formula": formula, "fields": fields, "tool_version": TOOL_VERSION})
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def _filter_columns(ds: dict | None) -> list:
    """The columns that a data source's own filters and extract filters name."""
    if not ds:
        return []
    filters = ds["filters"] + ((ds.get("extract") or {}).get("filters") or [])
    out = []
    for f in filters:
        name = (f.get("field") or {}).get("name")
        if name:
            parts = name.split(":")
            out.append(":".join(parts[1:-1]) if len(parts) >= 3 else name)
    return sorted(set(out))


def build_catalogue(inv: dict, schema: dict) -> dict:
    check_inventory(inv)
    check_schema(schema)

    parameters = _blank_names(inv["parameters"])
    datasources = {ds["name"]: ds for ds in inv["datasources"]}

    # Which fields the migratable worksheets use.
    used: dict = {}
    for ws in inv["worksheets"]:
        if ws["parse_status"] == "ok":
            for f in ws["fields_used"]:
                used.setdefault((f["datasource"], f["column"]), []).append(ws["name"])
            # A data source's own filters apply to every worksheet that uses it.
            for ds_name in ws["datasources"]:
                for col in _filter_columns(datasources.get(ds_name)):
                    used.setdefault((ds_name, col), []).append(ws["name"])

    # What a click may filter, though no sheet shows it. It is on no sheet, so
    # it can stop none: where it does not translate, it is not in the catalogue.
    # Nor does a number a sheet is only sorted by: without it the sheet
    # keeps its own order.
    far = (clicks.far_fields(inv) | _sorted_by(inv)) - set(used)
    used |= {key: [] for key in far}

    translators = {}
    for name, ds in datasources.items():
        if not parse._is_bigquery(ds):
            continue        # a published source's own file is not merged yet
        translators[name] = rules.Translator(
            columns=_resolve_columns(ds, schema["datasources"].get(name)),
            formulas={c["name"]: c["formula"] for c in ds["columns"] if c["formula"] is not None},
            parameters=parameters,
            week_start=ds["date_options"].get("start_of_week"),
        )

    entries, status_of, used_parameters = [], {}, set()
    for (ds_name, col_name), sheets in sorted(used.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        ds = datasources.get(ds_name) or {"columns": []}
        declared = next((c for c in ds["columns"] if c["name"] == col_name), None) or {}
        entry = {
            "id": f"{ds_name}/{col_name}", "datasource": ds_name, "column": col_name,
            "label": declared.get("caption") or col_name,
            "tableau_formula": declared.get("formula"),
            "origin": None, "status": "untranslated", "sql": None, "type": None,
            "aggregate": False, "fixed": [], "parameters": [], "fields": {},
            "functions": [], "uses_clock": False, "row_level": False, "formula_hash": None, "reason": None,
            "total_sql": None,
            "used_in": sorted(set(sheets)),
        }
        tr = translators.get(ds_name)
        ctx = rules.Context()
        try:
            if tr is None:
                raise rules.Untranslatable("TEK-T005", "a published data source, not merged yet")
            if declared.get("datatype") == "table":
                # The table itself. Only its row count is ever used.
                entry.update(origin="table", status="translated", type="table")
            else:
                out = tr.field(col_name, ctx)
                entry.update(
                    origin="rules" if declared.get("formula") is not None else "column",
                    status="translated", sql=out.text, type=out.kind, aggregate=out.agg)
                if out.agg and declared.get("formula") is not None:
                    entry["total_sql"] = _total_of(tr, col_name)
        except rules.Untranslatable as e:
            entry["reason"] = {"code": e.code, "message": CATALOGUE[e.code].message,
                               "action": CATALOGUE[e.code].action, "detail": e.detail}
        if entry["status"] != "translated" and (ds_name, col_name) in far:
            continue
        entry["fixed"] = ctx.fixed
        entry["parameters"] = sorted(ctx.parameters)
        entry["functions"] = sorted(ctx.functions)
        entry["uses_clock"] = ctx.uses_clock
        entry["row_level"] = ctx.row_level
        entry["fields"] = {n: {"column": c.sql, "type": c.warehouse_type}
                           for n, c in sorted(ctx.columns.items())}
        if declared.get("formula") is not None:
            entry["formula_hash"] = _formula_hash(declared["formula"], entry["fields"])
        if entry["status"] != "translated":
            entry.update(sql=None, type=None, aggregate=False, fixed=[], total_sql=None)
        used_parameters |= set(entry["parameters"])
        status_of[(ds_name, col_name)] = entry
        entries.append(entry)

    worksheets = []
    for ws in inv["worksheets"]:
        if ws["parse_status"] != "ok":
            worksheets.append({"name": ws["name"], "status": ws["parse_status"], "reasons": []})
            continue
        reasons = [{"field": e["id"], "code": e["reason"]["code"], "detail": e["reason"]["detail"]}
                   for e in (status_of[(f["datasource"], f["column"])] for f in ws["fields_used"])
                   if e["status"] != "translated"]
        worksheets.append({"name": ws["name"],
                           "status": "untranslated" if reasons else "translated",
                           "reasons": reasons})
        used_parameters |= {p for p in ws["parameters_used"] if p in parameters}

    statuses = [w["status"] for w in worksheets]
    captions = {p["name"]: p.get("caption") for p in inv["parameters"]}
    catalogue = {
        "schema_version": CATALOGUE_SCHEMA_VERSION,
        "tool_version": TOOL_VERSION,
        "source": inv["source"],
        "parameters": [{"name": n, "caption": captions.get(n), "blank": parameters[n].blank,
                        "type": parameters[n].kind} for n in sorted(used_parameters)],
        "fields": entries,
        "unions": {name: out for name, ds in sorted(datasources.items()) if parse._is_bigquery(ds)
                   and (out := _union_left_out(ds, (schema["datasources"].get(name) or {}).get("tables", {})))},
        "worksheets": worksheets,
        "summary": {
            "fields": {"total": len(entries),
                       "translated": sum(1 for e in entries if e["status"] == "translated"),
                       "untranslated": sum(1 for e in entries if e["status"] != "translated")},
            "worksheets": {k: statuses.count(k) for k in
                           ("translated", "untranslated", "flagged", "empty")} | {"total": len(worksheets)},
        },
    }
    validate_catalogue(catalogue, inv)
    return catalogue


def validate_catalogue(cat: dict, inv: dict) -> None:
    def need(cond, what):
        if not cond:
            raise BugError("TEK-B002", f"metrics.json: {what}")

    w = cat["summary"]["worksheets"]
    need(w["total"] == len(inv["worksheets"]) == len(cat["worksheets"]), "worksheet count")
    need(w["translated"] + w["untranslated"] + w["flagged"] + w["empty"] == w["total"],
         "worksheet outcomes do not add up")
    need({x["name"] for x in cat["worksheets"]} == {x["name"] for x in inv["worksheets"]},
         "a worksheet was lost")
    for e in cat["fields"]:
        if e["status"] == "translated":
            need(e["reason"] is None and (e["sql"] or e["origin"] == "table"), f"{e['id']}: no SQL")
            need(e["origin"] in ("rules", "column", "table"), f"{e['id']}: origin")
        else:
            need(e["sql"] is None and e["reason"] and e["reason"]["code"] in CATALOGUE,
                 f"{e['id']}: no reason")
    for x in cat["worksheets"]:
        need((x["status"] == "untranslated") == bool(x["reasons"]), f"{x['name']}: reasons")
