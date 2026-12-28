"""Highlighting by pointing, with a mouse and with a finger, on each kind of
chart: a finger cannot point, so a tap lights and stays."""

import json
import subprocess

import pytest

from exitkit import build

from test_charts import pane, spec
from test_clicks import GRID, SALES, picking
from test_drawing import NODE, READY

TOUCH = r"""
const { chromium } = require('playwright'), fs = require('fs');
(async () => {
  const [d3, charts, cases] = [fs.readFileSync(require.resolve('d3').replace(/(src|dist).[^/\\]*$/, 'dist/d3.min.js'), 'utf8'), ...JSON.parse(fs.readFileSync(0, 'utf8'))];
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const out = {};
  for (const [name, { spec, rows, mark, empty }] of Object.entries(cases)) {
    for (const finger of [false, true]) {
      const c = await b.newContext({ viewport: { width: 700, height: 600 }, hasTouch: finger }), p = await c.newPage(), wrong = [];
      p.on('pageerror', (e) => wrong.push(e.message));
      const at = spec.kind === 'table' ? '<table><tbody id="c" data-draw="c"></tbody></table>' : '<div id="c" data-draw="c" style="width:600px"></div>';
      // Taller than the screen, so that a finger can scroll it.
      await p.setContent(`<meta name="viewport" content="width=device-width"><body style="margin:0;background:#fff">${at}<div style="height:3000px"></div>`);
      await p.evaluate((s) => { document.getElementById('c').dataset.chart = JSON.stringify(s); }, spec);
      await p.addScriptTag({ content: d3 });
      await p.addScriptTag({ content: `(() => { let now = {}; const all = []; const go = ([n, f]) => { const e = document.querySelector('[data-draw="' + n + '"]'); if (e) f(e); };
        window.dash = { params: () => now, setParams: (x) => { now = { ...now, ...x }; all.forEach(go); }, data: () => ({ status: 'ok', data: ${JSON.stringify(rows)} }), draw: (n, f) => { all.push([n, f]); go([n, f]); } }; })();` });
      await p.addScriptTag({ content: charts });
      // Where a mark is now, or an empty place of the chart: [css, text] or [css, 'corner'].
      const where = ([css, text]) => p.evaluate(([css, text]) => {
        const e = [...document.querySelectorAll(css)].filter((x) => text === undefined || text === 'corner' || x.textContent === text)[0], r = e.getBoundingClientRect();
        return text === 'corner' ? [r.right - 3, r.top + 3] : [r.x + r.width / 2, r.y + r.height / 2];
      }, [css, text]);
      const frame = () => p.evaluate(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))));
      const seen = async () => { await frame(); return p.evaluate(() => ({ params: dash.params(), top: window.scrollY,
        faint: [...document.querySelectorAll('#c rect, #c circle, #c path, #c td, #c tr')].filter((e) => e.style.opacity && +e.style.opacity < 1).length })); };
      const got = {};
      if (!finger) {
        await p.mouse.move(...await where(mark)); got.over = await seen();
        await p.mouse.move(690, 590); got.away = await seen();
      } else {
        // A browser may wait to see whether a tap is the first of two.
        const tap = async (what) => { await p.touchscreen.tap(...await where(what)); await p.waitForTimeout(350); };
        await tap(mark); got.tap = await seen();
        const cdp = await c.newCDPSession(p);
        // A finger drags the page up, over the chart.
        const [x, y] = await where(mark), touch = (type, dy) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y: y - dy }] });
        await touch('touchStart', 0);
        for (let dy = 8; dy <= 40; dy += 8) { await touch('touchMove', dy); await p.waitForTimeout(40); }
        await p.waitForTimeout(300);        // held still, so that the page does not glide on
        await touch('touchEnd');
        for (let was = -1, now = 0; was !== now;) { was = now; await p.waitForTimeout(200); now = await p.evaluate(() => window.scrollY); }
        got.scrolled = await seen();
        await p.evaluate(() => window.scrollTo(0, 0));
        await tap(mark); got.again = await seen();
        if (empty) { await tap(mark); got.back = await seen(); await tap(empty); got.empty = await seen(); }
      }
      out[name + (finger ? ': finger' : ': mouse')] = { got, wrong };
      await c.close();
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""

SELF = {"lights": {"hover": {"c": [["region", "region"]]}}}
COLUMN = {"name": "region", "type": "string", "label": "R", "dim": True}
TABLE = {"kind": "table", "source": "s", "label": "x", "columns": [COLUMN, {"name": "sales", "type": "number", "label": "N"}]}
CROSS = {"kind": "cross", "source": "s", "label": "x", "tips": [], "blank": False, "down": [COLUMN],
         "across": [{"name": "segment", "type": "string", "label": "S", "dim": True}], "cells": [{"name": "sales", "type": "number", "label": "N"}]}
MAP = {"kind": "map", "source": "s", "label": "x", "style": "points", "level": "xy", "lat": "lat", "lon": "lon", "geo": None, "place": None,
       "color": None, "size": None, "text": None, "textCol": None, "paint": "#4e79a7", "context": {}, "defaults": {}, "tips": [COLUMN],
       "columns": [{"name": "lat", "type": "number", "label": "Lat", "dim": False}, {"name": "lon", "type": "number", "label": "Lon", "dim": False}, COLUMN]}
SPOTS = [{"region": "a", "lat": 10, "lon": 10}, {"region": "b", "lat": 20, "lon": 30}, {"region": "c", "lat": -5, "lon": 50}]
BAR = ".tek-plot rect[style*='fill: rgb']"
# kind: the chart, its rows, a mark, an empty place of the chart (a plain table has none).
KINDS = {
    "bars": (spec("sales", "region", pane("Bar")) | SELF, SALES, [BAR], ["svg.tek-plot", "corner"]),
    "table": (TABLE | SELF, SALES, ["td", "10"], None),
    "crosstab": (CROSS | SELF, GRID, ["td", "3"], ["table", "corner"]),
    "map": (MAP | SELF, SPOTS, ["#c circle"], ["#c svg", "corner"]),
    "bars with a filter": (picking(spec("sales", "region", pane("Bar")), region="text") | SELF, SALES, [BAR], ["svg.tek-plot", "corner"]),
}


@pytest.fixture(scope="module")
def touched():
    if not READY:
        pytest.skip("Node, d3 or Playwright is not installed")
    given = {n: dict(zip(("spec", "rows", "mark", "empty"), k, strict=True)) for n, k in KINDS.items()}
    out = subprocess.run([NODE, "-e", TOUCH], input=json.dumps([build.charts_js(), given]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    out = json.loads(out.stdout)
    assert not any(c["wrong"] for c in out.values()), out
    return {n: c["got"] for n, c in out.items()}


@pytest.mark.parametrize("kind", KINDS)
def test_a_mouse_lights_by_pointing_and_lets_go_by_leaving(touched, kind):
    got = touched[f"{kind}: mouse"]
    assert got["over"]["faint"] > 0 and got["away"]["faint"] == 0


@pytest.mark.parametrize("kind", KINDS)
def test_a_tap_lights_what_pointing_does_and_stays(touched, kind):
    got, mouse = touched[f"{kind}: finger"], touched[f"{kind}: mouse"]
    assert got["tap"]["faint"] == mouse["over"]["faint"] > 0
    assert got["scrolled"]["top"] > 0 and got["scrolled"]["faint"] == got["tap"]["faint"]       # a scroll is no tap, and no leaving


@pytest.mark.parametrize("kind", KINDS)
def test_the_same_tap_again_or_one_on_an_empty_place_lets_go(touched, kind):
    got = touched[f"{kind}: finger"]
    assert got["again"]["faint"] == 0
    if "empty" in got:
        assert got["back"]["faint"] > 0 and got["empty"]["faint"] == 0


def test_a_tap_still_filters(touched):
    got = touched["bars with a filter: finger"]
    assert got["tap"]["params"].get("b_region") and got["again"]["params"].get("b_region") == ""
    assert touched["bars: finger"]["tap"]["params"] == {}
