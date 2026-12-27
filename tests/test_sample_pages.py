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
FLOOR = 1265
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
