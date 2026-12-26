"""What a page copies from the workbook as its author wrote it: colours, axis
titles, titles and texts, the order of sheets and filters, the arrangement."""

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
from test_charts import COLS, pane, ref, spec

from exitkit import build, inks, looks, parse

NODE = shutil.which("node")


def sheet(*panes, **more):
    return {"name": "W", "title": None, "panes": list(panes), "datasources": ["d"],
            "rows": {"fields": [ref("sales")]}, "cols": {"fields": [ref("region")]}} | more


def column(name):
    f, typ, role = COLS[name]
    return {"field": f, "alias": name, "label": name.title(), "type": typ, "role": role}


def drawn(ws, *names, sources=()):
    return build.chart_spec(ws, {"columns": [column(n) for n in names]}, "src", datasources=list(sources))


def rule(xml):
    return parse._colours(ET.fromstring(f"<style-rule element='mark'>{xml}</style-rule>"))


def test_each_value_keeps_the_colour_its_author_gave_it():
    given = rule("<encoding attr='color' field='[none:segment:nk]' type='palette'>"
                 "<map to='#AA0000'><bucket>&quot;Late&quot;</bucket></map>"
                 "<map to='#008400'><bucket>%null%</bucket></map></encoding>")
    ds = {"name": "d", "columns": [], "colours": given}
    s = drawn(sheet(pane("Bar", color="segment")), "sales", "region", "segment", sources=[ds])
    assert s["series"]["inks"] == [["Late", "#aa0000"], ["\0", "#008400"]]
    # The sheet's own come first.
    own = rule("<encoding attr='color' field='[d].[none:segment:nk]' type='palette'>"
               "<map to='#111111'><bucket>&quot;Late&quot;</bucket></map></encoding>")
    s = drawn(sheet(pane("Bar", color="segment"), colours=own), "sales", "region", "segment", sources=[ds])
    assert s["series"]["inks"] == [["Late", "#111111"]]


def test_only_a_colour_reaches_the_page():
    bad = rule("<encoding attr='color' field='[none:segment:nk]' type='palette'>"
               "<map to='red;background:url(//x)'><bucket>&quot;a&quot;</bucket></map></encoding>")
    s = drawn(sheet(pane("Bar", color="segment"), colours=bad), "sales", "region", "segment")
    assert "inks" not in s["series"]
    assert drawn(sheet(pane("Bar") | {"colour": "url(//x)"}), "sales", "region")["paint"] == inks.TABLEAU10[0]


def test_one_colour_for_the_marks():
    assert drawn(sheet(pane("Bar") | {"colour": "#8CD17D"}), "sales", "region")["paint"] == "#8cd17d"
    assert drawn(sheet(pane("Bar")), "sales", "region")["paint"] == "#4e79a7"


@pytest.mark.parametrize("given, want", [
    ({}, {"stops": inks.RAMPS["blue_10_0"], "across": inks.RAMPS["orange_blue_diverging_10_0"]}),
    ({"palette": "green_gold_10_0"}, {"stops": list(inks.RAMPS["green_gold_10_0"]), "two": False}),
    ({"palette": "green_gold_10_0", "reverse": "true"}, {"stops": list(inks.RAMPS["green_gold_10_0"])[::-1], "two": False}),
    ({"stops": ["#ffffff", "#000000"], "min": "2", "num-steps": "4"},
     {"stops": ["#ffffff", "#000000"], "two": False, "min": 2.0, "steps": 4.0}),
])
def test_gradients(given, want):
    assert looks.ramp_of({"ramp": given}) == (want, None)
    assert looks.ramp_of({"ramp": {"palette": "house colours"}})[1] == "house colours"


def test_bars_shaded_by_a_number_or_coloured_by_their_own_field():
    s = spec("region", "sales", pane("Bar", color="profit"))
    assert (s["kind"], s["val"]["name"], s["tint"]["name"]) == ("hbar", "sales", "profit")
    assert [t["name"] for t in s["tips"]] == ["profit"]
    assert spec("region", "sales", pane("Bar", color="region"))["by"]["name"] == "region"
    s = spec("sales", "region segment", pane("Bar", color="region"))
    assert (s["kind"], s["by"]["name"], s["series"]) == ("bar", "region", None)


def test_axis_titles_and_hidden_axes():
    f = ref("sales")
    s = drawn(sheet(pane("Bar"), axis_titles=[{"field": f, "value": "Money in"}]), "sales", "region")
    assert "<h4>Money in</h4>" in build._card(s, "c1", "W")
    for off in ({"field": f, "value": ""}, {"field": f, "hidden": True}):
        s = drawn(sheet(pane("Bar"), axis_titles=[off]), "sales", "region")
        assert "<h4>" not in build._card(s, "c1", "W")
    assert s["val"]["bare"]


def test_a_title_keeps_its_words_and_follows_its_values():
    runs = parse._runs(ET.fromstring(
        "<t><run bold='true'>Sales &lt;b&gt; in </run><run>&lt;</run><run>[Parameters].[P 1]</run><run>&gt;</run>"
        "<run>\u00c6&#10;</run><run>&lt;Sheet Name&gt;, &lt;[d].[none:region:nk]&gt;</run></t>"))
    flt = {"p1": {"default": 2024, "type": "integer", "control": {"values": [2024], "labels": ["This year"]}}}
    out = build._text(runs, "t", None, {"source": "s", "fields": [column("region")]}, flt,
                      {"P 1": {"blank": "p1"}}, {"Sheet Name": "A & B"})
    assert out.startswith("<strong>Sales &lt;b&gt; in </strong>")
    assert ">This year</span>\nA &amp; B, <span" in out and 'data-word="p1"' in out


def item(n, x, y, w, h):
    return {"html": n, "x": x, "y": y, "w": w, "h": h}


def test_a_dashboard_is_arranged_as_in_tableau():
    page = build.arrange([item("[wide]", 0, 0, 100000, 20000), item("[left]", 0, 20000, 30000, 80000),
                          item("[top]", 30000, 20000, 70000, 40000), item("[low]", 30000, 60000, 70000, 40000)])
    assert re.sub(r"<div class=\"tek-(\w+)\"(?: style=\"flex-grow:(\d+)\")?>", r"<\1\2 ", page).replace("</div>", ">") \
        == "<col [wide]<row <part30 [left]><part70 <col [top][low]>>>>"
    # Laid over each other: nothing is lost, in reading order.
    over = build.arrange([item("b", 100, 5000, 50000, 50000), item("a", 0, 0, 50000, 50000)])
    assert over == '<div class="tek-grid">ab</div>'


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_colours_nobody_chose_are_tableau_s_nothing_first():
    js = build.charts_js()
    ordered = re.search(r"  const ordered = .*?;\n", js, re.S).group(0)
    part = re.search(r"  const TEN = .*?(?=  // A number's colour on a gradient)", js, re.S).group(0)
    script = "const keyOf = (v) => (v === null ? '0' : String(v));" + ordered + part + """
      const of = (c, v) => Object.fromEntries(colours(c, v));
      console.log(JSON.stringify([of({}, ['b', null, 'a']), of({inks: [['a', '#111111']]}, ['b', 'a'])]));"""
    out = json.loads(subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60,
                                    check=True).stdout)
    a, b, c = inks.TABLEAU10[:3]
    assert out == [{"0": a, "a": b, "b": c}, {"a": "#111111", "b": b}]
