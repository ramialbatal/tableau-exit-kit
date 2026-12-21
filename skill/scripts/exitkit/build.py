"""Stage 6: the documents of one Claude dashboard per Tableau dashboard
(DESIGN.md section 5, stage 6).

A Claude dashboard (the Data artifact type) is a store of documents:

    dash/meta            the title
    datasets/<id>        one live BigQuery query each, run with every viewer's
                         own access through Claude's BigQuery connector
    files/index.html     the page
    files/charts.js      the one drawing every chart uses

This module writes those documents as files. Claude writes them into the
dashboard unchanged, from the files, so the SQL never passes through Claude.

Only worksheets that passed stage 5 get a query. Each one that did not is a
card that says why, so nothing vanishes (DESIGN.md section 15).
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

from . import TOOL_VERSION, params as params_mod
from .errors import CATALOGUE

CONNECTOR = "Google Cloud BigQuery"
TOOL = "execute_sql_readonly"
NUMBER_TYPES = ("integer", "real", "decimal")
DATE_TYPES = ("date", "datetime", "timestamp")
CONTINUOUS = ("qk",)                    # Tableau's suffix for a continuous field
CHARTS_JS = Path(__file__).with_name("charts.js")
# The map files a page loads, by the kind of place: name in the dashboard -> source.
GEO_FILES = {"country": "geo-world.js", "us_state": "geo-us.js", "city": "geo-cities.js"}
OTHER_SHEETS = "Other sheets"


def dataset_id(name: str, taken: set) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()[:48] or "sheet"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    taken.add(out)
    return out


def _kind(t: str) -> str:
    return "number" if t in NUMBER_TYPES else "date" if t in DATE_TYPES else "text"


def chart_spec(ws_inv: dict, q: dict, source: str) -> dict:
    """Which chart: Tableau's own choice for the shelves, for the kinds this
    version draws (DESIGN.md section 12). Anything else is a table."""
    cols = q["columns"]
    dims = [c for c in cols if c["role"] == "dimension"]
    meas = [c for c in cols if c["role"] == "measure"]
    marks = {p["mark"] for p in ws_inv["panes"]}
    mark = marks.pop() if len(marks) == 1 else None
    on_rows = {f["name"] for f in ws_inv["rows"]["fields"] if f}
    spec = {"source": source, "label": ws_inv["title"] or ws_inv["name"],
            "columns": [{"name": c["alias"], "label": c["label"], "type": _kind(c["type"])} for c in cols]}

    if q.get("map"):
        return spec | map_spec(ws_inv, q)
    on_cols = {f["name"] for f in ws_inv["cols"]["fields"] if f}
    across = [m for m in meas if m["field"] in on_cols]
    up = [m for m in meas if m["field"] in on_rows]
    if len(across) == 1 and len(up) == 1 and mark in ("Automatic", "Circle", "Shape", "Square", None):
        # A measure on Columns against one on Rows: Tableau's scatter plot.
        colour = next((e["field"]["name"] for p in ws_inv["panes"] for e in p["encodings"]
                       if e["channel"] == "color" and e["field"]), None)
        by_field = {c["field"]: c for c in cols}
        c = by_field.get(colour)
        return spec | {"kind": "scatter", "x": across[0]["alias"], "y": up[0]["alias"],
                       "xLabel": across[0]["label"], "yLabel": up[0]["label"],
                       "color": c["alias"] if c and c["role"] == "dimension" else None,
                       "tips": [{"name": x["alias"], "label": x["label"], "type": _kind(x["type"])}
                                for x in cols]}
    if q.get("rows_only"):
        # One mark per row, not a scatter plot: its rows, as a table.
        return spec | {"kind": "table"}
    if not dims and len(meas) == 1 and mark in ("Automatic", "Text", None):
        return spec | {"kind": "kpi", "y": meas[0]["alias"], "yType": "number"}
    if not dims and len(meas) > 1 and mark in ("Automatic", "Text", None):
        # Several headline numbers, each with its own label.
        return spec | {"kind": "kpis", "panels": [
            {"kind": "kpi", "y": m["alias"], "yType": "number", "title": m["label"],
             "source": source, "label": m["label"], "columns": spec["columns"]} for m in meas]}
    if len(dims) == 1 and len(meas) > 1 and mark != "Text":
        # Several measures against one dimension: one panel per measure, each
        # on its own axis, as Tableau draws separate panes.
        panels = []
        for m in meas:
            sub = chart_spec(ws_inv, q | {"columns": [c for c in cols if c is dims[0] or c is m]}, source)
            if sub["kind"] == "table":
                return spec | {"kind": "table"}
            panels.append(sub | {"title": m["label"], "label": f"{spec['label']}: {m['label']}"})
        return spec | {"kind": "panels", "panels": panels}
    if len(dims) == 1 and len(meas) == 1 and mark != "Text":
        d, m = dims[0], meas[0]
        continuous = d["field"].rsplit(":", 1)[-1] in CONTINUOUS
        dkind = _kind(d["type"])
        if mark in ("Line", "Area") or (mark == "Automatic" and continuous and dkind in ("date", "number")):
            if dkind in ("date", "number"):
                return spec | {"kind": "line", "x": d["alias"], "y": m["alias"],
                               "xType": dkind, "yType": "number"}
        if mark in ("Bar", "Automatic"):
            if d["field"] in on_rows:
                return spec | {"kind": "hbar", "x": m["alias"], "y": d["alias"],
                               "xType": "number", "yType": "text"}
            return spec | {"kind": "bar", "x": d["alias"], "y": m["alias"],
                           "xType": "text", "yType": "number"}
    return spec | {"kind": "table"}


def map_spec(ws_inv: dict, q: dict) -> dict:
    """A map: its places (or latitude and longitude), what colour, size and
    labels show, and whether Tableau fills the places or draws points."""
    m = q["map"]
    by_field = {c["field"]: c for c in q["columns"]}

    def channel(name):
        for pane in ws_inv["panes"]:
            for e in pane["encodings"]:
                if e["channel"] == name and e["field"] and e["field"]["name"] in by_field:
                    return by_field[e["field"]["name"]]
        return None

    color, size, text = channel("color"), channel("size"), channel("text")
    if m["level"] == "xy" or m["mark"] in ("Circle", "Shape", "Square"):
        style = "points"
    elif m["mark"] == "Multipolygon":
        style = "filled"
    else:
        # Tableau's "Automatic": filled when colour shows a measure, as it
        # draws a filled map then; points otherwise.
        style = "filled" if color and color["role"] == "measure" and not size else "points"
    # The place is the tooltip's title; its other place columns (the country
    # of a US state) say nothing more, so they are left out.
    shown = {m.get("lat"), m.get("lon")} | {g["alias"] for g in m["geo"]}
    if m["level"] == "city":
        style = "points"        # a city is a point, as Tableau draws it
    context = {g["level"]: g["alias"] for g in m["geo"][1:] if g["level"] in ("country", "us_state")}
    return {"kind": "map", "level": m["level"], "style": style,
            "context": context, "defaults": m.get("defaults") or {},
            "geo": m["geo"][0]["alias"] if m["geo"] else None, "lat": m.get("lat"), "lon": m.get("lon"),
            "color": color["alias"] if color else None, "colorType": _kind(color["type"]) if color else None,
            "colorLabel": color["label"] if color else None,
            "size": size["alias"] if size else None,
            "text": text["alias"] if text else None, "textType": _kind(text["type"]) if text else None,
            "tips": [{"name": c["alias"], "label": c["label"], "type": _kind(c["type"])}
                     for c in q["columns"] if c["alias"] not in shown]}


def geo_file(level: str, countries=None) -> str:
    """The map file a page loads: the outlines and names as a script. For
    cities, those of the countries given."""
    from . import geo
    if level == "city":
        data = geo.city_subset(countries or [])
        return ("// Cities for Tableau Exit Kit: GeoNames (CC BY 4.0, geonames.org), from\n"
                "// geonamescache (MIT licence, Ramiro Gomez).\n"
                "window.TEK_GEO = window.TEK_GEO || {};\nwindow.TEK_GEO.city = "
                + json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + ";\n")
    data = geo.load(level)
    return ("// Map outlines and place names for Tableau Exit Kit. Natural Earth (public domain)\n"
            "// and US Census Bureau (public domain), as TopoJSON from world-atlas and us-atlas\n"
            "// (ISC licence, Mike Bostock).\n"
            f"window.TEK_GEO = window.TEK_GEO || {{}};\nwindow.TEK_GEO[{json.dumps(level)}] = "
            + json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + ";\n")


def _loader(ds_id: str, cols: list) -> str:
    """Turn BigQuery's answer into rows, numbers as numbers where no digit is lost."""
    nums = [c["alias"] for c in cols if c["type"] in NUMBER_TYPES]
    return (f"dash.loader({json.dumps(ds_id)}, {{\n"
            f"  description: 'Reads BigQuery\\'s answer into rows. Numbers become numbers unless a digit would be lost.',\n"
            f"  fn: async ({{answer, read}}) => {{\n"
            f"    const r = await read.bigquery(answer);\n"
            f"    const nums = {json.dumps(nums)};\n"
            f"    const data = r.data.map((row) => {{\n"
            f"      const o = {{...row}};\n"
            f"      for (const c of nums) {{\n"
            f"        const v = o[c];\n"
            f"        if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(+v)\n"
            f"            && (!/^-?\\d+$/.test(v) || Number.isSafeInteger(+v))) o[c] = +v;\n"
            f"      }}\n"
            f"      return o;\n"
            f"    }});\n"
            f"    return {{...r, data}};\n"
            f"  }},\n"
            f"}});\n")


def _card(spec: dict, draw: str, title: str, left_out: list | None = None, bill: str | None = None) -> str:
    """left_out: what the chart does not draw, each a line under it, such
    as a parameter on Tableau's Marks card (TEK-N016). bill: the line that
    says which project its query bills to, and what a run scans."""
    t = html.escape(title)
    notes = "".join(f'<p class="tek-note">Not drawn: {html.escape(x)}.</p>' for x in left_out or [])
    if bill:
        notes += f'<p class="tek-note tek-bill">{html.escape(bill)}</p>'
    if spec["kind"] in ("panels", "kpis"):
        # Each panel is a drawing of its own; its title is known now, so it
        # is in the HTML.
        cls = "tek-kpis" if spec["kind"] == "kpis" else "tek-panels"
        inner = "".join(f'<div class="tek-panel"><h4>{html.escape(p["title"])}</h4>'
                        + _body(p, f"{draw}p{i}") + "</div>"
                        for i, p in enumerate(spec["panels"], 1))
        return (f'<article class="tek-card" id="{draw}-card" data-embeddable>'
                f'<h3>{t}</h3><div class="{cls}">{inner}</div>{notes}</article>')
    return (f'<article class="tek-card" id="{draw}-card" data-embeddable>'
            f'<h3>{t}</h3>{_body(spec, draw)}{notes}</article>')


def _body(spec: dict, draw: str) -> str:
    attr = html.escape(json.dumps(spec, sort_keys=True), quote=True)
    src = html.escape(spec["source"])
    if spec["kind"] == "kpi":
        body = (f'<div class="tek-kpi dash-skeleton" data-draw="{draw}" data-chart="{attr}" '
                f'data-source="{src}" data-field="{html.escape(spec["y"])}" data-row="0">—</div>')
    elif spec["kind"] == "table":
        ths = "".join(f'<th data-field="{html.escape(c["name"])}">{html.escape(c["label"])}</th>'
                      for c in spec["columns"])
        body = (f'<div class="tek-table-wrap"><table class="tek-table" data-source="{src}">'
                f'<thead><tr>{ths}</tr></thead>'
                f'<tbody class="dash-skeleton" data-draw="{draw}" data-chart="{attr}"></tbody></table></div>')
    else:
        body = (f'<div class="tek-chart dash-skeleton" data-draw="{draw}" data-chart="{attr}" '
                f'data-source="{src}"></div>')
    return body


def left_out(inv: dict, sheet: str) -> list:
    """The parameters a sheet's Marks card holds, left out of its query
    (TEK-N016), as "<parameter> on <shelf>"."""
    return sorted({f["detail"] for f in inv["flags"] if f["code"] == "TEK-N016"
                   and f["scope"].get("kind") == "worksheet" and f["scope"].get("name") == sheet})


def _placeholder(name: str, reason: dict | None) -> str:
    why = html.escape(reason["message"]) if reason else "It was not migrated in this version."
    act = html.escape(reason["action"]) if reason else ""
    code = html.escape(reason["code"]) if reason else ""
    return (f'<article class="tek-card tek-missing"><h3>{html.escape(name)}</h3>'
            f'<p>Not migrated. {why} {act}</p><p class="tek-code">{code}</p></article>')


CSS = """
.tek-head p { color: var(--color-fg-muted); margin: 0 0 var(--cds-gap-lg); }
.tek-head h1 { font-family: var(--font-anthropic-serif); font-weight: 400; margin: 0 0 var(--cds-gap-xs); }
.tek-section h2 { font-size: var(--cds-font-size-heading); font-weight: var(--cds-font-weight-medium); margin: var(--cds-gap-lg) 0 var(--cds-gap-md); }
.tek-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: var(--cds-gap-md); }
.tek-card { background: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-lg); min-width: 0; }
.tek-card h3 { font-size: var(--cds-font-size-body); font-weight: var(--cds-font-weight-medium); margin: 0 0 var(--cds-gap-sm); }
.tek-chart { min-height: 260px; }
.tek-panel h4 { font-size: var(--cds-font-size-caption); font-weight: var(--cds-font-weight-medium); color: var(--color-fg-muted); margin: var(--cds-gap-sm) 0 0; }
.tek-kpis { display: flex; flex-wrap: wrap; gap: var(--cds-gap-lg); }
.tek-chart-box { position: relative; }
.tek-kpi { font-family: var(--font-anthropic-serif); font-weight: 400; font-size: 2.6rem; font-variant-numeric: tabular-nums; min-height: 3rem; }
.tek-table-wrap { overflow-x: auto; }
.tek-table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
.tek-table th, .tek-table td { text-align: left; padding: var(--cds-pad-xs) var(--cds-pad-sm); border-bottom: 1px solid var(--color-border-line); }
.tek-table .tek-num { text-align: right; }
.tek-tip { position: absolute; pointer-events: none; background: var(--cds-surface-popover); border: 1px solid var(--cds-border); box-shadow: var(--cds-shadow-popover); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); font-size: var(--cds-font-size-caption); white-space: nowrap; }
.tek-missing p { color: var(--color-fg-muted); margin: 0; }
.tek-code { font-size: var(--cds-font-size-caption); margin-top: var(--cds-gap-xs) !important; }
.tek-msg { color: var(--color-bad); margin: 0; }
.tek-filters { display: flex; flex-wrap: wrap; gap: var(--cds-gap-md); align-items: end; margin: 0 0 var(--cds-gap-md); }
.tek-filter { display: flex; flex-direction: column; gap: var(--cds-gap-xs); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); }
.tek-input { font: inherit; color: var(--color-fg); background-color: var(--color-bg); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); }
.tek-checks { position: relative; }
.tek-checks summary { list-style: none; cursor: pointer; min-width: 10rem; }
.tek-checks summary::-webkit-details-marker { display: none; }
.tek-checks-list { position: absolute; z-index: 5; max-height: 18rem; overflow-y: auto; min-width: 100%; background: var(--cds-surface-popover); border: 1px solid var(--cds-border); box-shadow: var(--cds-shadow-popover); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); }
.tek-check { display: flex; gap: var(--cds-gap-xs); align-items: center; color: var(--color-fg); white-space: nowrap; padding: 2px 0; }
.tek-head .tek-status { color: var(--color-fg); border-left: 3px solid var(--color-border-line); padding-left: var(--cds-pad-sm); }
.tek-legend { display: flex; flex-wrap: wrap; gap: var(--cds-gap-sm) var(--cds-gap-md); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); margin-top: var(--cds-gap-xs); }
.tek-legend span { display: inline-flex; align-items: center; gap: var(--cds-gap-xs); }
.tek-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; }
.tek-head .tek-bill { font-size: var(--cds-font-size-caption); }
.tek-note { font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); margin: var(--cds-gap-xs) 0 0; }
.tek-reset { font: inherit; color: var(--color-fg); background-color: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); cursor: pointer; }
"""


BLANK = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _js_value(v) -> str:
    return "true" if v is True else "false" if v is False else str(v)


def _controls(filters: list) -> str:
    """The page's filter bar: every choice known now is in the HTML."""
    if not filters:
        return ""
    out = []
    for f in filters:
        c, cap = f["control"], html.escape(f["caption"])
        typ = "number" if f["type"] in NUMBER_TYPES else f["type"]
        attrs = f'data-param="{f["blank"]}" data-type="{typ}" aria-label="{cap}"'
        if c["kind"] == "checks":
            boxes = "".join(f'<label class="tek-check"><input type="checkbox" value="{html.escape(v)}">'
                            f'<span>{html.escape(v)}</span></label>' for v in c["values"])
            out.append(f'<div class="tek-filter"><span>{cap}</span>'
                       f'<details class="tek-checks" {attrs}><summary class="tek-input">'
                       f'<span data-draw="pick-{f["blank"]}">—</span></summary>'
                       f'<div class="tek-checks-list">{boxes}</div></details></div>')
            continue
        if c["kind"] == "bound":
            typ_attr = {"date": "date", "datetime": "datetime-local"}.get(c["input"], "text")
            mode = ' inputmode="decimal"' if c["input"] == "number" else \
                ' step="1"' if c["input"] == "datetime" else ""
            out.append(f'<label class="tek-filter"><span>{cap}</span>'
                       f'<input type="{typ_attr}" class="tek-input"{mode} data-param="{f["blank"]}" '
                       f'data-type="bound" aria-label="{cap}" data-pattern="{html.escape(f["rule"]["pattern"])}">'
                       '</label>')
            continue
        if c["kind"] == "list":
            opts = "".join(f'<option value="{html.escape(_js_value(v))}">{html.escape(str(lab))}</option>'
                           for v, lab in zip(c["values"], c["labels"], strict=True))
            el = f'<select class="dash-select" {attrs}>{opts}</select>'
        elif c["kind"] == "number":
            lim = "".join(f' {k}="{c[k]}"' for k in ("min", "max", "step") if c.get(k) is not None)
            el = f'<input type="number" class="tek-input" {attrs}{lim}>'
        elif c["kind"] == "date":
            el = f'<input type="date" class="tek-input" {attrs}>'
        else:
            el = (f'<input type="text" class="tek-input" maxlength="100" {attrs} '
                  f'data-pattern="{html.escape(params_mod.FREE_TEXT)}">')
        out.append(f'<label class="tek-filter"><span>{cap}</span>{el}</label>')
    return ('<div class="tek-filters" id="filters">' + "".join(out)
            + '<button type="button" class="tek-reset">Reset</button></div>')


CONTROLS_JS = """
(function () {
  const controls = () => document.querySelectorAll('[data-param]');
  const boxes = (el) => [...el.querySelectorAll('input[type=checkbox]')];
  // A list of picks: none means every value, so every box shows ticked.
  const picks = (el) => {
    const v = dash.params()[el.dataset.param];
    return Array.isArray(v) ? v : [];
  };
  const show = () => controls().forEach((el) => {
    if (el.dataset.type === 'list') {
      const p = picks(el);
      boxes(el).forEach((b) => { b.checked = p.length === 0 || p.includes(b.value); });
      return;
    }
    const v = dash.params()[el.dataset.param];
    if (v !== undefined && v !== null && document.activeElement !== el) el.value = String(v);
  });
  controls().forEach((el) => {
    if (el.dataset.type !== 'list') return;
    dash.draw('pick-' + el.dataset.param, (span) => {
      const p = picks(el);
      span.textContent = p.length === 0 ? 'All' : p.length === 1 ? p[0] : p.length + ' selected';
    });
  });
  // Send a box's value. True when it was sent, or was already the value in
  // use; false when it is not a value its rule takes.
  const commit = (el) => {
    const t = el.dataset.type;
    const now = dash.params()[el.dataset.param];
    let v = el.value.trim();
    if (el.validity && !el.validity.valid) return false;
    // A date-and-time box leaves out the seconds when they are zero.
    if (el.type === 'datetime-local' && /T\\d\\d:\\d\\d$/.test(v)) v += ':00';
    if (t === 'bound') {                              // empty: no limit
      if (!new RegExp(el.dataset.pattern, 'u').test(v)) return false;
    } else {
      if (!v && el.tagName !== 'SELECT') return false; // a list's "(All)" is empty
      if (t === 'number') v = Number(v);
      else if (t === 'boolean') v = v === 'true';
      else if (el.dataset.pattern && !new RegExp(el.dataset.pattern, 'u').test(v)) return false;
    }
    if (v !== now) dash.setParams({ [el.dataset.param]: v });
    return true;
  };
  controls().forEach((el) => {
    if (el.dataset.type === 'list') {
      el.addEventListener('change', () => {
        const all = boxes(el);
        const p = all.filter((b) => b.checked).map((b) => b.value);
        if (p.length === 0) { show(); return; }       // one pick at least
        dash.setParams({ [el.dataset.param]: p.length === all.length ? [] : p });
      });
      return;
    }
    el.addEventListener('change', () => commit(el));
    // A phone's date picker gives whole dates as they are picked, and may
    // leave the box before it reports a change: send on input too, and on
    // leaving, send first and put the value in use back only if refused.
    if (el.type === 'date') el.addEventListener('input', () => commit(el));
    el.addEventListener('blur', () => { if (!commit(el)) show(); });
  });
  // A checklist closes on a tap or click outside it, and on Escape.
  const closeOthers = (keep) => document.querySelectorAll('details.tek-checks[open]')
    .forEach((d) => { if (d !== keep) d.open = false; });
  document.addEventListener('pointerdown', (e) => {
    closeOthers(e.target.closest ? e.target.closest('details.tek-checks') : null);
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeOthers(null); });
  document.querySelectorAll('.tek-reset').forEach((b) => b.addEventListener('click', () => {
    dash.resetParams();
    show();
  }));
  show();
})();
"""


def card_filters(queries: dict, checks: dict) -> tuple[dict, dict]:
    """Tableau's filter cards as dashboard filters: blank -> filter, for each
    card whose values were read, and blank -> reason for each kept at its
    saved picks."""
    read = checks.get("controls") or {}
    cards = {}
    for w in sorted(queries["worksheets"], key=lambda w: w["name"]):
        for c in w.get("controls") or []:
            cards.setdefault(c["blank"], c)
    ok, kept = {}, {}
    for b, c in sorted(cards.items()):
        if c.get("kind") == "range":
            # Two boxes, "from" and "to". The rule is a plain number or date,
            # or empty for no limit on that side.
            word = {"date": "date", "datetime": "date and time"}.get(c["type"], "number")
            for blank, end, value in zip(c["blanks"], ("from", "to"), c["default"], strict=True):
                ok[blank] = {"blank": blank, "name": f"{c['label']} {end}",
                             "caption": f"{c['label']} {end}", "type": "bound", "default": value,
                             "rule": {"pattern": c["pattern"],
                                      "description": f"Any {word}, or none for no limit"},
                             "control": {"kind": "bound", "input": c["type"]}}
            continue
        got = read.get(b) or {}
        if "values" not in got:
            reason = got.get("reason") or {"message": "Its values were not read."}
            kept[b] = f"{c['label']}: {reason['message']} {reason.get('detail') or ''}".strip()
            continue
        values = got["values"]
        f = {"blank": b, "name": c["label"], "caption": c["label"], "type": "string"}
        if c["one"] and c.get("all") is False:
            # A page: one value, always.
            ok[b] = f | {"default": c["default"], "rule": {"enum": values},
                         "control": {"kind": "list", "values": values, "labels": values}}
        elif c["one"]:
            # One pick, or "" for every value, as Tableau's "(All)".
            ok[b] = f | {"default": c["default"], "rule": {"enum": [""] + values},
                         "control": {"kind": "list", "values": [""] + values,
                                     "labels": ["(All)"] + values}}
        else:
            # Several picks; none means every value.
            ok[b] = f | {"type": "list", "default": c["default"],
                         "rule": {"type": "array", "items": {"enum": values},
                                  "minItems": 0, "maxItems": len(values)},
                         "control": {"kind": "checks", "values": values}}
    return ok, kept


def bill_line(c: dict, limits: dict) -> str:
    """One query's billing, in words, for its card and the report."""
    from .checks import cost_usd, cost_words, size_words
    return (f"Bills to {c['billing_project']}. One run scans {size_words(c.get('bytes'))} "
            f"at the saved filter values, {cost_words(cost_usd(c.get('bytes'), limits))} "
            "at BigQuery's on-demand price.")


def billing_words(cost: dict) -> str:
    """Opening the page: what it scans, per billing project."""
    from .checks import cost_words, size_words
    parts = [f"{p['project']} {size_words(p['bytes'])} ({cost_words(p['cost_usd'])})"
             for p in cost.get("projects") or []]
    if not parts:
        return ""
    return (f"Opening the dashboard runs each chart's query once, about {size_words(cost['bytes'])} "
            f"scanned at the saved filter values, {cost_words(cost['cost_usd'])} at BigQuery's "
            f"on-demand price of ${cost['price_per_tib_usd']:g} per TiB. Billed by project: "
            + "; ".join(parts) + ".")


def build(inv: dict, queries: dict, checks: dict, project: str | None = None, cat: dict | None = None,
          status: str | None = None) -> dict:
    """One plan per Claude dashboard: its title and its documents. status is
    stage 7's, once it has run: every status but "verified" is one line under
    the title, so a viewer sent the link knows what the numbers are.

    Each query runs and bills in its own project, the one stage 5 checked it
    in (checks.json). project is only for a checks.json from before 0.3.4,
    which has none."""
    from .verify import SHOWN
    from .checks import DEFAULT_LIMITS, control_defaults, cost_per_open, default_values
    from .errors import BugError
    limits = checks.get("limits") or DEFAULT_LIMITS
    filters, kept = params_mod.filters(inv, cat) if cat else ({}, {})
    cards, kept_cards = card_filters(queries, checks)
    filters, kept = filters | cards, kept | kept_cards
    plan_defaults = (default_values(inv, cat) if cat else {}) | control_defaults(queries)
    ws_inv = {w["name"]: w for w in inv["worksheets"]}
    q_by = {w["name"]: w for w in queries["worksheets"]}
    c_by = {w["name"]: dict(w, billing_project=w.get("billing_project") or project)
            for w in checks["worksheets"]}
    passed = {n for n, c in c_by.items() if c["status"] == "passed"}
    if any(not c_by[n]["billing_project"] for n in passed):
        raise BugError("TEK-B002", "a query that passed with no billing project")
    cost = cost_per_open(list(c_by.values()), limits)

    groups = []
    on_a_dashboard = set()
    for db in sorted(inv["dashboards"], key=lambda d: d["name"]):
        names = []
        for z in db["zones"]:
            if z["type"] == "worksheet" and z.get("name") and z["name"] not in names:
                names.append(z["name"])
        on_a_dashboard |= set(names)
        groups.append((db["name"], names))
    loose = sorted(n for n, w in ws_inv.items() if n not in on_a_dashboard and not w["hidden"])
    if loose:
        groups.append((OTHER_SHEETS if groups else inv["source"].get("file", "Workbook"), loose))

    title = re.sub(r"\.(twbx?|tds)$", "", inv["source"].get("file") or "Workbook").replace("_", " ")
    taken, datasets, sections, used = set(), {}, [], {}
    section_ids: set = set()
    used_filters: set = set()
    draw_n = 0
    levels: set = set()
    city_countries: set = set()
    for gname, names in groups:
        cards = []
        for n in names:
            if n in passed:
                if n not in used:
                    ds_id = dataset_id(n, taken)
                    # The SQL as compiled. Stage 5 ran it with every blank at
                    # its saved value, which is what the page sends first. A
                    # parameter that cannot be a dashboard filter is written
                    # in at that value; the others keep their blank and rule.
                    q = q_by[n]
                    blanks = sorted(set(BLANK.findall(q["sql"])))
                    fixed = {b: plan_defaults[b] for b in blanks if b not in filters and b in plan_defaults}
                    # Only those: the filters' blanks stay for the page.
                    run_sql = BLANK.sub(lambda m: fixed.get(m.group(1), m.group(0)), q["sql"])
                    if BLANK.search(run_sql) and not all(b in filters for b in BLANK.findall(run_sql)):
                        run_sql = c_by[n]["run_sql"]
                    live = sorted(set(BLANK.findall(run_sql)))
                    datasets[ds_id] = {
                        "title": n,
                        "description": f"The query for the Tableau worksheet “{n}”, migrated by Tableau Exit Kit.",
                        "source": {"kind": "call", "connector": CONNECTOR, "tool": TOOL,
                                   "args": {"projectId": c_by[n]["billing_project"], "query": run_sql}},
                        "langs": {"query": "sql"},
                    }
                    if live:
                        datasets[ds_id]["source"]["rules"] = {b: filters[b]["rule"] for b in live}
                        used_filters.update(live)
                    used[n] = (ds_id, q)
                ds_id, q = used[n]
                draw_n += 1
                spec = chart_spec(ws_inv[n], q, ds_id)
                if spec["kind"] == "map":
                    # Points and cities are drawn on the world's outlines.
                    levels.add("country" if spec["level"] in ("xy", "city") else spec["level"])
                    if spec["level"] == "city":
                        levels.add("city")
                        if "us_state" in spec["context"]:
                            levels.add("us_state")      # the names of a row's state
                        city_countries.update(c_by[n].get("map_countries") or [])
                        if spec.get("defaults", {}).get("country"):
                            city_countries.add(spec["defaults"]["country"])
                cards.append(_card(spec, f"c{draw_n}", ws_inv[n]["title"] or n, left_out(inv, n),
                                   bill_line(c_by[n], limits)))
            else:
                reason = (c_by.get(n) or {}).get("reason") or (q_by.get(n) or {}).get("reason")
                if reason is None and n in ws_inv and ws_inv[n]["blocking"]:
                    code = ws_inv[n]["blocking"][0]
                    reason = {"code": code, "message": CATALOGUE[code].message,
                              "action": CATALOGUE[code].action}
                cards.append(_placeholder(n, reason))
        sid = "s-" + dataset_id(gname, section_ids)
        sections.append(f'<section class="tek-section" id="{sid}"><h2>{html.escape(gname)}</h2>'
                        f'<div class="tek-grid">{"".join(cards)}</div></section>')

    loaders = "".join(_loader(ds_id, q["columns"])
                      for ds_id, q in sorted(used.values(), key=lambda v: v[0]))
    bar = [filters[b] for b in sorted(used_filters, key=lambda b: filters[b]["caption"].lower())]
    page = (
        '<meta name="dash-one-writer">\n<meta name="dash-form" content="dashboard">\n'
        f"<style>{CSS}</style>\n"
        f'<header class="tek-head"><h1>{html.escape(title)}</h1>'
        f"<p>Migrated from the Tableau workbook {html.escape(inv['source'].get('file') or '')}. "
        "Each chart runs live on BigQuery, with each viewer’s own access.</p>"
        + (f'<p class="tek-bill">{html.escape(billing_words(cost))}</p>' if cost["projects"] else "")
        + (f'<p class="tek-status" id="status">{html.escape(SHOWN[status or "unverified"])}</p>'
           if (status or "unverified") in SHOWN else "")
        + "</header>\n"
        + _controls(bar) + "\n"
        + "\n".join(sections)
        + f"\n<script>\n{loaders}</script>\n"
        + "".join(f'<script src="{GEO_FILES[lv]}"></script>\n' for lv in sorted(levels))
        + "<script src=\"charts.js\"></script>\n"
        + (f"<script>{CONTROLS_JS}</script>\n" if bar else "")
    )

    docs = {"dash/meta": {"title": title}, "files/index.html": {"text": page},
            **({"dash/params": {b: filters[b]["default"] for b in sorted(used_filters)}} if used_filters else {}),
            "files/charts.js": {"text": CHARTS_JS.read_text(encoding="utf-8")},
            **{f"files/{GEO_FILES[lv]}": {"text": geo_file(lv, city_countries)} for lv in sorted(levels)}}
    for ds_id, body in datasets.items():
        docs[f"datasets/{ds_id}"] = body
    hashes = {p: "sha256:" + hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
              for p, d in docs.items()}
    outcome = {n: ("migrated" if n in passed and any(n in names for _, names in groups)
                   else "placeholder" if any(n in names for _, names in groups) else "skipped")
               for n in ws_inv}
    return {"tool_version": TOOL_VERSION, "title": title, "documents": docs, "hashes": hashes,
            "outcomes": outcome,
            "datasets": {n: used[n][0] for n in sorted(used)},
            "billing": {n: c_by[n]["billing_project"] for n in sorted(used)},
            "cost_per_open": cost,
            "sections": [{"name": g, "worksheets": names} for g, names in groups],
            "filters": [{"caption": filters[b]["caption"], "blank": b, "rule": filters[b]["rule"]}
                        for b in sorted(used_filters)],
            "kept_at_saved_value": kept,
            "summary": {k: list(outcome.values()).count(k) for k in ("migrated", "placeholder", "skipped")}
                       | {"total": len(outcome)}}
