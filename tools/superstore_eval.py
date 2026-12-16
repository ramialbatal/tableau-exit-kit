#!/usr/bin/env python3
"""Run the skill on workbooks other people built on Tableau's Superstore
sample, as if their data had moved to BigQuery: the real Superstore data in
the sandbox's `superstore` dataset (orders, returns, people; tools/sandbox.sql
says how it is loaded).

Each workbook's Excel or CSV connection is pointed at those tables, the way a
company would repoint it in Tableau (Data > Replace Data Source) before
moving: a table goes to the Superstore table holding most of its columns,
and its column names become the BigQuery ones ("Order ID" -> Order_ID). A
table that matches none keeps its connection and is refused like any
other source not on BigQuery.

Usage: superstore_eval.py OUT_DIR FILES...
Writes OUT_DIR/summary.json (sheets compiled, refusal reasons) and
OUT_DIR/queries.json (each compiled sheet's SQL, to run on BigQuery).

       superstore_eval.py compare CSV_DIR EXPORT_DIR FILE
Compares one workbook's sheets, run on the Superstore CSV files (DuckDB,
the BigQuery SQL turned into DuckDB's), with Tableau's View Data downloads.
"""
import collections
import html
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skill" / "scripts"))
from exitkit import catalogue, checks, loader, parse, query  # noqa: E402
from exitkit.errors import StopError  # noqa: E402

PROJECT, DATASET = "tableau-exit-kit", "superstore"
# The sandbox tables, as INFORMATION_SCHEMA gives them.
TABLES = {
    "orders": {"Row_ID": "INT64", "Order_ID": "STRING", "Order_Date": "DATE", "Ship_Date": "DATE",
               "Ship_Mode": "STRING", "Customer_ID": "STRING", "Customer_Name": "STRING",
               "Segment": "STRING", "Country_Region": "STRING", "City": "STRING",
               "State_Province": "STRING", "Postal_Code": "STRING", "Region": "STRING",
               "Product_ID": "STRING", "Category": "STRING", "Sub_Category": "STRING",
               "Product_Name": "STRING", "Sales": "FLOAT64", "Quantity": "INT64",
               "Discount": "FLOAT64", "Profit": "FLOAT64", "Country": "STRING", "State": "STRING"},
    "returns": {"Order_ID": "STRING", "Returned": "STRING"},
    "people": {"Regional_Manager": "STRING", "Region": "STRING", "Person": "STRING"},
}
IGNORE = {"TEK-F010", "TEK-F011"}     # a source left off BigQuery, a missing published source


def read_text(path: Path) -> str:
    """The workbook's XML, from a .twb or the .twb inside a .twbx."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".twb"))
            return z.read(name).decode("utf-8")
    return path.read_bytes().decode("utf-8-sig")


def load_text(text: str):
    with tempfile.NamedTemporaryFile("w", suffix=".twb", encoding="utf-8", delete=False) as t:
        t.write(text)
    try:
        return loader.load(Path(t.name))
    finally:
        Path(t.name).unlink()


def snake(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


def table_for(columns: set) -> str | None:
    """The Superstore table holding at least four fifths of these columns."""
    best = None
    for t, cols in TABLES.items():
        share = len({snake(c) for c in columns} & set(cols)) / max(1, len(columns))
        if share >= 0.8 and (best is None or share > best[1]):
            best = (t, share)
    return best and best[0]


def tables(rel: dict):
    if rel.get("type") == "table":
        yield rel
    for r in rel.get("relations") or []:
        yield from tables(r)


def repoint(text: str) -> tuple[str, int]:
    """The workbook's XML with its Superstore tables on BigQuery, and how
    many tables moved."""
    inv = parse.build_inventory(load_text(text))
    moved, conns = 0, set()
    for ds in inv["datasources"]:
        rel = ds["connection"]["relation"]
        if not rel:
            continue
        for r in tables(rel):
            cols = {m["remote_name"] for m in ds["metadata"] if m.get("parent_name") == r["name"]}
            t = table_for(cols)
            if not t or not r.get("connection"):
                continue
            moved += 1
            conns.add(r["connection"])
            q = re.escape(html.escape(r["table"], quote=True).replace("&#x27;", "&apos;"))
            text = re.sub(rf"(<[^ >]*relation [^>]*name='{re.escape(r['name'])}'[^>]*table=')" + q + "'",
                          rf"\g<1>[{PROJECT}.{DATASET}].[{t}]'", text)
            for c in cols:
                if snake(c) in TABLES[t]:
                    e = re.escape(html.escape(c, quote=False))
                    text = re.sub(rf"\[{re.escape(r['name'])}\]\.\[{e}\]", f"[{r['name']}].[{snake(c)}]", text)
                    text = re.sub(rf"(<remote-name>){e}(</remote-name>\s*<remote-type>[^<]*</remote-type>\s*"
                                  rf"<local-name>[^<]*</local-name>\s*<parent-name>\[{re.escape(r['name'])}\])",
                                  rf"\g<1>{snake(c)}\g<2>", text)
    for name in conns:
        text = re.sub(rf"(<named-connection [^>]*name='{re.escape(name)}'[^>]*>\s*)<connection [^>]*/>",
                      rf"\g<1><connection CATALOG='{PROJECT}' EXECCATALOG='{PROJECT}' authentication='oauth' "
                      rf"class='bigquery' connection-dialect='google-sql' project='{PROJECT}' "
                      rf"schema='{DATASET}' server-oauth='' username='' />", text)
    return text, moved


def schema(inv: dict) -> dict:
    out = {"schema_version": 1, "datasources": {}}
    needs = catalogue.schema_needs(inv)
    # A relation's name -> the sandbox table it now reads.
    where = {}
    for ds in inv["datasources"]:
        for r in tables(ds["connection"]["relation"] or {}):
            where[(ds["name"], r["name"])] = r["table_parts"][-1]
    for ds_name, body in needs["datasources"].items():
        tabs = {}
        for t, need in body["tables"].items():
            real = TABLES.get(where.get((ds_name, t), "")) or {}
            tabs[t] = {"columns": {c: real[c] for c in need["columns"] if c in real}}
        out["datasources"][ds_name] = {"tables": tabs}
    return out


def main(out: Path, files: list) -> None:
    out.mkdir(parents=True, exist_ok=True)
    stats, reasons, details, queries = collections.Counter(), collections.Counter(), {}, {}
    per_book = []
    for f in files:
        try:
            text, moved = repoint(read_text(Path(f)))
            if not moved:
                stats["no Superstore table"] += 1
                continue
            inv = parse.build_inventory(load_text(text))
            for w in inv["worksheets"]:
                w["blocking"] = [b for b in w["blocking"] if b not in IGNORE]
                if w["parse_status"] == "flagged" and not w["blocking"]:
                    w["parse_status"] = "ok"
            cat = catalogue.build_catalogue(inv, schema(inv))
            q = query.build_queries(inv, cat)
            plan = {w["name"]: w for w in checks.plan(inv, cat, q, PROJECT)["worksheets"]}
        except StopError as e:
            stats["stopped " + e.code] += 1
            continue
        except Exception as e:  # noqa: BLE001 - counted, and shown below
            stats["crash " + type(e).__name__] += 1
            details.setdefault("crash " + type(e).__name__, []).append(f"{Path(f).name}: {e}"[:300])
            continue
        empty = {w["name"] for w in inv["worksheets"] if w["parse_status"] == "empty"}
        ok = total = 0
        for w in q["worksheets"]:
            if w["name"] in empty:
                continue
            total += 1
            if w["status"] == "compiled":
                ok += 1
                queries[f"{Path(f).name}/{w['name']}"] = plan[w["name"]]["run_sql"]
            elif w.get("reason") or w["status"] == "skipped":
                # Skipped: a field it needs did not translate (most often a
                # column this Superstore has not, such as Global Superstore's
                # Market), or stage 2 flagged the sheet.
                code = (w["reason"] or {}).get("code") or next(
                    iter([b for w2 in inv["worksheets"] if w2["name"] == w["name"] for b in w2["blocking"]]),
                    "field not translated")
                reasons[code] += 1
                details.setdefault(code, []).append(f"{Path(f).name}/{w['name']}: "
                                                   f"{str((w['reason'] or {}).get('detail', ''))[:160]}")
        stats["compiled"] += ok
        stats["sheets"] += total
        per_book.append((Path(f).name, ok, total))
    summary = {"workbooks": len(per_book), "sheets": stats["sheets"], "compiled": stats["compiled"],
               "share": round(stats["compiled"] / max(1, stats["sheets"]), 3),
               "whole_workbooks": sum(1 for _, ok, t in per_book if t and ok == t),
               "other": {k: v for k, v in stats.items() if k not in ("compiled", "sheets")},
               "not_compiled_by": dict(reasons.most_common()),
               "examples": {k: v[:6] for k, v in details.items()}}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "queries.json").write_text(json.dumps(queries, indent=1))
    print(json.dumps({k: summary[k] for k in summary if k != "examples"}, indent=1))


def compare(csv_dir: Path, exports: Path, f: Path) -> dict:
    """Sheet -> parity outcome, for each export of this workbook's sheets."""
    import duckdb
    sys.path.insert(0, str(ROOT / "tools"))
    import truth
    from exitkit import parity
    con = duckdb.connect()
    con.execute("CREATE SCHEMA superstore")
    for t in TABLES:
        con.execute(f"CREATE TABLE superstore.{t} AS SELECT * FROM read_csv_auto(?, header=true, all_varchar=false)",
                    [str(csv_dir / f"{t}.csv")])
    con.execute("ALTER TABLE superstore.orders ALTER Postal_Code TYPE VARCHAR")
    text, _ = repoint(read_text(f))
    inv = parse.build_inventory(load_text(text))
    cat = catalogue.build_catalogue(inv, schema(inv))
    q = query.build_queries(inv, cat)
    plan = {w["name"]: w for w in checks.plan(inv, cat, q, PROJECT)["worksheets"]}
    out = {}
    for w in q["worksheets"]:
        # Tableau names the download after the sheet; a "/" in the name
        # leaves only what follows it (macOS).
        names = (w["name"], w["name"].rsplit("/", 1)[-1])
        e = next((exports / f"{n}{end}" for n in names for end in ("_Summary.csv", ".csv")
                  if (exports / f"{n}{end}").exists()), exports / "-")
        if w["status"] != "compiled" or not e.exists():
            continue
        cols = [{"name": c["alias"], "label": c["label"], "role": c["role"], "type": c["type"]}
                for c in w["columns"]]
        ans = truth.run(con, plan[w["name"]]["run_sql"])
        out[w["name"]] = parity.check(cols, ans, {"kind": "export", "text": parity.decode(e.read_bytes())})
    return out


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        for name, res in compare(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])).items():
            print(f"{res['outcome']:22} {name}  {res.get('mismatches', '') or res.get('detail', '')}"[:400])
    else:
        main(Path(sys.argv[1]), sys.argv[2:])
