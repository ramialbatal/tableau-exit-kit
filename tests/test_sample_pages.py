"""Every sample workbook's page, drawn in a browser with invented rows
(tools/sample_pages.py): no page goes wrong and every chart draws something.
What the charts look like is for a person to judge; that a change breaks
none of them is checked here."""

import json
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "tools"))

import sample_pages  # noqa: E402

NODE = shutil.which("node")
READY = NODE and subprocess.run([NODE, "-e", "require.resolve('d3'); require.resolve('playwright')"],
                                capture_output=True, timeout=60).returncode == 0
pytestmark = pytest.mark.skipif(not READY, reason="Node, d3 or Playwright is not installed")

# The charts drawn when this was last measured. More is progress; fewer is a
# sheet that stopped compiling.
FLOOR = 1263
DRAW = r"""
const { chromium } = require('playwright'), fs = require('fs');
(async () => {
  const dir = process.argv[1], out = {};
  const files = fs.readdirSync(dir).filter((f) => f.endsWith('.html')).sort();
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const one = async (f) => {
    const p = await b.newPage({ viewport: { width: 1320, height: 900 } }), wrong = [];
    p.on('pageerror', (e) => wrong.push(e.message));
    p.on('console', (m) => { if (m.type() === 'error') wrong.push(m.text()); });
    await p.goto('file://' + dir + '/' + f);
    const charts = await p.evaluate(() => [...document.querySelectorAll('[data-chart]')].map((e) =>
      [JSON.parse(e.dataset.chart).label, e.textContent.trim().length + e.querySelectorAll('svg *').length]));
    await p.close();
    out[f] = { wrong, charts };
  };
  let next = 0;
  await Promise.all([0, 1, 2, 3].map(async () => { while (next < files.length) await one(files[next++]); }));
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    out, d3 = tmp_path_factory.mktemp("pages"), sample_pages.d3_source()
    for f in sorted((ROOT / "evaluation" / "workbooks").rglob("*.twb")):
        if html := sample_pages.page(f, d3):
            (out / f"{f.stem}.html").write_text(html, encoding="utf-8")
    done = subprocess.run([NODE, "-e", DRAW, str(out)], capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_no_page_goes_wrong(drawn):
    assert {f: p["wrong"] for f, p in drawn.items() if p["wrong"]} == {}


def test_every_chart_draws_something(drawn):
    assert [(f, label) for f, p in drawn.items() for label, marks in p["charts"] if not marks] == []
    assert sum(len(p["charts"]) for p in drawn.values()) >= FLOOR


HOSTILE = '</script><script>window.pwned=1</script><img src=x onerror="window.pwned=2">'
LOOK = r"""
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const p = await b.newPage({ viewport: { width: 1320, height: 900 } }), wrong = [];
  p.on('pageerror', (e) => wrong.push(e.message));
  p.on('dialog', (d) => { wrong.push('a dialog'); d.dismiss(); });
  await p.goto('file://' + process.argv[1]);
  // Tooltips write names and values too.
  for (const e of (await p.$$('svg rect, svg circle, td')).slice(0, 40)) await e.hover({ timeout: 300 }).catch(() => {});
  console.log(JSON.stringify(await p.evaluate((wrong) => ({ wrong, pwned: window.pwned || null,
    images: document.querySelectorAll('img').length, charts: document.querySelectorAll('[data-chart]').length,
    told: document.body.innerText.includes('<img src=x') }), wrong)));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


def test_a_hostile_name_or_value_is_shown_as_text(tmp_path, monkeypatch):
    """A workbook whose captions, and a table whose values, are HTML that
    would run a script: the page shows them as the text they are."""
    import html
    import re
    book = (ROOT / "tests" / "workbooks" / "demo_sales.twb").read_text(encoding="utf-8")
    evil = html.escape(HOSTILE, quote=True).replace("'", "&apos;")
    book, n = re.subn(r"caption='([^']*)'", lambda m: f"caption='{m.group(1)} {evil}'", book)
    assert n
    (tmp_path / "evil.twb").write_text(book, encoding="utf-8")
    values = sample_pages._values
    monkeypatch.setattr(sample_pages, "_values", lambda c, place: values(c, place)
                        if place or c["type"] != "string" else [HOSTILE, "a'b\"c"])
    (tmp_path / "evil.html").write_text(sample_pages.page(tmp_path / "evil.twb", sample_pages.d3_source()), encoding="utf-8")
    done = subprocess.run([NODE, "-e", LOOK, str(tmp_path / "evil.html")], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    assert got["charts"] and got["told"], got
    assert got == got | {"wrong": [], "pwned": None, "images": 0}
