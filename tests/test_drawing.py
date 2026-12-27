"""What the page draws (charts.js), in a real browser: known rows in, and the
bars, words and notes that must come out. Skipped where Node, d3 or Playwright
is missing; the continuous integration has them (NODE_PATH says where)."""

import json
import shutil
import subprocess

import pytest

from exitkit import build
from test_charts import field_of, pane, ref, spec

NODE = shutil.which("node")
DRAW = r"""
const { chromium } = require('playwright'), fs = require('fs');
(async () => {
  const [d3, charts, cases] = [fs.readFileSync(require.resolve('d3').replace(/(src|dist).[^/\\]*$/, 'dist/d3.min.js'), 'utf8'), ...JSON.parse(fs.readFileSync(0, 'utf8'))];
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const p = await b.newPage({ viewport: { width: 700, height: 600 } }), out = {};
  let wrong = [];
  p.on('pageerror', (e) => wrong.push(e.message));
  for (const [name, { spec, rows, params }] of Object.entries(cases)) {
    wrong = [];
    await p.setContent('<body style="margin:0;background:#fff"><div id="c" data-draw="c" style="width:600px"></div>');
    await p.evaluate((s) => { document.getElementById('c').dataset.chart = JSON.stringify(s); }, spec);
    await p.addScriptTag({ content: d3 });
    await p.addScriptTag({ content: `window.dash = { params: () => (${JSON.stringify(params || {})}), data: () => ({ status: 'ok', data: ${JSON.stringify(rows)} }), draw: (n, f) => { const e = document.querySelector('[data-draw="' + n + '"]'); if (e) f(e); } };` });
    await p.addScriptTag({ content: charts });
    const got = await p.evaluate(() => {
      const c = document.getElementById('c'), at = (e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
      const painted = (e) => e.style.fill && e.style.fill !== 'none' && !e.closest('.tek-legend') && !e.matches('.tek-band');
      return {
        bars: [...c.querySelectorAll('svg.tek-plot rect')].filter(painted).map((e) => ({ at: at(e), fill: e.style.fill, stroke: e.style.stroke })),
        marks: [...c.querySelectorAll('svg.tek-plot path, svg.tek-plot circle')].filter(painted).map((e) => ({ at: at(e), fill: e.style.fill })),
        words: [...c.querySelectorAll('svg.tek-plot text')].filter((e) => !e.closest('defs')).map((e) => e.textContent),
        places: [...c.querySelectorAll('svg.tek-plot text')].map((e) => [e.textContent, ...at(e)]),
        lines: [...c.querySelectorAll('.tek-ref')].map(at),
        bands: [...c.querySelectorAll('.tek-band')].map(at),
        trends: [...c.querySelectorAll('.tek-trend, .tek-likely')].map((e) => { const n = e.getTotalLength(), m = e.getScreenCTM(), q = (l) => { const p = e.getPointAtLength(l).matrixTransform(m); return [p.x, p.y]; }; return { name: e.getAttribute('class'), ink: e.style.stroke, dash: e.getAttribute('stroke-dasharray'), ends: [q(0), q(n)], on: q(n / 4) }; }),
        stems: c.querySelectorAll('.tek-stem').length,
        notes: [...c.querySelectorAll('.tek-note')].map((e) => e.textContent),
        head: [...c.querySelectorAll('thead tr')].map((r) => [...r.children].map((t) => [t.textContent, t.colSpan, t.rowSpan])),
      };
    });
    if (!got.bars.length && got.bands.length) {
      // On the edge of the first band, beside the dots.
      const [x, y, w, h] = got.bands[0];
      await p.mouse.move(x + 3, y + h / 2);
      got.tip = await p.evaluate(() => { const t = document.querySelector('.tek-tip'); return t && !t.hidden ? t.textContent : ''; });
    }
    if (got.trends.length) {
      // On the first trend line, a quarter of the way.
      const t = got.trends.find((x) => x.name === 'tek-trend'), [x, y] = t.on;
      await p.mouse.move(x, y);
      got.tip = await p.evaluate(() => { const t = document.querySelector('.tek-tip'); return t && !t.hidden ? t.textContent : ''; });
    } else if (got.bars.length) {
      // In the middle of the first bar, as far as it can be seen.
      const [x, y, w, h] = got.bars[0].at, box = await p.locator('svg.tek-plot').boundingBox();
      const lo = Math.max(y, box.y + 20), hi = Math.min(y + h, box.y + box.height - 40);
      await p.mouse.move(x + w / 2, (lo + hi) / 2);
      got.tip = await p.evaluate(() => { const t = document.querySelector('.tek-tip'); return t && !t.hidden ? t.textContent : ''; });
    }
    out[name] = { ...got, wrong };
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
READY = NODE and subprocess.run([NODE, "-e", "require.resolve('d3'); require.resolve('playwright')"],
                                capture_output=True, timeout=60).returncode == 0
pytestmark = pytest.mark.skipif(not READY, reason="Node, d3 or Playwright is not installed")


def axes(name, **how):
    return {"axes": [{"field": field_of(name), "index": 0, **how}]}


def rows(names, *values):
    return [dict(zip(names.split(), v, strict=True)) for v in values]


BAR = pane("Bar")
SALES = rows("region sales", ("A", 10), ("B", 1000), ("C", 100000))
TWO = {"axes": [{"field": field_of("sales"), "index": 0, "alone": True},
                {"field": field_of("profit"), "index": 0, "fold": True, "sync": True, "alone": True}]}


def bins(size):
    s = spec("sales", "bin", BAR)
    s["xs"][0][0]["col"]["bin"] = size
    return s


def lined(rows_, cols, mark, *lines, more=None, **on):
    """A sheet with reference lines, on Sales unless a line says otherwise."""
    lines = [{"id": f"r{i}", "axis": field_of("sales"), "value": ref("sales"), "how": "average", "scope": "pane",
              "label": "none"} | x for i, x in enumerate(lines)]
    return spec(rows_, cols, pane(mark, **on) | {"lines": lines}, more=more)


def trended(rows_, cols, mark, color="", more=None, **how):
    return spec(rows_, cols, pane(mark, lod="region", **({"color": color} if color else {}))
                | {"trend": {"fit": "linear"} | how}, more=more)


FIVE = rows("region sales profit", *((r, x, y) for r, x, y in zip("ABCDE", (1, 2, 3, 4, 5), (2, 4, 5, 4, 5), strict=True)))
FIXED = {"axes": [{"field": field_of("sales"), "index": 0, "min": 0.0, "max": 10.0},
                  {"field": field_of("profit"), "index": 0, "min": 0.0, "max": 10.0}]}
PAIRS = rows("region segment sales profit", ("A", "s", 0, 2), ("B", "s", 10, 4), ("C", "t", 0, 8), ("D", "t", 10, 6))


def boxed(values, cols="", **how):
    """A box plot of the values, one dot each."""
    return (lined("sales", cols, "Circle", {"how": "box", "scope": "cell", "far": False, "alone": False} | how, lod="segment"),
            rows("region segment sales", *(("A", f"s{i}", v) for i, v in enumerate(values))))


def by_parameter():
    s = lined("sales", "region", "Bar", {"value": {"datasource": "Parameters", "name": "P"}})
    build._live(s, {"p": {}}, {"P": {"blank": "p", "raw": "12", "text": "12"}}, {}, {})
    return s


def crosstab():
    """Region, Measure Names, Segment across the top, and a grand total."""
    c = {n: {"name": n, "label": n.title(), "type": "text", "dim": True} for n in ("region", "segment", "year")}
    cells = [{"name": n, "label": n.title(), "type": "number", "dim": False} for n in ("sales", "profit")]
    return {"kind": "cross", "source": "src", "label": "W", "down": [c["year"]], "cells": cells, "tips": [], "columns": [],
            "across": [c["region"], {"measures": True, "label": ""}, c["segment"]],
            "totals": {"name": "level", "dims": ["year", "region", "segment"],
                       "sides": [[["year", "Grand Total"]], [["region", "Grand Total"], ["segment", "Total"]]]}}


CASES = {
    "trend": (trended("profit", "sales", "Circle", more=FIXED, likely=True), FIVE),
    "trend by colour": (trended("profit", "sales", "Circle", "segment", more=FIXED), PAIRS),
    "one trend": (trended("profit", "sales", "Circle", "segment", more=FIXED, one=True), PAIRS),
    "trend in panes": (trended("segment profit", "sales", "Circle", more=FIXED), PAIRS),
    "trend over all panes": (trended("segment profit", "sales", "Circle", more=FIXED, without=[field_of("segment")]), PAIRS),
    "trend of a line": (trended("sales", "year", "Line"), rows("region year sales", ("A", 2020, 10), ("A", 2021, 20), ("A", 2022, 30))),
    "trend, exponential": (trended("profit", "sales", "Circle", more=FIXED, fit="exp"),
                           rows("region sales profit", ("A", 0, 1), ("B", 5, 2), ("C", 10, 4), ("D", 2.5, 0))),
    "trend of one": (trended("profit", "sales", "Circle", likely=True), FIVE[:1]),
    "box": boxed([10, 20, 30, 40, 50, 60, 70, 200]),
    "box, odd": boxed([10, 20, 30, 40, 50, 60, 70], "region"),
    "box, all the way": boxed([10, 20, 30, 40, 50, 60, 70, 200], far=True),
    "box, only what is past it": boxed([10, 20, 30, 40, 50, 60, 70, 200], alone=True),
    "box of one": boxed([10]),
    "average line": (lined("sales", "region", "Bar", {"label": "custom", "words": "Avg: <Value>"}),
                     rows("region sales", ("A", 10), ("B", 30), ("C", 20))),
    "line over an empty value": (lined("sales", "region", "Bar", {}), rows("region sales", ("A", 10), ("B", None), ("C", 30), ("D", 20))),
    "line per cell": (lined("region", "sales", "Bar", {"value": ref("profit"), "scope": "cell"}, tooltip="profit"),
                      rows("region sales profit", ("A", 10, 20), ("B", 40, 30))),
    "line beyond the marks": (lined("sales", "region", "Bar", {"how": "constant", "at": 400.0, "label": "value"}),
                              rows("region sales", ("A", 10), ("B", 30))),
    "line of a parameter": (by_parameter(),
                            rows("region sales", ("A", 10), ("B", 30)), {"p": 30}),
    "parts of a value": (lined("sales", "region", "Bar", {"how": "max", "steps": [50.0, 100.0], "below": True, "label": "automatic"}),
                         rows("region sales", ("A", 10), ("B", 40))),
    "quartiles": (lined("sales", "region", "Circle", {"how": "quantiles", "tiles": 4}),
                  rows("region sales", *(("ABCDE"[i], 10 * i) for i in range(5)))),
    "band": (lined("sales", "region", "Bar", {"how": "min", "pair": "r1"}, {"how": "max", "pair": "r0"}),
             rows("region sales", ("A", 10), ("B", 40))),
    "deviation": (lined("sales", "region", "Bar", {"how": "stdev", "steps": [-1.0, 1.0]}),
                  rows("region sales", ("A", 10), ("B", 20), ("C", 30))),
    "deviation of one": (lined("sales", "region", "Bar", {"how": "stdev", "steps": [-1.0, 1.0]}), rows("region sales", ("A", 10))),
    "fixed day": (lined("sales", "month", "Circle", {"axis": field_of("month"), "value": ref("month"), "how": "constant", "at": "2024-02-01 00:00:00"}),
                  rows("month sales", ("2024-01-01", 5), ("2024-02-01", 9), ("2024-03-01", 5))),
    "log": (spec("sales", "region", BAR, more=axes("sales", log=True)), SALES),
    "log of zero": (spec("sales", "region", BAR, more=axes("sales", log=True)), rows("region sales", ("A", -10), ("B", 1000))),
    "past the axis": (spec("sales", "region", BAR, more=axes("sales", min=0.0, max=100.0)), rows("region sales", ("A", 150), ("B", 50))),
    "fixed dates": (spec("sales", "month", pane("Line"), more=axes("month", min="2024-01-01", max="2024-12-31")),
                    rows("month sales", *[(f"{y}-06-01", 5) for y in range(1990, 2030)])),
    "date measure": (spec("region", "start", pane("GanttBar", size="sales")),
                     rows("region start sales", ("A", "2024-01-01", 30), ("B", "2024-03-01", 30))),
    "bins": (bins(10.0), rows("bin sales", (0, 5), (50, 5))),
    "one bin": (bins({"w": "p", "size": 10}), rows("bin sales", (200, 5)), {"p": 25}),
    "tree of nothing": (spec("", "region", pane("Square", color="segment", size="sales") | {"mark": "Automatic"}),
                        rows("region segment sales", ("A", "x", 5), ("A", "y", 3), ("B", "x", -1), ("B", "y", None))),
    "bars with a shape": (spec("sales", "region", pane("Bar", shape="segment")), rows("region segment sales", ("A", "x", 5), ("B", "y", 3))),
    "one white": (spec("sales", "region", pane("Bar", color="segment")), rows("region segment sales", ("A", "x", 5), ("A", "y", 5))),
    "many colours": (spec("sales", "region", pane("Bar", color="segment")),
                     rows("region segment sales", *[("A", f"c{i:02}", 1) for i in range(59)], ("A", "zz", 500))),
    "same axis for both": (spec("sales profit", "region", pane("Bar"), pane("Bar") | {"axis": field_of("profit")}, more=TWO),
                           rows("region sales profit", ("A", 1000, 100))),
    "crosstab": (crosstab(), rows("year region segment sales profit level", (2024, "A", "x", 1, 2, 0), (2024, "A", "y", 3, 4, 0),
                                  (2024, None, None, 4, 6, 6))),
}
GRID = spec("region sales", "segment", BAR, more=axes("sales", min=50.0, max=100.0))
BOTH_LOG = {"axes": [{"field": field_of("sales"), "index": 0, "log": True},
                     {"field": field_of("profit"), "index": 0, "fold": True, "sync": True, "log": True}]}
CASES |= {
    "panes with a fixed axis": (GRID, rows("region segment sales", ("A", "x", 80), ("B", "x", 150))),
    "two axes, one below zero": (spec("sales profit", "region", BAR, BAR | {"axis": field_of("profit")}, more=BOTH_LOG),
                                 rows("region sales profit", ("A", 1000, -10), ("B", 50, 20))),
    "log with no power of ten": (spec("sales", "region", pane("Circle"), more=axes("sales", log=True)),
                                 rows("region sales", ("A", 200), ("B", 900))),
    "log gantt": (spec("region", "price", pane("GanttBar", size="sales"), more=axes("price", log=True)),
                  rows("region price sales", ("A", 10, 990), ("B", 500, 600))),
    "area below zero": (spec("sales", "month", pane("Area", color="segment")),
                        rows("month segment sales", *[(f"2024-0{m}-01", "y", 5) for m in (1, 2, 3)], ("2024-01-01", "x", -5), ("2024-03-01", "x", -5))),
    "label of a cut part": (spec("sales", "region", pane("Bar", color="segment", text="sales") | {"labels": {"show": "true"}}, more=axes("sales", min=100.0, max=200.0)),
                            rows("region segment sales", ("A", "y", 60), ("A", "x", 110))),
}
NAMES, VALUES = ({"datasource": "d", "name": n} for n in (":Measure Names", "Multiple Values"))
SQUARES = pane("Square", color="profit")
CASES["measures in one colour"] = (
    spec("region", "", SQUARES | {"encodings": [*SQUARES["encodings"], {"channel": "text", "field": VALUES}],
                                  "labels": {"show": "true"}},
         more={"cols": {"fields": [NAMES]}, "measure_values": [ref("sales"), ref("profit")]}, also="sales"),
    rows("region sales profit", ("A", 100, 7), ("B", 900, 3)))
ONE_ALONE = {"axes": [{"field": field_of("sales"), "index": 0, "alone": True},
                      {"field": field_of("profit"), "index": 0, "fold": True, "sync": True}]}
CASES |= {
    "one of two axes alone": (spec("sales profit", "region", BAR, BAR | {"axis": field_of("profit")}, more=ONE_ALONE),
                              rows("region sales profit", ("A", 100, 10000))),
    "all before a fixed date": (spec("sales", "month", pane("Line"), more=axes("month", min="2024-01-01")),
                                rows("month sales", ("2020-01-01", 5), ("2020-12-01", 6))),
    "all below a fixed log end": (spec("sales", "region", pane("Circle"), more=axes("sales", log=True, min=1000.0)),
                                  rows("region sales", ("A", 200), ("B", 500))),
}
CASES["one white"][0]["layers"][0]["color"]["inks"] = [["x", "#ffffff"], ["y", "#4e79a7"]]


@pytest.fixture(scope="module")
def drawn():
    given = {n: {"spec": c[0], "rows": c[1], "params": c[2] if len(c) > 2 else {}} for n, c in CASES.items()}
    out = subprocess.run([NODE, "-e", DRAW], input=json.dumps([build.charts_js(), given]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def heights(d):
    return [b["at"][3] for b in d["bars"]]


@pytest.mark.parametrize("name", CASES)
def test_nothing_goes_wrong(drawn, name):
    assert drawn[name]["wrong"] == []


def test_bars_on_a_logarithmic_axis(drawn):
    """Each is 100 times the one before: the same step taller. And with a
    value below zero the axis is an ordinary one, and the card says so."""
    a, b, c = heights(drawn["log"])
    assert a > 5 and b - a == pytest.approx(c - b, abs=1) and drawn["log"]["notes"] == []
    assert any("logarithmic" in n for n in drawn["log of zero"]["notes"]) and len(drawn["log of zero"]["bars"]) == 2


def test_a_bar_past_a_fixed_axis_still_tells_its_value(drawn):
    d = drawn["past the axis"]
    assert "150" in d["tip"] and "150" not in d["words"] and any("go past this axis" in n for n in d["notes"])


def test_dates_are_drawn_where_they_are(drawn):
    assert not {"1990", "2000", "2020"} & set(drawn["fixed dates"]["words"])
    assert any("go past this axis" in n for n in drawn["fixed dates"]["notes"])
    # A month long, on an axis of three months: not a sliver since 1970.
    assert "1970" not in drawn["date measure"]["words"] and all(b["at"][2] > 80 for b in drawn["date measure"]["bars"])


def test_a_bin_is_as_wide_as_the_workbook_or_the_viewer_says(drawn):
    a, b = (x["at"] for x in drawn["bins"]["bars"])
    assert b[0] - a[0] == pytest.approx(5 * a[2], rel=0.05)
    assert "225" in drawn["one bin"]["words"]           # from 200, by the parameter's 25


def test_marks_with_no_size_are_left_out_and_said(drawn):
    d = drawn["tree of nothing"]
    assert len(d["bars"]) == 2 and any("size is zero" in n for n in d["notes"])


def test_a_shape_kept_from_another_mark_is_not_drawn(drawn):
    assert len(drawn["bars with a shape"]["bars"]) == 2


def test_a_white_part_of_a_stack_has_an_outline(drawn):
    white = [b for b in drawn["one white"]["bars"] if b["fill"] in ("rgb(255, 255, 255)", "#ffffff")]
    assert len(white) == 1 and white[0]["stroke"]


def test_the_largest_of_too_many_names_keeps_its_colour(drawn):
    biggest = max(drawn["many colours"]["bars"], key=lambda b: b["at"][3])
    assert "muted" not in biggest["fill"]


def test_a_synchronized_axis_is_one_scale_in_each_pane(drawn):
    a, b = heights(drawn["same axis for both"])
    assert a == pytest.approx(10 * b, rel=0.05)


def test_each_measure_of_a_coloured_table_has_its_own_number(drawn):
    """All coloured by the profit, which only the profit's column writes."""
    assert {"100", "900", "7", "3"} <= set(drawn["measures in one colour"]["words"])


def test_a_total_over_measure_names_keeps_the_header_in_line(drawn):
    """The grand total's name stands over its two measures, not over them."""
    top = drawn["crosstab"]["head"]
    wide = [0] * 12
    for i, r in enumerate(top):
        at = 0
        for _text, across, down in r:
            while wide[at] > i:
                at += 1
            for k in range(at, at + across):
                wide[k] = i + down
            at += across
        assert sum(1 for w in wide if w > i) == 7, (i, r)
    assert [t for t, *_ in top[2]].count("Sales") == 2


def test_a_bar_stays_in_its_own_pane(drawn):
    """B's bar goes past the axis: it neither covers A's nor answers for it."""
    d = drawn["panes with a fixed axis"]
    (_, ya, _, ha), (_, yb, _, _) = (b["at"] for b in d["bars"])
    assert ya + ha <= yb and "80" in d["tip"] and "150" not in d["tip"]
    # Tableau's own tooltip: each field of the mark by its name.
    assert "Region:" in d["tip"] and "Sales:" in d["tip"]


def test_a_part_cut_by_the_axis_has_its_label_where_it_is_seen(drawn):
    d = drawn["label of a cut part"]
    part = max((b["at"] for b in d["bars"]), key=lambda b: b[3])
    label = next((p for p in d["places"] if p[0] == "110"), None)
    assert label and part[1] <= label[2] <= part[1] + part[3]


def test_two_axes_that_are_one_are_logarithmic_together(drawn):
    d = drawn["two axes, one below zero"]
    assert len(d["bars"]) == 4 and max(heights(d)) > 100 and any("logarithmic" in n for n in d["notes"])


def test_a_logarithmic_axis_always_has_numbers(drawn):
    assert {"200", "500"} <= set(drawn["log with no power of ten"]["words"])


def test_a_gantt_bar_on_a_logarithmic_axis_is_all_there(drawn):
    a, b = (x["at"] for x in drawn["log gantt"]["bars"])
    assert a[0] < b[0] and a[2] > 200


def test_an_area_below_zero_closes_at_zero(drawn):
    y, x = sorted((m["at"] for m in drawn["area below zero"]["marks"]), key=lambda a: a[1])
    assert x[1] == pytest.approx(y[1] + y[3], abs=1.5)


def test_one_scale_where_only_the_first_axis_is_each_pane_s_own(drawn):
    a, b = heights(drawn["one of two axes alone"])
    assert b == pytest.approx(100 * a, rel=0.2) and b < 300


@pytest.mark.parametrize("name", ["all before a fixed date", "all below a fixed log end"])
def test_data_that_is_all_past_a_fixed_end_is_not_drawn_backwards(drawn, name):
    d = drawn[name]
    assert "2020" not in d["words"] and any("go past this axis" in n for n in d["notes"])


def tops(d):
    return [b["at"][1] for b in d["bars"]]


def middle(line):
    return line[1] + line[3] / 2


def test_a_line_stands_at_the_average_with_the_author_s_words(drawn):
    d = drawn["average line"]
    (line,) = d["lines"]
    assert middle(line) == pytest.approx(tops(d)[2], abs=1) and "Avg: 20" in d["words"]


def test_an_empty_value_is_not_a_zero_in_the_average(drawn):
    d = drawn["line over an empty value"]
    assert middle(d["lines"][0]) == pytest.approx(tops(d)[-1], abs=1)


def test_a_line_of_another_number_in_each_bar_s_own_band(drawn):
    d = drawn["line per cell"]
    (a, _), (one, two) = d["bars"], d["lines"]
    zero, unit = a["at"][0], a["at"][2] / 10
    assert [x[0] + x[2] / 2 for x in (one, two)] == pytest.approx([zero + 20 * unit, zero + 30 * unit], abs=1.5)
    assert one[1] + one[3] <= two[1] + 1 and one[1] <= a["at"][1]


def test_the_axis_reaches_a_line_beyond_the_marks(drawn):
    d = drawn["line beyond the marks"]
    (line,) = d["lines"]
    bottom = d["bars"][1]["at"][1] + d["bars"][1]["at"][3]
    assert (bottom - middle(line)) / d["bars"][1]["at"][3] == pytest.approx(400 / 30, rel=0.03)
    assert d["words"].count("400") == 2             # its label, and the axis


def test_a_line_follows_the_viewer_s_parameter(drawn):
    d = drawn["line of a parameter"]
    assert middle(d["lines"][0]) == pytest.approx(tops(d)[1], abs=1)


def test_parts_of_a_value_are_bands_and_have_no_lines(drawn):
    d = drawn["parts of a value"]
    low, high = d["bands"]
    assert not d["lines"] and low[3] == pytest.approx(high[3], abs=1) and high[1] == pytest.approx(tops(d)[1], abs=1)
    assert {"50% of Maximum", "100% of Maximum"} <= set(d["words"])


def test_quartiles_shade_the_middle_half(drawn):
    d = drawn["quartiles"]
    y = [m["at"][1] + m["at"][3] / 2 for m in d["marks"]]
    a, b = d["bands"]
    assert [b[1], a[1], a[1] + a[3]] == pytest.approx([y[3], y[2], y[1]], abs=1)


def test_two_lines_that_belong_together_are_one_band(drawn):
    d = drawn["band"]
    (band,) = d["bands"]
    assert [band[1], band[1] + band[3]] == pytest.approx([tops(d)[1], tops(d)[0]], abs=1)


def test_a_deviation_is_of_a_sample(drawn):
    d = drawn["deviation"]
    (band,) = d["bands"]
    assert [band[1], band[1] + band[3]] == pytest.approx([tops(d)[2], tops(d)[0]], abs=1)
    assert not drawn["deviation of one"]["bands"] and not drawn["deviation of one"]["wrong"]


def test_a_fixed_day_is_the_same_day_in_any_time_zone(drawn):
    d = drawn["fixed day"]
    (line,) = d["lines"]
    dot = d["marks"][1]["at"]
    assert line[3] > 100 and line[0] + line[2] / 2 == pytest.approx(dot[0] + dot[2] / 2, abs=1)


def said(d):
    return [d["tip"].split(name)[1].split("Upper")[0].split("Median")[0].split("Lower")[0]
            for name in ("Lower Whisker", "Lower Hinge", "Median", "Upper Hinge", "Upper Whisker")]


@pytest.mark.parametrize("name, five", [
    ("box", ["10", "25", "45", "65", "70"]),                    # 200 is past the whisker
    ("box, odd", ["10", "25", "40", "55", "70"]),               # the middle is in both halves
    ("box, all the way", ["10", "25", "45", "65", "200"]),
])
def test_a_box_plot_has_tukey_s_five_numbers(drawn, name, five):
    d = drawn[name]
    assert said(d) == five and len(d["lines"]) == 4 and len(d["bands"]) == 2


def test_a_box_stands_where_its_numbers_are(drawn):
    d = drawn["box"]
    y = [m["at"][1] + m["at"][3] / 2 for m in d["marks"]]
    lower, upper = d["bands"]
    assert upper[1] == pytest.approx((y[5] + y[6]) / 2, abs=1) and lower[1] + lower[3] == pytest.approx((y[1] + y[2]) / 2, abs=1)
    assert lower[1] == pytest.approx((y[3] + y[4]) / 2, abs=1)


def test_whiskers_have_stems_where_there_are_columns(drawn):
    assert drawn["box"]["stems"] == 0 and drawn["box, odd"]["stems"] == 2


def test_marks_under_a_box_can_be_hidden(drawn):
    assert len(drawn["box, only what is past it"]["marks"]) == 1 and len(drawn["box"]["marks"]) == 8


def on_ten(d, name="tek-trend"):
    """Where each trend line begins and ends, on axes from 0 to 10."""
    left = sorted(d["places"], key=lambda p: -p[1])         # the first axis's own, last
    at = {p[0]: p[2] + p[4] / 2 for p in left if p[0] in ("0", "10")}
    return [[round((at["0"] - y) / (at["0"] - at["10"]) * 10, 1) for _x, y in t["ends"]] for t in d["trends"] if t["name"] == name]


def test_a_trend_line_is_least_squares_across_the_pane(drawn):
    d = drawn["trend"]
    assert on_ten(d) == [[pytest.approx(2.2, abs=0.15), pytest.approx(8.2, abs=0.15)]]
    assert "0.6 × Sales + 2.2" in d["tip"] and "R-Squared0.6" in d["tip"] and "P-value0.124" in d["tip"]
    assert d["trends"][-1]["dash"] is None and len(d["trends"]) == 3


def test_a_trend_line_has_its_likely_range(drawn):
    # At 0: 2.2, give or take 3.182 * sqrt(0.8 * (1/5 + 9/10)).
    low, high = on_ten(drawn["trend"], "tek-likely")
    assert high[0] == pytest.approx(2.2 + 2.985, abs=0.2) and low[0] <= 0


def test_a_trend_line_for_each_colour_or_for_all(drawn):
    a, b = drawn["trend by colour"]["trends"]
    assert a["ink"] != b["ink"] and [round(x) for x in on_ten(drawn["trend by colour"])[0]] == [2, 4]
    assert "R-Squared" not in drawn["trend by colour"]["tip"]
    assert on_ten(drawn["one trend"]) == [[pytest.approx(5, abs=0.15)] * 2]


def test_a_trend_line_for_each_pane_or_for_all(drawn):
    def rise(t):
        return t["ends"][0][1] - t["ends"][1][1]
    up, down = drawn["trend in panes"]["trends"]
    assert rise(up) > 5 and rise(down) < -5 and up["ink"] == down["ink"]
    assert [rise(t) for t in drawn["trend over all panes"]["trends"]] == pytest.approx([0, 0], abs=0.5)


def test_a_trend_line_over_names_goes_from_the_first_to_the_last(drawn):
    d = drawn["trend of a line"]
    (t,) = d["trends"]
    first, last = (next(p for p in d["places"] if p[0] == y) for y in ("2020", "2022"))
    assert t["dash"] and [x for x, _ in t["ends"]] == pytest.approx([first[1] + first[3] / 2, last[1] + last[3] / 2], abs=1.5)


def test_an_exponential_trend_leaves_out_what_has_no_logarithm(drawn):
    assert "ln(Profit)0.138629 × Sales" in drawn["trend, exponential"]["tip"]


def test_one_mark_has_no_trend(drawn):
    assert not drawn["trend of one"]["trends"]
