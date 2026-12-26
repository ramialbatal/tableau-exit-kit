"""The answers the Tableau session is compared with (truth/answers.json)
are what the code gives now. A change to the code that changes one of them
fails here: either a bug, or the answers must be made again on purpose
(python tools/truth.py answers), and the session told."""

import json
import sys

import pytest

from conftest import ROOT

pytest.importorskip("sqlglot")
pytest.importorskip("duckdb")
sys.path.insert(0, str(ROOT / "tools"))

import truth  # noqa: E402

DATED = {"F3 Last year by month"}       # uses today's date


def test_stored_answers_are_the_code_s_answers():
    stored = json.loads((ROOT / "truth" / "answers.json").read_text())
    now, _ = truth.our_answers()
    for wb, sheets in stored.items():
        assert sorted(now[wb]) == sorted(sheets), wb
        for name, s in sheets.items():
            if name not in DATED:
                assert now[wb][name] == s, f"{wb}: {name}"


# Tableau's own numbers, exported in the session of 15 December 2026.
SESSION = ROOT / "truth" / "tableau-2026-12-15"
# P1: View Data lists every page, and ours is the page the sheet was saved
# on; it was checked by hand. F3 depends on today's date.
BY_HAND = {"P1 Pages", "F3 Last year by month"}


def test_every_migrated_sheet_matches_tableau():
    from exitkit import parity
    stored = json.loads((ROOT / "truth" / "answers.json").read_text())
    ours = {n: s for sheets in stored.values() for n, s in sheets.items()}
    seen = set()
    for f in sorted(SESSION.glob("*.csv")):
        name = truth.sheet_of(f)
        if name not in ours or name in BY_HAND:
            continue
        seen.add(name)
        got = parity.check(ours[name]["columns"], ours[name]["answer"],
                           {"kind": "export", "text": parity.decode(f.read_bytes())})
        assert got["outcome"] in ("verified", "matches_as_displayed"), (name, got)
    assert len(seen) >= 37


def test_titles_are_tableau_s():
    """Tableau is the reference for words too: "Sales", never "Sum of
    Sales"; "Avg. Per Customer"; "% of Total Sales"."""
    import csv
    import io

    from exitkit import parity
    stored = json.loads((ROOT / "truth" / "answers.json").read_text())
    ours = {n: s for sheets in stored.values() for n, s in sheets.items()}
    # Exports with columns ours has not: a page, a hidden measure, a map's
    # coordinates, measures as rows, pills taken off for the export.
    other = {"P1 Pages", "M1 Measure Names filter", "M1 Cities", "M2 Ambiguous cities, no state",
             "M3 Ambiguous cities with their state", "MV1 Measure Values of All",
             "F1 Text functions", "F2 Functions with known answers"}
    seen = 0
    for f in sorted(SESSION.glob("*.csv")) + sorted(SESSION_2.glob("*.csv")):
        name = truth.sheet_of(f)
        if name not in ours or name in other:
            continue
        text = parity.decode(f.read_bytes())
        head = next(csv.reader(io.StringIO(text), delimiter="\t" if "\t" in text.split("\n")[0] else ","))
        assert sorted(c["label"] for c in ours[name]["columns"]) == sorted(head), name
        seen += 1
    assert seen >= 45


# The session of 16 December 2026 (truth/README.md), on truth-5.twb, and
# Tableau's own save of it after the session's changes, truth-5-saved.twb.
SESSION_2 = ROOT / "truth" / "tableau-2026-12-16"
# F1, F2: the pills Tableau cannot send to BigQuery were taken off before the
# export, so its columns are fewer (the rest checked by hand). P1, P2: the
# exports are of the sums, before "Percentage of" was set by hand; see the
# saved workbook's test below. MV1: Tableau lists every measure of the data
# source, not the two truth-5.twb names; see the saved workbook's test. G1
# was made by hand in Tableau: only the saved workbook has it.
BY_HAND_2 = {"F1 Text functions", "F2 Functions with known answers", "P1 Percentage of column",
             "P2 Percentage of row", "MV1 Measure Values of All", "G1 Region group"}


def test_session_2_matches_tableau():
    from exitkit import parity
    ours = json.loads((ROOT / "truth" / "answers.json").read_text())["truth-5.twb"]
    seen = set()
    for f in sorted(SESSION_2.glob("*.csv")):
        name = truth.sheet_of(f)
        if name in BY_HAND_2:
            continue
        assert name in ours, name
        seen.add(name)
        got = parity.check(ours[name]["columns"], ours[name]["answer"],
                           {"kind": "export", "text": parity.decode(f.read_bytes())})
        assert got["outcome"] in ("verified", "matches_as_displayed"), (name, got)
    assert len(seen) >= 16


def _saved_answers() -> dict:
    """Each migrated sheet of Tableau's own save: (columns, answer)."""
    from exitkit import catalogue, checks, loader, parse, query
    inv = parse.build_inventory(loader.load(SESSION_2 / "truth-5-saved.twb"))
    cat = catalogue.build_catalogue(inv, truth.schema_for(catalogue.schema_needs(inv)))
    q = query.build_queries(inv, cat)
    run_sql = {w["name"]: w["run_sql"] for w in checks.plan(inv, cat, q, truth.PROJECT)["worksheets"]}
    con = truth.sandbox()
    out = {}
    for w in q["worksheets"]:
        if w["status"] == "compiled" and w["name"] in ("MV1 Measure Values of All", "Sheet 22", "Sheet 23",
                                                       "P1 Percentage of column", "P2 Percentage of row"):
            cols = [{"name": c["alias"], "label": c["label"], "role": c["role"], "type": c["type"]}
                    for c in w["columns"]]
            out[w["name"]] = (cols, truth.run(con, run_sql[w["name"]]))
    return out


def test_tableau_s_own_save_matches_tableau():
    """What Tableau writes when it saves: every measure under Measure Values,
    a group made by hand, Aggregate Measures off, Percentage of."""
    from exitkit import parity
    got = _saved_answers()
    # The sheet -> the export of it (Sheet 22 is A1 rebuilt on a new connection,
    # Sheet 23 the group made by hand).
    for sheet, export in (("MV1 Measure Values of All", "MV1 Measure Values of All_Summary.csv"),
                          ("Sheet 22", "A1 One mark per row.csv"), ("Sheet 23", "G1 Region group.csv")):
        cols, ans = got[sheet]
        res = parity.check(cols, ans, {"kind": "export",
                                       "text": parity.decode((SESSION_2 / export).read_bytes())})
        assert res["outcome"] == "verified", (sheet, res)
    # Percentage of, as Tableau showed them (rounded to two places).
    want = {"P1 Percentage of column": {("A", None): 12.28, ("A", "East"): 25.93, ("A", "West"): 95.24,
                                        ("B", None): 87.72, ("B", "East"): 74.07, ("B", "West"): 4.76},
            "P2 Percentage of row": {("A", None): 6.14, ("A", "East"): 6.14, ("A", "West"): 87.72,
                                     ("A", 'O\'Neil, "x"'): 0.0,
                                     ("B", None): 66.67, ("B", "East"): 26.67, ("B", "West"): 6.67}}
    for sheet, cells in want.items():
        _, rows = parity.read_answer(got[sheet][1])
        shown = {(r[0], r[1]): round(float(r[2]) * 100, 2) for r in rows if r[2] is not None}
        for k, v in cells.items():
            assert shown[k] == v, (sheet, k)


def test_cities_are_placed_as_tableau_placed_them():
    """Country/Region set to the United States. A city Tableau gave a
    latitude is the one we place; one it left out, we leave out."""
    from exitkit import geo, parity
    us = geo.load("us_state")["aliases"]
    checked = 0
    for name in ("M1 Cities", "M2 Ambiguous cities, no state", "M3 Ambiguous cities with their state"):
        header, rows = parity.read_export(parity.decode((SESSION_2 / f"{name}_Summary.csv").read_bytes()))
        lat = header.index("Latitude (generated)")
        st = header.index("State") if "State" in header else None
        for r in rows:
            state = us.get(geo.normalize(r[st])) if st is not None else None
            placed = geo.city(r[0], "USA", state) is not None
            assert placed == bool(r[lat]), (name, r)
            checked += 1
    assert checked == 45
