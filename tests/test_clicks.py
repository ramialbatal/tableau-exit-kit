"""Click to filter (clicks.py): what a workbook's actions say, the queries
they change, run on rows, and real clicks in a browser."""

import json
import re
import subprocess

import duckdb
import pytest
import sqlglot

from exitkit import build, catalogue, checks, clicks, loader, parse, query, sqlcheck

from test_charts import pane, spec
from test_drawing import NODE, READY
from test_query import COLUMNS, INSTANCES, NS, ONE_TABLE, ORDERS_SCHEMA, run

SHEET = """<worksheet name='{name}'><table><view><datasources><datasource name='{ds}'/></datasources>
  <datasource-dependencies datasource='{ds}'>{instances}</datasource-dependencies>{extra}
  <aggregation value='true'/></view><panes><pane><mark class='Automatic'/></pane></panes>
  <rows>{rows}</rows><cols>[{ds}].[sum:sales:qk]</cols></table></worksheet>"""
SOURCE = """<datasource name='{ds}' inline='true'><connection class='federated'><named-connections><named-connection name='bq'>
    <connection class='bigquery' CATALOG='p' schema='s' connection-dialect='google-sql'/></named-connection></named-connections>
    {relation}</connection>{columns}</datasource>"""
ALL = "<param name='special-fields' value='all'/>"


def action(params=ALL, *, sheet="Regions", link="", auto="true", kind="tsc:tsl-filter", target="Board"):
    return (f"<action caption='Filter' name='[Action1]'><activation auto-clear='{auto}' type='on-select'/>"
            f"<source dashboard='Board' type='sheet'{sheet and f' worksheet={sheet!r}'}/>{link}"
            f"<command command='{kind}'>{params}<param name='target' value='{target}'/></command></action>")


def book(tmp_path, actions, *, second="ds", extra="", lacks=""):
    """Sales by region, and by category, on one dashboard."""
    sources = "".join(SOURCE.format(ds=d, relation=ONE_TABLE, columns=COLUMNS.replace(f"name='[{lacks}]'", "name='[gone]'") if d != "ds" and lacks else COLUMNS)
                      for d in sorted({"ds", second}))
    sheets = SHEET.format(name="Regions", ds="ds", instances=INSTANCES, rows="[ds].[none:region:nk]", extra="") + \
        SHEET.format(name="Categories", ds=second, instances=INSTANCES, rows=f"[{second}].[none:category:nk]", extra=extra)
    zones = "".join(f"<zone name='{n}' id='{i}' x='0' y='{i}000' w='9' h='9'/>" for i, n in enumerate(("Regions", "Categories"), 1))
    path = tmp_path / "w.twb"
    path.write_text(f"<workbook {NS} version='18.1'><datasources>{sources}</datasources><worksheets>{sheets}</worksheets>"
                    f"<dashboards><dashboard name='Board'><zones>{zones}</zones></dashboard></dashboards>"
                    f"<actions>{actions}</actions></workbook>", encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    tables = {d: {"tables": {"orders": {"columns": {k: v for k, v in ORDERS_SCHEMA.items() if d == "ds" or k != lacks}}}}
              for d in ("ds", second)}
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": tables})
    return inv, cat, query.build_queries(inv, cat)


def sql_of(q, name, **chosen):
    return sqlcheck.fill_blanks(next(w["sql"] for w in q["worksheets"] if w["name"] == name), chosen)


def hexed(text):
    return "=" + text.encode().hex()


@pytest.mark.parametrize("second", ["ds", "other"])
def test_a_click_keeps_the_rows_of_the_mark(tmp_path, second):
    inv, cat, q = book(tmp_path, action(), second=second)
    (c,) = q["clicks"]
    blank = c["fields"][0]["blank"]
    assert (c["sheet"], c["targets"], c["lost"]) == ("Regions", ["Categories"], [])
    assert "{{" not in next(w["sql"] for w in q["worksheets"] if w["name"] == "Regions")     # never its own filter
    assert run(sql_of(q, "Categories", **{blank: ""})) == [("A", 114.0), ("B", 75.0)]
    assert run(sql_of(q, "Categories", **{blank: hexed("East")})) == [("A", 7.0), ("B", 20.0)]
    assert run(sql_of(q, "Categories", **{blank: "null"})) == [("A", 7.0), ("B", 50.0)]
    assert run(sql_of(q, "Categories", **{blank: hexed("O'Neil, \"x\"")})) == [("A", 0.0)]
    assert checks.control_defaults(q) == {blank: ""}
    assert not [f for f in inv["flags"] if f["code"] == "TEK-N008"]


def test_a_chart_whose_data_lacks_the_field_stays_as_it_is_and_says_so(tmp_path):
    _inv, _cat, q = book(tmp_path, action(), second="other", lacks="region")
    assert (q["clicks"][0]["targets"], q["clicks"][0]["lost"], q["clicks"][0]["fields"]) == ([], ["Categories"], [])
    assert run(sql_of(q, "Categories")) == [("A", 114.0), ("B", 75.0)]
    assert clicks.notes(q, "Categories", "Board") == ["In Tableau a click on “Regions” filters this chart. Here it does not."]
    assert clicks.picks(q, "Board", "Regions", {}) is None


@pytest.mark.parametrize("params, link, want", [
    ("<param name='exclude' value='Regions,Other\\, too'/>", "tsl:Board?%5Bds%5D.%5Bregion%5D~s0=<[ds].[region]~na>",
     {"without": ["Regions", "Other, too"], "links": [{"to": "region", "from": "region"}], "clear": "all"}),
    ("<param name='on-empty' value='none'/>" + ALL, "", {"links": None, "clear": "none"}),
])
def test_an_action_is_read(tmp_path, params, link, want):
    link = link and f"<link caption='x' expression='{link.replace('<', '&lt;').replace('>', '&gt;')}'/>"
    inv, _cat, q = book(tmp_path, action(params, link=link))
    assert {k: inv["actions"][0][k] for k in want} == want
    assert q["clicks"][0]["targets"] == ["Categories"]
    if want["clear"] == "none":
        assert clicks.notes(q, "Categories", "Board") == ["In Tableau this chart is empty until something is chosen in “Regions”."]


def test_every_sheet_filters_the_others(tmp_path):
    _inv, _cat, q = book(tmp_path, action(sheet=""))
    assert [(c["sheet"], c["targets"]) for c in q["clicks"]] == [("Categories", ["Regions"]), ("Regions", ["Categories"])]


def test_other_actions_are_named_and_left_out(tmp_path):
    inv, _cat, q = book(tmp_path, action(kind="tsc:other") + "<nav-action caption='x' name='[A2]'/>")
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-N008"] == ["go to a sheet (1), open a web page (1)"]
    assert "clicks" not in q and "actions" not in inv


def brush(fields="<param name='field-captions' value='region'/>", on="on-select", **more):
    return action(fields, kind="tsc:brush", **more).replace("on-select", on)


CARDS = {("Board", "Regions"): "c1", ("Board", "Categories"): "c2"}


@pytest.mark.parametrize("act, want", [
    # The other sheet does not have the field: only the sheet itself.
    (brush(), {"c1": {"select": {"c1": [["region", "region"]]}}}),
    (brush(on="on-hover", sheet=""), {"c1": {"hover": {"c1": [["region", "region"]]}}}),
    (brush(ALL, sheet=""), {"c1": {"select": {"c1": [["region", "region"]]}}, "c2": {"select": {"c2": [["category", "category"]]}}}),
    (brush("<param name='exclude' value='Regions'/>" + ALL), {}),
    (brush("<param name='special-fields' value='date-time'/>"), {}),
])
def test_a_highlight_is_only_between_sheets_with_the_field(tmp_path, act, want):
    inv, _cat, q = book(tmp_path, act)
    assert clicks.lights(inv, q, CARDS) == want
    assert "clicks" not in q and not [f for f in inv["flags"] if f["code"] == "TEK-N008"]


def test_a_highlight_goes_by_the_name_a_field_has():
    """By caption and part of the date, whatever the data source calls it."""
    col = lambda field, alias, type_="string", role="dimension": {"field": field, "alias": alias, "type": type_, "role": role}
    inv = {"datasources": [{"columns": [{"name": "r1", "caption": "Region"}, {"name": "d", "caption": "Order Date"}]}],
           "dashboards": [], "highlights": []}
    q = {"worksheets": [{"name": n, "status": "compiled", "columns": c} for n, c in (
        ("A", [col("none:r1:nk", "r1"), col("tmn:d:qk", "m", "date"), col("sum:x:qk", "x", role="measure"), col("sum:y:qk", "y", role="measure")]),
        ("B", [col("none:Region:nk", "region"), col("mn:d:ok", "month", "integer"), col("yr:d:ok", "year", "integer")]))]}
    one = {"dashboard": None, "sheet": "A", "target": "B", "except": [], "without": [], "on": "hover", "fields": None}
    cards = {(None, "A"): "c1", (None, "B"): "c2"}
    assert clicks.lights(inv | {"highlights": [one]}, q, cards) == {"c1": {"hover": {"c2": [["r1", "region"], ["m", "month"]]}}}
    assert clicks.lights(inv | {"highlights": [one | {"dates": True}]}, q, cards) == {"c1": {"hover": {"c2": [["m", "month"]]}}}
    itself = one | {"target": "A", "fields": ["Measure Names", "MONTH(Order Date)"]}
    assert clicks.lights(inv | {"highlights": [itself]}, q, cards) == {"c1": {"hover": {"c1": [["m", "m"], ["tek:name", "tek:name"]]}}}


def test_a_choice_saved_in_the_workbook_is_said(tmp_path):
    group = "<filter class='categorical' column='[ds].[Action (region)]'><groupfilter function='{}' level='[region]' {} user:ui-action-filter='[Action1]'/></filter>"
    for how, member, notes in (("level-members", "", []), ("member", "member='&quot;East&quot;'", ["TEK-N010"])):
        inv, _cat, _q = book(tmp_path, action(), extra=group.format(how, member))
        assert next(w for w in inv["worksheets"] if w["name"] == "Categories")["notes"] == notes


def test_the_page_has_a_rule_for_each_blank_and_no_control(tmp_path):
    inv, cat, q = book(tmp_path, action())
    ck = {"controls": {}, "worksheets": [{"name": w["name"], "status": "passed", "billing_project": "p", "bytes": 1,
                                          "run_sql": w["sql"], "columns": []} for w in q["worksheets"]]}
    plan = build.build(inv, q, ck, cat=cat)
    blank = q["clicks"][0]["fields"][0]["blank"]
    rules = [d["source"].get("rules") for p, d in plan["documents"].items() if p.startswith("datasets/")]
    assert {blank: {"pattern": clicks.PATTERNS["text"], "description": "What a click on another chart chose, or nothing"}} in rules
    assert plan["documents"]["dash/params"] == {blank: ""} and plan["filters"] == []
    page = plan["documents"]["files/index.html"]["text"]
    assert "&quot;lights&quot;" not in page
    assert 'class="tek-filters"' not in page and page.count("&quot;picks&quot;") == 1


def test_sheets_that_share_a_filter_have_one_blank_and_a_sheet_left_out_says_why(tmp_path):
    one = "<filter class='categorical' column='[ds].[none:region:nk]' filter-group='2'><groupfilter function='level-members' level='[none:region:nk]'/></filter>"
    inv, cat, _q = book(tmp_path, "", extra=one)
    sheets = {w["name"]: w for w in inv["worksheets"]}
    sheets["Regions"]["filters"] = json.loads(json.dumps(sheets["Categories"]["filters"]))
    inv["dashboards"][0]["zones"].append({"type": "filter", "name": "Regions", "mode": "checkdropdown",
                                          "field": sheets["Categories"]["filters"][0]["field"]})
    q = query.build_queries(inv, cat)
    first, second = ([c["blank"] for c in w["controls"]] for w in q["worksheets"])
    assert first == second and len(first) == 1
    next(w for w in cat["worksheets"] if w["name"] == "Regions").update(
        status="untranslated", reasons=[{"field": "x", "code": "TEK-T001", "detail": "MEDIAN"}])
    left = next(w for w in query.build_queries(inv, cat)["worksheets"] if w["name"] == "Regions")
    assert (left["status"], left["reason"]["code"]) == ("skipped", "TEK-T001")
    assert "TEK-T001: MEDIAN" in build._placeholder("Regions", left["reason"])


@pytest.mark.parametrize("kind, sql_type, values, sent, kept", [
    ("integer", "BIGINT", [5, -5, None], "-5", [-5]),
    ("real", "DOUBLE", [0.1, 0.30000000000000004, 0.3], "0.30000000000000004", [0.30000000000000004]),
    ("boolean", "BOOLEAN", [True, False, None], "false", [False]),
    ("string", "VARCHAR", ["", "é ☃", None], "=", [""]),
    ("string", "VARCHAR", ["", "é ☃", None], hexed("é ☃"), ["é ☃"]),
    ("string", "VARCHAR", ["null", None], "null", [None]),
])
def test_each_kind_of_value_finds_its_own_rows(kind, sql_type, values, sent, kept):
    assert re.fullmatch(clicks.PATTERNS[clicks.KINDS[kind]], sent)
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t (x {sql_type})")
    con.executemany("INSERT INTO t VALUES (?)", [[v] for v in values])
    sql = sqlcheck.fill_blanks("SELECT `x` FROM t WHERE " + clicks.condition("`x`", kind, "b"), {"b": sent})
    assert [r[0] for r in con.execute(sqlglot.transpile(sql, read="bigquery", write="duckdb")[0].replace(
        'CAST("x" AS BLOB)', 'ENCODE("x")')).fetchall()] == kept


@pytest.mark.parametrize("bad", ["'", "=zz", "=6", "a", "=61'", "2024-01-01' OR 1=1"])
def test_no_rule_lets_in_more_than_a_value(bad):
    assert not any(re.fullmatch(p, bad) for p in clicks.PATTERNS.values())


# --- in a browser -----------------------------------------------------------------

CLICK = r"""
const { chromium } = require('playwright'), fs = require('fs');
(async () => {
  const [d3, charts, cases] = [fs.readFileSync(require.resolve('d3').replace(/(src|dist).[^/\\]*$/, 'dist/d3.min.js'), 'utf8'), ...JSON.parse(fs.readFileSync(0, 'utf8'))];
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const out = {};
  for (const [name, { spec, rows, steps, more = [] }] of Object.entries(cases)) {
    // A page of its own: a new document in an old page is not told that the mouse leaves.
    const p = await b.newPage({ viewport: { width: 700, height: 700 } }), wrong = [];
    p.on('pageerror', (e) => wrong.push(e.message));
    const all = [[spec, rows], ...more], data = Object.fromEntries(all.map(([s, r]) => [s.source, r]));
    const at = spec.kind === 'table' ? '<table><tbody id="c" data-draw="c"></tbody></table>' : '<div id="c" data-draw="c" style="width:600px"></div>' + more.map((_, i) => `<div id="d${i}" data-draw="d${i}" style="width:600px"></div>`).join('');
    await p.setContent(`<body style="margin:0;background:#fff">${at}`);
    await p.evaluate((all) => all.forEach((s, i) => { document.getElementById(i ? 'd' + (i - 1) : 'c').dataset.chart = JSON.stringify(s); }), all.map(([s]) => s));
    await p.addScriptTag({ content: d3 });
    // The page's own helper: a new choice draws every chart again.
    await p.addScriptTag({ content: `(() => { let now = {}; const all = []; const go = ([n, f]) => { const e = document.querySelector('[data-draw="' + n + '"]'); if (e) f(e); };
      window.dash = { params: () => now, setParams: (x) => { now = { ...now, ...x }; all.forEach(go); }, data: (k) => ({ status: 'ok', data: (${JSON.stringify(data)})[k] }), draw: (n, f) => { all.push([n, f]); go([n, f]); } }; })();` });
    await p.addScriptTag({ content: charts });
    const got = [];
    for (const [how, what] of steps) {
      if (how === 'key') { await p.locator('svg.tek-plot').focus(); for (const k of what) await p.keyboard.press(k); }
      else if (how === 'nothing') { const q = await p.locator('svg.tek-plot').first().boundingBox(); await p.mouse.click(q.x + q.width - 2, q.y + 2); }
      else if (how === 'over' && !what) await p.mouse.move(690, 5);
      else if (how === 'over') await p.locator(what).first().hover();
      else await p.evaluate(([css, text]) => {
        const e = [...document.querySelectorAll(css)].filter((x) => text === undefined || x.textContent === text)[0], r = e.getBoundingClientRect();
        window.spot = [r.x + r.width / 2, r.y + r.height / 2];
      }, [how, what]).then(async () => p.mouse.click(...await p.evaluate(() => window.spot)));
      // A browser tells of a move with its next frame.
      await p.evaluate(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))));
      got.push(await p.evaluate(() => ({
        params: dash.params(),
        faint: [...document.querySelectorAll('#c rect, #c circle, #c path, #c td, #c tr')].filter((e) => e.style.opacity && +e.style.opacity < 1).length,
        others: [...document.querySelectorAll('[id^=d]')].map((d) => [...d.querySelectorAll('rect, circle, path, td, tr')].filter((e) => e.style.opacity && +e.style.opacity < 1).length),
        chosen: document.querySelectorAll('.tek-chosen').length,
      })));
    }
    out[name] = { got, wrong };
    await p.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def picking(s, keep=False, **fields):
    return s | {"picks": {"fields": {n: [f"b_{n}", t] for n, t in fields.items()}} | ({"keep": True} if keep else {})}


def rows(names, *values):
    return [dict(zip(names.split(), v, strict=True)) for v in values]


SALES = rows("region sales", ("a", 10), ("b'c", 5), (None, 7))
GRID = rows("region segment sales", ("a", "x", 1), ("a", "y", 2), ("b", "x", 3), ("b", "y", 4))
FIRST = ".tek-plot rect[style*='fill: rgb']"
CASES = {
    "bar": (picking(spec("sales", "region", pane("Bar")), region="text"), SALES,
            [[FIRST], [FIRST], [FIRST], ["nothing", None], ["text", "b'c"], ["text", "Null"]]),
    "kept": (picking(spec("sales", "region", pane("Bar")), True, region="text"), SALES, [[FIRST], [FIRST], ["nothing", None]]),
    "keys": (picking(spec("sales", "region", pane("Bar")), region="text"), SALES,
             [["key", ["ArrowRight", "ArrowRight", "Enter"]], ["key", ["ArrowRight", "Enter"]]]),
    "outer name": (picking(spec("sales", "region segment", pane("Bar")), region="text", segment="text"), GRID, [["text", "b"], ["text", "y"]]),
    "line": (picking(spec("sales", "year", pane("Line", color="region")), region="text", year="number"),
             rows("region year sales", ("a", 2020, 1), ("a", 2021, 100), ("b", 2020, 50), ("b", 2021, 50)), [["text", "2021"]]),
    "table": (picking({"kind": "table", "source": "s", "once": 1, "label": "x", "columns": [
        {"name": "region", "type": "string", "label": "R", "dim": True}, {"name": "segment", "type": "string", "label": "S", "dim": True},
        {"name": "sales", "type": "number", "label": "N"}]}, region="text", segment="text"), GRID, [["td", "3"], ["td", "a"]]),
    "cross": (picking({"kind": "cross", "source": "s", "label": "x", "tips": [], "blank": False,
                       "down": [{"name": "region", "type": "string", "label": "R", "dim": True}],
                       "across": [{"name": "segment", "type": "string", "label": "S", "dim": True}],
                       "cells": [{"name": "sales", "type": "number", "label": "N"}]}, region="text", segment="text"), GRID,
              [["td", "3"], ["td", "3"], ["th", "a"], ["th", "y"]]),
}
# The same regions on a second chart, and a third that has none.
LINES = rows("region year sales", ("a", 2020, 1), ("a", 2021, 9), ("b", 2020, 5), ("b", 2021, 6))
SECOND = [[spec("sales", "year", pane("Line", color="region")) | {"source": "q2"}, LINES],
          [spec("sales", "segment", pane("Bar")) | {"source": "q3"}, GRID[:2]]]


def lighting(how, **fields):
    to = {"c": [["region", "region"]], "d0": [["region", "region"]]}
    s = spec("sales", "region", pane("Bar", color="region"))
    return (picking(s, **fields) if fields else s) | {"lights": {how: to}}


LIT = {
    "hover": (lighting("hover"), SALES[:2], [["over", FIRST], ["over", None], ["over", ".tek-plot text:text-is(\"a\")"]]),
    "select": (lighting("select"), SALES[:2], [[FIRST], ["over", None], [FIRST], [FIRST], ["nothing", None]]),
    "with a filter": (lighting("select", region="text"), SALES[:2], [[FIRST], [FIRST]]),
    "legend": ({**picking(spec("sales", "year", pane("Bar", color="region"))), "lights": {"select": {"d0": [["region", "region"]]}}}, LINES,
               [[".tek-key"], [".tek-key"]]),
}
CASES |= {f"lit: {n}": c for n, c in LIT.items()}


@pytest.fixture(scope="module")
def clicked():
    if not READY:
        pytest.skip("Node, d3 or Playwright is not installed")
    given = {n: dict(zip(("spec", "rows", "steps"), c, strict=True)) | ({"more": SECOND} if n.startswith("lit") else {}) for n, c in CASES.items()}
    out = subprocess.run([NODE, "-e", CLICK], input=json.dumps([build.charts_js(), given]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    out = json.loads(out.stdout)
    assert not any(c["wrong"] for c in out.values()), out
    return {n: c["got"] for n, c in out.items()}


def said(step, *names):
    return [step["params"].get(f"b_{n}") for n in names]


def test_a_click_chooses_and_the_same_again_lets_go(clicked):
    one, two, three, away, name, null = clicked["bar"]
    assert said(one, "region") == [hexed("a")] and one["faint"] == 2
    assert said(two, "region") == [""] and two["faint"] == 0
    assert said(three, "region") == [hexed("a")]
    assert said(away, "region") == [""]                                     # a click on nothing
    assert said(name, "region") == [hexed("b'c")] and said(null, "region") == ["null"]
    for step in clicked["bar"]:
        assert re.fullmatch(clicks.PATTERNS["text"], said(step, "region")[0])


def test_a_choice_tableau_keeps_is_kept(clicked):
    assert [said(s, "region") for s in clicked["kept"]] == [[hexed("a")]] * 3


def test_the_keyboard_can_choose_twice(clicked):
    first, second = clicked["keys"]
    assert said(first, "region") == [hexed("b'c")]
    assert said(second, "region") != [hexed("b'c")]


def test_a_name_stands_for_itself_and_what_it_is_under(clicked):
    outer, inner = clicked["outer name"]
    assert said(outer, "region", "segment") == [hexed("b"), ""] and outer["faint"] == 2
    assert said(inner, "region", "segment") == [hexed("a"), hexed("y")] and inner["faint"] == 3


def test_a_line_shows_the_points_chosen(clicked):
    (step,) = clicked["line"]
    assert said(step, "region", "year") == ["", "2021"] and step["chosen"] == 2 and step["faint"] == 0


def test_a_table_s_row_and_its_first_names(clicked):
    row, name = clicked["table"]
    assert said(row, "region", "segment") == [hexed("b"), hexed("x")] and row["faint"] == 3
    assert said(name, "region", "segment") == [hexed("a"), ""] and name["faint"] == 2


def test_a_crosstab_s_cell_and_names(clicked):
    cell, again, left, top = clicked["cross"]
    assert said(cell, "region", "segment") == [hexed("b"), hexed("x")] and cell["faint"] == 3
    assert said(again, "region", "segment") == ["", ""]
    assert said(left, "region", "segment") == [hexed("a"), ""] and said(top, "region", "segment") == ["", hexed("y")]


def faint(step):
    return [step["faint"], *step["others"]]


def test_pointing_lights_the_same_value_on_each_chart_that_has_it(clicked):
    on, off, name = clicked["lit: hover"]
    assert faint(on) == [1, 1, 0] and faint(off) == [0, 0, 0]
    assert faint(name) == [1, 1, 0]                                         # a name does as its marks
    assert on["params"] == {}                                               # and asks nothing of the data


def test_a_highlight_by_a_click_stays_until_let_go(clicked):
    assert [faint(s) for s in clicked["lit: select"]] == [[1, 1, 0], [1, 1, 0], [0, 0, 0], [1, 1, 0], [0, 0, 0]]


def test_a_click_can_highlight_and_filter(clicked):
    one, two = clicked["lit: with a filter"]
    assert said(one, "region") == [hexed("a")] and faint(one) == [1, 1, 0]
    assert said(two, "region") == [""] and faint(two) == [0, 0, 0]


def test_a_legend_lights_the_other_charts(clicked):
    on, off = clicked["lit: legend"]
    assert faint(on)[1:] == [1, 0]
