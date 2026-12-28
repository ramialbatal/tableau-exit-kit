// Tableau Exit Kit: one drawing for every migrated chart.
// Each chart is an element with data-draw and a data-chart spec written by
// the builder (build.py, chart_spec): {source, kind, label, ...}. What the data
// decides is drawn here; every word known at build time is in the HTML.
(function () {
  const SPECS = new Map();
  document.querySelectorAll('[data-chart]').forEach((el) => {
    SPECS.set(el.dataset.draw, { ...JSON.parse(el.dataset.chart), card: el.dataset.draw });
  });

  const num = d3.format(',.2~f');
  const short = d3.format('.3~s');
  const big = (v) => short(v).replace('G', 'B').replace('k', 'K');
  const tiny = d3.format('.2~r');
  const fmt = (v, type) => {
    if (v === null || v === undefined || v === '') return 'Null';
    if (type === 'number') return v && Math.abs(v) < 0.01 ? tiny(v) : num(v);
    if (type === 'date' && v instanceof Date) return d3.utcFormat('%Y-%m-%d')(v);
    return String(v);
  };
  // --- how values are written and ordered (looks.py) -------------------------

  // A number in Tableau's format: f is its sections, for numbers, below zero
  // and zero. dec: the axis's own number of decimals. compact: 1.2M, not
  // 1,200,000, keeping what the format writes around the number.
  function written(f, v, dec, compact) {
    if (typeof v !== 'number') return String(v);
    let k = f[0], n = v, sign = '';
    if (v === 0 && f[2]) k = f[2];
    if (v < 0) { n = -v; if (f[1]) k = f[1]; else sign = '-'; }
    if (k.int === undefined) return k.pre;
    // Moved by powers of ten in decimal, so 0.285 is 28.5%, not 28.4999%.
    const move = (x, by) => { const [a, e] = String(x).split('e'); return +`${a}e${(+e || 0) + by}`; };
    const x = move(n, k.scale);
    const hi = dec === undefined ? k.hi : dec, lo = dec === undefined ? k.lo : dec;
    let t = compact ? big(x) : move(Math.round(move(x, hi)), -hi).toFixed(hi);
    if (!compact && +t === 0 && v < 0) return written(f.slice(0, 1), 0, dec);      // never "-0"
    if (!compact && !t.includes('e')) {
      let [a, b = ''] = t.split('.');
      while (b.length > lo && b.endsWith('0')) b = b.slice(0, -1);
      a = a.padStart(k.int, '0');
      if (k.group) a = a.replace(/\B(?=(\d{3})+$)/g, ',');
      t = b ? `${a}.${b}` : a;
    }
    return sign + k.pre + t + k.post;
  }
  // The key a saved value is known by (looks.py, _key).
  const keyOf = (v, c) => (v === null || v === undefined ? '\u0000'
    : c.type === 'number' && v !== '' && Number.isFinite(+v) ? String(+v)
      : c.type === 'date' ? String(v).replace('T', ' ').replace(/ 00:00:00(\.0+)?( UTC|Z)?$/, '') : String(v));
  const renamed = (v, c) => { const x = (c.names || []).find((n) => n[0] === keyOf(v, c)); return x && x[1]; };
  // A measure's value, and any column's.
  const value = (v, c) => (v === null || v === undefined || v === '' ? 'Null' : c.names && renamed(v, c) ? renamed(v, c)
    : c.fmt && typeof v === 'number' ? written(c.fmt, v) : c.type === 'date' ? word(v, c) : fmt(v, c.type));
  const cell = (v, c) => (c.dim ? word(v, c) : value(v, c));

  // The rows in the sheet's order: by each field in turn, the outermost
  // first. s.rank has the order of a field's values where it is the same
  // everywhere, for legends.
  function arrange(rows, s, sums = []) {
    s.rank = {};
    s.sorted = null;
    const every = rows.concat(sums);
    if (!s.order) {
      // In the query's own order: a total goes after the rows it is over.
      return sums.length ? every.slice().sort((a, b) => { for (const n of s.totals.dims) { const d = ordered(a[n], b[n]); if (d) return d; } return 0; }) : every;
    }
    const cols = new Map(s.columns.map((c) => [c.name, c]));
    const last = (f, n) => (a, b) => (isSum(a[n]) || isSum(b[n]) ? ordered(a[n], b[n]) : f(a, b));
    const steps = s.order.map((o) => {
      const c = cols.get(o.name);
      const own = (a, b) => ordered(a[o.name], b[o.name]);
      if (o.list) {
        const at = new Map(o.list.map((k, i) => [k, i]));
        const of = (r) => at.get(keyOf(r[o.name], c)) ?? o.list.length;
        return (a, b) => of(a) - of(b) || own(a, b);        // new values last
      }
      if (o.by) {
        const key = (r) => [...o.within, o.name].map((n) => idOf(r[n])).join('\u0001');
        const sums = new Map();
        rows.forEach((r) => {
          const v = r[o.by], k = key(r), was = sums.get(k);
          if (typeof v !== 'number') return;
          sums.set(k, was === undefined ? v : o.agg === 'max' ? Math.max(was, v) : o.agg === 'min' ? Math.min(was, v) : was + v);
        });
        return (a, b) => {
          const x = sums.get(key(a)), y = sums.get(key(b));
          if (x === undefined || y === undefined) return (x === undefined) - (y === undefined) || own(a, b);
          return (o.desc ? y - x : x - y) || own(a, b);
        };
      }
      const seen = o.shown ? (a, b) => (idOf(a[o.name]) === idOf(b[o.name]) ? 0
        : a[o.name] === null ? -1 : b[o.name] === null ? 1 : word(a[o.name], c).localeCompare(word(b[o.name], c))) : own;
      return o.desc ? (a, b) => -seen(a, b) : seen;
    }).map((f, i) => last(f, s.order[i].name));
    s.order.forEach((o, i) => {
      if (!o.list && !o.by && !o.desc && !o.shown) return;
      if (o.within && o.within.length) return;
      const one = new Map(rows.map((r) => [idOf(r[o.name]), r]));
      s.rank[o.name] = new Map([...one.entries()].sort((a, b) => steps[i](a[1], b[1])).map(([id], n) => [id, n]));
    });
    // The same order by some of the fields only: a crosstab's sides.
    s.sorted = (names) => {
      const some = names.map((n) => steps[s.order.findIndex((o) => o.name === n)]);
      return every.slice().sort((a, b) => { for (const f of some) { const d = f(a, b); if (d) return d; } return 0; });
    };
    return every.slice().sort((a, b) => { for (const f of steps) { const d = f(a, b); if (d) return d; } return 0; });
  }
  // The rows that are totals, with what Tableau writes for the names they are
  // over. "Total using" is worked out here, over the marks.
  function summed(rows, sums, T) {
    if (!rows.length) return [];
    const how = { sum: d3.sum, avg: d3.mean, min: d3.min, max: d3.max };
    return sums.map((r) => {
      const out = { ...r, [SUM]: r[T.name] }, off = (n) => Math.floor(r[T.name] / 2 ** T.dims.indexOf(n)) % 2 === 1;
      T.sides.forEach((side) => { let first = true; side.forEach(([n, text]) => { if (off(n)) { out[n] = SUM + (first ? text : ''); first = false; } }); });
      const under = T.using && rows.filter((q) => T.dims.every((n) => off(n) || idOf(q[n]) === idOf(r[n])));
      Object.entries(T.using || {}).forEach(([n, f]) => { out[n] = how[f](under, (q) => q[n]) ?? null; });
      return out;
    });
  }
  const byRank = (rank) => (a, b) => (rank ? rank.get(idOf(a)) - rank.get(idOf(b)) : ordered(a, b));

  // A date and time with no zone is read as it is written, never as the
  // reader's own zone: the axis writes it back in UTC.
  const parseDate = (v) => {
    if (typeof v !== 'string') return v;
    if (v.length === 10) return d3.isoParse(v + 'T00:00:00Z');
    return d3.isoParse(v.replace(' ', 'T') + (/(Z|[+-]\d\d:?\d\d)$/.test(v) ? '' : 'Z'));
  };

  // The width of each label as it will be drawn, measured in the page.
  // Falls back to an estimate where the page cannot measure (a hidden tab).
  function measure(el, texts) {
    const svg = d3.select(el).append('svg').attr('width', 0).attr('height', 0)
      .style('position', 'absolute').style('visibility', 'hidden');
    const t = svg.append('text').style('font-size', 'var(--cds-font-size-caption)')
      .style('font-family', 'var(--font-anthropic-sans)');
    const out = texts.map((x) => {
      t.text(x);
      const w = t.node().getComputedTextLength();
      return w > 0 ? w : x.length * 7.5;
    });
    svg.remove();
    return out;
  }

  // A label cut to fit max pixels, with an ellipsis. The tooltip has it whole.
  function fit(el, text, max) {
    if (measure(el, [text])[0] <= max) return text;
    let lo = 0, hi = text.length;
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (measure(el, [text.slice(0, mid) + '…'])[0] <= max) lo = mid; else hi = mid - 1;
    }
    return text.slice(0, Math.max(1, lo)) + '…';
  }

  function state(el, d) {
    if (d.status === 'ok') { el.classList.remove('dash-skeleton'); return true; }
    if (d.status === 'loading') { el.classList.add('dash-skeleton'); return false; }
    el.classList.remove('dash-skeleton');
    const text = d.status === 'error' ? 'This chart did not load.' : '—';
    let msg;
    if (el.tagName === 'TBODY') {
      const tr = document.createElement('tr');
      msg = document.createElement('td');
      msg.colSpan = 99;
      tr.appendChild(msg);
      el.replaceChildren(tr);
    } else {
      msg = document.createElement('p');
      el.replaceChildren(msg);
    }
    msg.className = 'tek-msg';
    msg.textContent = text;
    return false;
  }

  // A tooltip that follows the mouse, and opens on a tap on a phone: a tap
  // shows it, and stays until the next tap elsewhere in the chart (on touch
  // screens the pointer "leaves" as soon as the finger lifts).
  function tooltip(box, s) {
    const t = document.createElement('div');
    t.className = 'tek-tip';
    t.hidden = true;
    box.appendChild(t);
    let shownBy = null;
    box.addEventListener('pointerdown', (ev) => { if (ev !== shownBy) t.hidden = true; });
    return {
      // what: a text, or elements. ev: a pointer event, or a place in the box.
      show(ev, what) {
        if (s.tip === false) return;        // switched off in Tableau
        const r = box.getBoundingClientRect();
        shownBy = ev;
        t.replaceChildren(...(Array.isArray(what) ? what : [what]));
        t.hidden = false;
        const x = 'clientX' in ev ? ev.clientX - r.left : ev.x;
        const y = 'clientY' in ev ? ev.clientY - r.top : ev.y;
        // Beside the pointer, on the side that has room.
        const w = t.offsetWidth, h = t.offsetHeight;
        t.style.left = Math.max(0, x + 14 + w <= r.width ? x + 14 : Math.min(x - 14 - w, r.width - w)) + 'px';
        t.style.top = (y + 14 + h <= r.height ? y + 14 : Math.max(0, y - 14 - h)) + 'px';
      },
      hide(ev) { if (!ev || ev.pointerType !== 'touch') t.hidden = true; },
    };
  }

  // --- click to filter (clicks.py) ---
  // A value as a query's blank takes it: a text in hexadecimal.
  const sent = (v, type) => (v === null || v === undefined ? 'null'
    : type === 'text' ? '=' + [...new TextEncoder().encode(String(v))].map((b) => b.toString(16).padStart(2, '0')).join('')
      : type === 'date' ? String(v).slice(0, 10)
        : type === 'time' ? String(v).replace(' ', 'T').replace(/( UTC|Z|\+00(:?00)?)$/, '') : String(v));
  const params = () => (dash.params ? dash.params() : {});
  // What is chosen on this chart: whether a mark is part of it, or null for
  // nothing. A mark is a row, and the fields it stands for (none: all).
  const choice = (s) => {
    if (!s.picks) return null;
    const now = params(), on = Object.entries(s.picks.fields).filter(([, [b]]) => now[b]);
    return on.length ? (r, names) => on.every(([n, [b, type]]) => (!names || names.has(n)) && !isSum(r[n]) && sent(r[n], type) === now[b]) : null;
  };
  // A click on a mark, or on nothing (no row). The same again, or nothing,
  // lets go, unless Tableau keeps the filter then.
  const pick = (s, r, names) => {
    const now = params(), all = Object.entries(s.picks.fields);
    const next = Object.fromEntries(all.map(([n, [b, type]]) => [b, r && (!names || names.has(n)) && !isSum(r[n]) ? sent(r[n], type) : '']));
    const none = Object.values(next).every((v) => !v), same = all.every(([, [b]]) => (now[b] || '') === next[b]);
    if (none ? same || s.picks.keep : same && s.picks.keep) return;
    if (same) Object.keys(next).forEach((b) => { next[b] = ''; });
    dash.setParams(next);
    const to = !none && !same && s.picks.go && document.getElementById(s.picks.go);
    if (to) to.scrollIntoView({ behavior: 'smooth' });
  };
  const FAINT = 0.25;

  // --- highlighting (clicks.py, lights) ---
  // What is lit on each chart: by the pointer, by a legend, by a click. Each
  // is a map, card -> [[column, its values]...], and the first there is counts.
  const LIT = { hover: new Map(), legend: new Map(), select: new Map() }, LAST = {}, PAINT = new Map();
  const glow = (how, next, last) => {
    if (LAST[how] === last) return;
    const cards = new Set([...LIT[how].keys(), ...next.keys()]);
    LIT[how] = next;
    LAST[how] = last;
    cards.forEach((c) => { if (PAINT.has(c)) PAINT.get(c)(); });
  };
  // Lights the values of a mark, or nothing (no row).
  const shine = (how, s, r, names, again = how === 'select') => {
    const to = s.lights && s.lights[how], next = new Map();
    if (!to) return;
    if (r) {
      Object.entries(to).forEach(([card, pairs]) => {
        const by = pairs.filter(([n]) => n in r && (!names || names.has(n)) && !isSum(r[n])).map(([n, m]) => [m, new Set([idOf(r[n])])]);
        if (by.length) next.set(card, by);
      });
    }
    const last = next.size ? JSON.stringify([s.card, r, names && [...names]]) : undefined;
    // The same mark clicked again lets go.
    if (again && last === LAST[how]) glow(how, new Map()); else glow(how, next, last);
  };
  // A finger cannot point: it "leaves" as soon as it lifts, and moves to
  // scroll. So the pointer lights by passing (hover_), a finger by a tap
  // (press), which stays until the same tap again or one on an empty place.
  // A click does not say what made it in every browser; the press before does.
  let finger = false;
  document.addEventListener('pointerdown', (ev) => { finger = ev.pointerType === 'touch'; }, true);
  const hover_ = (ev, s, r, names) => { if (ev.pointerType !== 'touch') shine('hover', s, r, names); };
  const press = (s, r, names) => { if (finger) shine('hover', s, r, names, true); };
  // A legend lights its values on the other charts its own chart's marks do.
  const shineKeys = (s, field, ids) => {
    const next = new Map();
    Object.values(s.lights || {}).forEach((to) => Object.entries(to).forEach(([card, pairs]) => {
      const by = pairs.filter(([n]) => n === field).map(([, m]) => [m, ids]);
      if (ids && by.length && card !== s.card) next.set(card, by);
    }));
    glow('legend', next, next.size ? JSON.stringify([s.card, field, [...ids]]) : undefined);
  };
  // Whether a mark is to be seen, by what is lit here, else by what is chosen
  // here; null for all. As in "choice", a mark may stand for some fields only.
  const bright = (s) => {
    const by = Object.values(LIT).map((m) => m.get(s.card)).find(Boolean);
    return by ? (r, names) => by.every(([n, ids]) => !(n in r) || (names && !names.has(n)) || ids.has(idOf(r[n]))) : choice(s);
  };
  // Runs a chart's own light now, and each time what is lit there changes.
  const lit = (s, paint) => { PAINT.set(s.card, paint); paint(); };
  // A click on a mark, or on nothing: all it does.
  const tap = (s, r, names) => { shine('select', s, r, names); if (s.picks) pick(s, r, names); };
  const taps = (s) => Boolean(s.picks || (s.lights && s.lights.select));
  // Whether a field's names answer: some action has the field.
  const answers = (s, field) => Boolean((s.picks && s.picks.fields[field])
    || Object.values(s.lights || {}).some((to) => Object.values(to).some((pairs) => pairs.some(([n]) => n === field))));
  document.querySelectorAll('.tek-reset').forEach((b) => b.addEventListener('click', () => glow('select', new Map())));

  function kpi(el, s, rows) {
    if (!rows.length || !s.says) { el.textContent = rows.length ? value(rows[0][s.y], s.val) : '—'; return; }
    // The author's words, each as large beside the others as in Tableau.
    const top = d3.max(s.says, (p) => p.size || 9);
    el.replaceChildren(...s.says.map((p) => {
      const x = document.createElement('span');
      x.textContent = piece(p, s, rows[0]);
      x.style.fontSize = Math.max(0.35, (p.size || 9) / top) + 'em';
      return x;
    }));
  }

  // A total has no colour from a number, unless the author chose to include it.
  const inScale = (s, rows) => (s.totals && !s.totals.coloured ? rows.filter((r) => !(SUM in r)) : rows);
  const plainSum = (s, r) => SUM in r && s.tint && s.tint.ramp && !s.totals.coloured;
  function table(el, s, rows) {
    // Its numbers in the marks' colour, or on it in a highlight table.
    const t = s.tint;
    const sh = t && t.ramp && shades(t.ramp, inScale(s, rows).map((r) => r[t.name]));
    const by = t && !sh && colours(t, rows.map((r) => r[t.name]));
    const tone = (r) => (sh ? sh.of(r[t.name]) : by ? by.get(keyOf(r[t.name], t)) : s.paint);
    let last = null;
    el.replaceChildren(...rows.map((r) => {
      const tr = document.createElement('tr');
      // A name on the left is written once for the rows under it.
      let same = last !== null;
      const before = last;
      last = r;
      s.columns.forEach((c, n) => {
        const td = document.createElement('td');
        same = same && n < (s.once || 0) && idOf(before[c.name]) === idOf(r[c.name]);
        td.textContent = same ? '' : cell(r[c.name], c);
        if (same) td.setAttribute('aria-label', cell(r[c.name], c));
        if (c.type === 'number' && !c.names && !c.unit) td.className = 'tek-num';
        if (!c.dim && (t || s.paint) && !plainSum(s, r)) {
          td.style[t && t.fill ? 'background' : 'color'] = tone(r);
          if (t && t.fill) td.style.color = inkOf(tone(r));
        }
        tr.appendChild(td);
      });
      return tr;
    }));
    lit(s, () => { const on = bright(s); [...el.rows].forEach((tr, i) => { tr.style.opacity = !on || on(rows[i]) ? '' : FAINT; }); });
    if (!s.picks && !s.lights) return;
    if (taps(s)) [...el.rows].forEach((tr) => { tr.style.cursor = 'pointer'; });
    // The table's body stays from one drawing to the next: one handler.
    const at = (ev, then) => {
      const td = ev.target.closest('td'), n = td ? td.cellIndex : 0;
      if (td) then(rows[td.parentElement.sectionRowIndex], n < (s.once || 0) ? new Set(s.columns.slice(0, n + 1).map((c) => c.name)) : undefined);
      return Boolean(td);
    };
    el.onclick = (ev) => at(ev, (r, names) => { tap(s, r, names); press(s, r, names); }) || press(s);
    el.onpointermove = (ev) => at(ev, (r, names) => hover_(ev, s, r, names));
    el.onpointerleave = (ev) => hover_(ev, s);
  }

  // --- bars, lines and pies ---------------------------------------------------

  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'];
  const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const SVG_TEXT = { size: 'var(--cds-font-size-caption)', ink: 'var(--cds-text-secondary)' };
  const utc = { year: d3.utcFormat('%Y'), month: d3.utcFormat('%B %Y'), day: d3.utcFormat('%B %-d, %Y') };

  // A category's or a date's value in words: a month's number as its name, a
  // month's first day as "March 2025", as Tableau does. A year stays 2025.
  function word(v, c) {
    if (isSum(v)) return v.slice(1);
    const given = c.names && renamed(v, c);
    if (given) return given;
    if (v === null || v === undefined || v === '') return 'Null';
    if (c.unit === 'month' && MONTHS[v - 1]) return MONTHS[v - 1];
    if (c.unit === 'weekday' && DAYS[v - 1]) return DAYS[v - 1];
    if (c.unit === 'quarter') return `Q${v}`;
    if (c.type === 'date') {
      const d = parseDate(v);
      if (!(d instanceof Date) || Number.isNaN(+d)) return String(v);
      if (c.unit === 'year') return utc.year(d);
      if (c.unit === 'quarter-year') return `${utc.year(d)} Q${Math.floor(d.getUTCMonth() / 3) + 1}`;
      if (c.unit === 'month-year') return utc.month(d);
      const clock = +d % 86400000 ? d3.utcFormat(+d % 60000 ? ' %H:%M:%S' : ' %H:%M')(d) : '';
      return utc.day(d) + clock;
    }
    if (c.fmt && typeof v === 'number') return written(c.fmt, v);
    if (c.type === 'number' && !Number.isInteger(v)) return fmt(v, 'number');
    return String(v);
  }
  // The same on an axis, where room is short: "Mar 2025".
  // --- trend lines: least squares, as Tableau's models ---
  // How likely a value below x is, of a beta distribution (a continued fraction).
  const lnGamma = (z) => { const y = z + 7.5; return (z + 0.5) * Math.log(y) - y + Math.log(Math.sqrt(2 * Math.PI) / z * [676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7].reduce((s, c, i) => s + c / (z + i + 1), 0.99999999999980993)); };
  const betaBelow = (x, a, b) => {
    if (x <= 0 || x >= 1) return x <= 0 ? 0 : 1;
    if (x > (a + 1) / (a + b + 2)) return 1 - betaBelow(1 - x, b, a);
    let c = 1, d = 1 - (a + b) * x / (a + 1), h;
    d = 1 / (d || 1e-30); h = d;
    for (let m = 1; m < 300; m += 1) {
      const was = h;
      [m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))].forEach((n) => { d = 1 / (1 + n * d || 1e-30); c = 1 + n / c || 1e-30; h *= c * d; });
      if (Math.abs(h - was) < 1e-14 * Math.abs(h)) break;
    }
    return h * Math.exp(lnGamma(a + b) - lnGamma(a) - lnGamma(b) + a * Math.log(x) + b * Math.log(1 - x)) / a;
  };
  // How many deviations 95% of the cases are within.
  const within95 = (df) => { let lo = 0, hi = 700; for (let i = 0; i < 60; i += 1) { const t = (lo + hi) / 2; if (betaBelow(df / (df + t * t), df / 2, 0.5) > 0.05) lo = t; else hi = t; } return lo; };
  // points: [[x, y]]. None where they are too few, or all at one x.
  const trendOf = (points, { fit, degree, zero }) => {
    const lx = fit === 'log' || fit === 'power', ly = fit === 'exp' || fit === 'power';
    const p = points.filter(([x, y]) => (!lx || x > 0) && (!ly || y > 0)).map(([x, y]) => [lx ? Math.log(x) : x, ly ? Math.log(y) : y]);
    const powers = d3.range(zero ? 1 : 0, (degree || 1) + 1), k = powers.length, n = p.length;
    const mid = zero ? 0 : d3.mean(p, (q) => q[0]), wide = d3.max(p, (q) => Math.abs(q[0] - mid));
    if (n < k || !wide) return null;
    // Each power made square to those before it; one that adds nothing ends it.
    const terms = (x) => powers.map((j) => ((x - mid) / wide) ** j), dot = (a, b) => d3.sum(a, (v, i) => v * b[i]);
    const rows = p.map((q) => terms(q[0])), Q = [], R = powers.map(() => []);
    for (let j = 0; j < k; j += 1) {
      let v = rows.map((r) => r[j]);
      const full = Math.sqrt(dot(v, v));
      Q.forEach((q, i) => { R[i][j] = dot(q, v); v = v.map((x, a) => x - R[i][j] * q[a]); });
      R[j][j] = Math.sqrt(dot(v, v));
      if (R[j][j] <= 1e-9 * full) return null;
      Q.push(v.map((x) => x / R[j][j]));
    }
    const ys = p.map((q) => q[1]), b = [];
    for (let j = k - 1; j >= 0; j -= 1) b[j] = (dot(Q[j], ys) - d3.sum(d3.range(j + 1, k), (i) => R[j][i] * b[i])) / R[j][j];
    const of = (x) => dot(terms(x), b), df = n - k, base = zero ? 0 : d3.mean(ys);
    const left = d3.sum(p, (q) => (q[1] - of(q[0])) ** 2), all = d3.sum(ys, (y) => (y - base) ** 2), out = (y) => (ly ? Math.exp(y) : y);
    const spread = df > 0 ? within95(df) * Math.sqrt(left / df) : null, used = zero ? k : k - 1;
    const at = (x) => (lx && !(x > 0) ? null : lx ? Math.log(x) : x);
    return {
      at: (x) => (at(x) === null ? NaN : out(of(at(x)))),
      ends: (x) => {
        if (spread === null || at(x) === null) return [NaN, NaN];
        const g_ = terms(at(x)), z = [];
        g_.forEach((v, j) => { z[j] = (v - d3.sum(z, (q, i) => q * R[i][j])) / R[j][j]; });
        const half = spread * Math.sqrt(dot(z, z));
        return [out(of(at(x)) - half), out(of(at(x)) + half)];
      },
      slope: b[k - 1] / wide, start: zero ? 0 : b[0] - b[1] / wide * mid, lx, ly, r2: all > 0 ? 1 - left / all : null,
      p: df > 0 && all > 0 ? betaBelow(df / (df + Math.max(0, all - left) / used / (left / df || 1e-300) * used), df / 2, used / 2) : null,
    };
  };
  const brief = (v, c) => (c.type === 'date' ? word(v, c).replace(/^([A-Z][a-z]{2})[a-z]+(?= )/, '$1') : word(v, c));
  const idOf = (v) => (v === null || v === undefined ? '\u0000' : String(v));
  // A total's place among names: after them all. Its text is what it is called.
  const SUM = '\u0002';
  const isSum = (v) => typeof v === 'string' && v[0] === SUM;
  const ordered = (a, b) => (isSum(a) || isSum(b) ? isSum(a) - isSum(b) : a === b ? 0 : a === null || a === undefined ? -1 : b === null || b === undefined ? 1
    : typeof a === 'number' && typeof b === 'number' ? a - b : a < b ? -1 : 1);

  // One way of writing an axis's numbers: 0, 500K, 1M rather than 0, 500,000, 1M.
  // In the axis's own format, or the marks', with the decimals its numbers
  // need: a tick is never rounded to a number it does not stand at.
  function axisNumber(ticks, c) {
    if (c.bare) return () => '';        // an axis its author hid
    const top = d3.max(ticks, Math.abs) || 0;
    const f = c.axis || c.fmt;
    if (f) {
      const k = f[0], by = 10 ** k.scale;
      if (!c.axis && top * by >= 10000 && k.scale >= 0) return (v) => (v ? written(f, v, 0, true) : written(f, 0, 0));
      let dec = c.axis ? k.lo : 0;
      const exact = (v, n) => Math.abs(v * by * 10 ** n - Math.round(v * by * 10 ** n)) < 1e-6 * Math.max(1, Math.abs(v * by * 10 ** n));
      while (dec < 8 && !ticks.every((v) => exact(v, dec))) dec += 1;
      return (v) => written(f, v, dec);
    }
    return (v) => (v && top >= 10000 ? big(v) : fmt(v, 'number'));
  }

  // The series of a chart and their colours. A series keeps its colour when a
  // filter takes others away. Past the palette, the smallest share one grey:
  // each is still drawn and named on its own, and no colour is used twice.
  // Its colours are the workbook's own, then Tableau's in the order of the
  // values, nothing first: ten, or twenty for more.
  const TEN = %TEN%;
  const TWENTY = %TWENTY%;
  const KEPT = new Map();
  const inked = (list) => new Map(list || []);
  // The colours of a field's values: key -> colour.
  function colours(c, values) {
    const own = inked(c.inks);
    const rest = [...new Map(values.map((v) => [keyOf(v, c), v])).values()].sort(ordered);
    const from = rest.length > 10 ? TWENTY : TEN;
    return new Map(rest.map((v, i) => [keyOf(v, c), own.get(keyOf(v, c)) || from[i % from.length]]));
  }
  // A number's colour on a gradient, as Tableau spreads it: from the lowest
  // to the highest, or both ways from a centre.
  function shades(ramp, values) {
    const nums = values.filter((v) => typeof v === 'number');
    const lo = ramp.min ?? d3.min(nums) ?? 0, hi = ramp.max ?? d3.max(nums) ?? 0;
    const across = lo < 0 && hi > 0;
    const two = ramp.two || (ramp.across && across);
    const mix = d3.piecewise(d3.interpolateRgb, ramp.across && across ? ramp.across : ramp.stops);
    const mid = ramp.center ?? (across ? 0 : (lo + hi) / 2);
    const far = Math.max(hi - mid, mid - lo) || 1;
    const at = (v) => {
      let t = two ? 0.5 + 0.5 * (v - mid) / (ramp.whole ? (v < mid ? mid - lo : hi - mid) || 1 : far) : hi > lo ? (v - lo) / (hi - lo) : 1;
      t = Math.max(0, Math.min(1, t));
      return ramp.steps > 1 ? Math.min(ramp.steps - 1, Math.floor(t * ramp.steps)) / (ramp.steps - 1) : t;
    };
    return { lo, hi, of: (v) => (typeof v === 'number' ? mix(at(v)) : 'var(--cds-chart-muted)') };
  }
  // The gradient's legend: its name, its two ends and what lies between.
  function rampKey(c, sh) {
    const box = document.createElement('div');
    box.className = 'tek-legend';
    const bar = document.createElement('i');
    bar.className = 'tek-ramp';
    bar.style.background = `linear-gradient(to right, ${d3.range(13).map((i) => sh.of(sh.lo + (sh.hi - sh.lo) * i / 12)).join(', ')})`;
    const part = (x) => { const e = document.createElement('span'); e.append(x); return e; };
    box.append(part(c.title || c.label), part(value(sh.lo, c)), bar, part(value(sh.hi, c)));
    return box;
  }
  function palette(name, c, rows, val, rank, paint) {
    if (!KEPT.has(name)) KEPT.set(name, { slot: new Map(), picked: new Set() });
    const kept = KEPT.get(name);
    if (!c) return { list: [{ id: '', name: '', color: paint || TEN[0] }], of: () => '', kept };
    const seen = new Map();
    rows.forEach((r) => {
      const id = idOf(r[c.name]);
      const s = seen.get(id) || { id, v: r[c.name], name: word(r[c.name], c), size: 0 };
      s.size += Math.abs(r[val] || 0);
      seen.set(id, s);
    });
    const all = [...seen.values()].sort((a, b) => byRank(rank)(a.v, b.v));
    const own = inked(c.inks);
    const max = 40;
    const named = new Set((all.length <= max ? all
      : all.slice().sort((a, b) => b.size - a.size).slice(0, max - 1)).map((s) => s.id));
    const colourAt = (i) => (kept.from || TEN)[i % (kept.from || TEN).length];
    if (all.length > 10) kept.from = TWENTY;
    const free = () => {
      const used = new Set(kept.slot.values());
      for (let i = 0; i < max; i += 1) if (!used.has(i)) return i;
      const gone = [...kept.slot.keys()].find((id) => !named.has(id));
      const i = kept.slot.get(gone);
      kept.slot.delete(gone);
      return i;
    };
    all.slice().sort((a, b) => ordered(a.v, b.v)).forEach((s) => {
      s.other = !named.has(s.id);
      if (!s.other && !kept.slot.has(s.id)) kept.slot.set(s.id, free());
      s.color = own.get(keyOf(s.v, c)) || (s.other ? 'var(--cds-chart-muted)' : colourAt(kept.slot.get(s.id)));
    });
    return { list: [...all.filter((s) => !s.other), ...all.filter((s) => s.other)], of: (r) => idOf(r[c.name]), kept };
  }

  // The names of the series, each a button: pointing at one, or tabbing to
  // it, fades the others; a press keeps it picked.
  function keys(pal, line, paint) {
    const box = document.createElement('div');
    box.className = 'tek-keys';
    const others = pal.list.filter((s) => s.other);
    const items = pal.list.filter((s) => !s.other).map((s) => ({ ...s, ids: [s.id] }));
    if (others.length) {
      items.push({ id: '\u0001other', name: `Other (${others.length})`, color: others[0].color, ids: others.map((s) => s.id) });
    }
    const picked = pal.kept.picked;
    [...picked].forEach((id) => { if (!items.some((s) => s.id === id)) picked.delete(id); });
    let over = null;
    // told: by the reader, not by a new drawing.
    const show = (told) => {
      const on = items.filter((s) => picked.has(s.id) || s.id === over);
      paint(on.length ? new Set(on.flatMap((s) => s.ids)) : null, told === true);
    };
    items.forEach((s) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'tek-key';
      b.dataset.key = s.id;
      b.setAttribute('aria-pressed', String(picked.has(s.id)));
      const sw = document.createElement('i');
      if (line) sw.className = 'tek-line';
      sw.style.background = s.color;
      const t = document.createElement('span');
      t.textContent = s.name;
      b.append(sw, t);
      b.addEventListener('pointerenter', (ev) => { if (ev.pointerType === 'mouse') { over = s.id; show(true); } });
      b.addEventListener('pointerleave', () => { over = null; show(true); });
      b.addEventListener('focus', () => { if (b.matches(':focus-visible')) { over = s.id; show(true); } });
      b.addEventListener('blur', () => { over = null; show(true); });
      b.addEventListener('click', () => {
        if (picked.has(s.id)) picked.delete(s.id); else picked.add(s.id);
        b.setAttribute('aria-pressed', String(picked.has(s.id)));
        over = null;
        show(true);
      });
      box.appendChild(b);
    });
    return { box, show };
  }

  const div = (cls, text) => {
    const d = document.createElement('div');
    d.className = cls;
    if (text !== undefined) d.textContent = text;
    return d;
  };

  // A field in a tooltip, as Tableau writes one: "Region: West".
  const field = (label, text, color) => ({ id: '', name: `${label}:`, v: null, text, color });

  // A tooltip's lines: a heading if there is one, then a value per series,
  // the one pointed at in bold; past ten, the largest, and how many more.
  function tipLines(head, items, on, foot) {
    const out = head ? [div('tek-tip-head', head)] : [];
    let list = items;
    if (items.length > 10 && items.every((x) => typeof x.v === 'number')) {
      const top = new Set(items.slice().sort((a, b) => Math.abs(b.v || 0) - Math.abs(a.v || 0)).slice(0, 9));
      list = items.filter((x) => top.has(x) || x.id === on);
    }
    list.forEach((x) => {
      const row = div('tek-tip-row' + (x.id === on ? ' tek-tip-on' : ''));
      if (x.color) {
        const sw = document.createElement('i');
        sw.style.background = x.color;
        row.appendChild(sw);
      }
      const n = document.createElement('span');
      n.textContent = x.name;
      const v = document.createElement('b');
      v.textContent = x.text === undefined ? fmt(x.v, 'number') : x.text;
      row.append(n, v);
      out.push(row);
    });
    if (list.length < items.length) out.push(div('tek-tip-row', `and ${items.length - list.length} more`));
    (foot || []).forEach(([n, v]) => {
      const row = div('tek-tip-row tek-tip-sum');
      const a = document.createElement('span');
      a.textContent = n;
      const b = document.createElement('b');
      b.textContent = v;
      row.append(a, b);
      out.push(row);
    });
    return out;
  }
  // One value of a parameter as the reader sees it.
  const chosen = (v, said) => {
    const names = new Map(said);
    const one = (x) => names.get(String(x)) ?? String(x).replace(/^(\d{4})-0?(\d+)-0?(\d+)$/, '$2/$3/$1');
    return Array.isArray(v) ? (v.length ? v.map(one).join(', ') : 'All') : one(v);
  };
  // The author's own words about one mark, with the mark's values in them.
  // m: the number it draws, where a sheet has several.
  const piece = (p, s, r, m) => {
    if ('t' in p) return p.t;
    if (p.c) return cell(r[p.c.name], p.c);
    if (p.w) { const v = (dash.params ? dash.params() : {})[p.w]; return v === undefined || v === null ? '' : chosen(v, p.said); }
    const c = m || s.val;
    return !c ? '' : p.n ? c.label : cell(r[c.name], c);
  };
  const words = (pieces, s, r, m) => pieces.map((p) => piece(p, s, r, m)).join('');
  const label = (s, r, m) => (s.says ? words(s.says, s, r, m) : value(r[(m || s.val).name], m || s.val));
  const flatLabel = (s, r, m) => label(s, r, m).trim().replace(/\s*\n\s*/g, ' ');
  // The same as a tooltip: a line with a tab is a name and its value.
  function told(s, r, m) {
    const box = div('tek-said');
    let line = [[], []], tab = false;
    const end = () => {
      if (tab) {
        const a = document.createElement('span'), b = div('');
        a.append(...line[0]); b.append(...line[1]);
        box.append(a, b);
      } else { const a = div('tek-line'); a.append(...line[0]); box.append(a); }
      line = [[], []]; tab = false;
    };
    s.tip.forEach((p) => piece(p, s, r, m).split(/(\n|\t)/).forEach((x) => {
      if (x === '\n') end();
      else if (x === '\t' && !tab) tab = true;
      else if (x) {
        let n = document.createTextNode(x);
        if (p.i) { const e = document.createElement('em'); e.append(n); n = e; }
        if (p.b) { const e = document.createElement('strong'); e.append(n); n = e; }
        line[+tab].push(n);
      }
    }));
    end();
    return [box];
  }
  // Takes the place of a text if no other has it.
  const clear = () => {
    const had = [];
    return (x, y, w) => {
      if (had.some((b) => x < b.x + b.w + 6 && b.x < x + w + 6 && Math.abs(b.y - y) < 13)) return false;
      had.push({ x, y, w });
      return true;
    };
  };
  // Which marks Tableau labels: the first and last, or the least and most.
  const labelled = (s, list) => {
    if (!s.only) return () => true;
    const vs = list.map((p) => p.v).filter((v) => typeof v === 'number');
    const lo = d3.min(vs), hi = d3.max(vs);
    return (p, i) => (s.only.first && i === 0) || (s.only.last && i === list.length - 1)
      || (s.only.min && p.v === lo) || (s.only.max && p.v === hi) || false;
  };

  // White or near-black, whichever reads better on a fill, once it is drawn.
  // A colour made for another background can vanish on this one: a mark
  // too close to the card's colour gets an outline, a line or a number the
  // text's colour. Everything else keeps the workbook's colour.
  const light = (colour) => {
    const is = d3.rgb(colour);
    const [r, g, b] = [is.r, is.g, is.b].map((x) => { const c = x / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  function cardOf(el) {
    for (let at = el; at; at = at.parentElement) {
      const c = d3.color(getComputedStyle(at).backgroundColor);
      if (c && c.opacity > 0) return light(c);
    }
    return 1;
  }
  const apart = (colour, card) => { const a = light(colour); return (Math.max(a, card) + 0.05) / (Math.min(a, card) + 0.05); };
  function visible(el) {
    const card = cardOf(el);
    const fades = (c) => c && c !== 'none' && d3.color(c) && d3.color(c).opacity > 0 && apart(c, card) < 1.15;
    el.querySelectorAll('svg path, svg circle, svg rect:not(.tek-cell):not(.tek-band)').forEach((m) => {
      if (m.closest('defs')) return;
      const st = getComputedStyle(m);
      if (st.fill === 'none') { if (fades(st.stroke)) m.style.stroke = 'var(--color-fg-muted)'; }
      else if (fades(st.fill) && m.style.fill && !m.style.fill.includes('var(')) { m.style.stroke = 'var(--color-fg-muted)'; m.style.strokeWidth = '0.75'; }
    });
    el.querySelectorAll('td, td > div').forEach((td) => {
      if (td.style.color && !td.style.background && !(td.parentElement.style || {}).background && apart(getComputedStyle(td).color, card) < 1.5) td.style.color = '';
    });
  }

  function inkOf(colour) {
    const is = d3.rgb(colour);
    if (Number.isNaN(is.r)) return '#191919';
    const [r, g, b] = [is.r, is.g, is.b].map((x) => { const c = x / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
    const l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return 1.05 / (l + 0.05) >= (l + 0.05) / 0.0533 ? '#fff' : '#191919';
  }

  // A drawing with its tooltip. The drawing scrolls when it has more
  // categories than fit; the tooltip is outside the part that scrolls.
  function frame(s, w, h) {
    const box = document.createElement('div');
    box.className = 'tek-chart-box';
    const scroll = div('tek-scroll');
    const svg = d3.create('svg').attr('class', 'tek-plot').attr('width', w).attr('height', h)
      .attr('role', 'img').attr('aria-label', s.label);
    scroll.appendChild(svg.node());
    box.appendChild(scroll);
    const tip = tooltip(box, s);
    box.lastChild.setAttribute('role', 'status');
    return { box, scroll, svg, tip };
  }

  // The arrow keys walk the chart's places, as the mouse does. at(i) shows
  // place i and gives where its tooltip goes, in the drawing.
  function walk(f, n, at, leave, choose) {
    let i = -1;
    f.svg.attr('tabindex', 0).on('keydown', (ev) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
      if (ev.key === 'Escape') { leave(); return; }
      if (choose && i >= 0 && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); choose(i); return; }
      if (!step || !n) return;
      ev.preventDefault();
      i = i < 0 ? (step > 0 ? 0 : n - 1) : Math.max(0, Math.min(n - 1, i + step));
      at(i, (x, y) => {
        const sc = f.scroll;
        if (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth) sc.scrollLeft = x - sc.clientWidth / 2;
        if (y < sc.scrollTop || y > sc.scrollTop + sc.clientHeight) sc.scrollTop = y - sc.clientHeight / 2;
        return { x: x - sc.scrollLeft, y: y - sc.scrollTop };
      });
    }).on('blur', () => { i = -1; leave(); });
  }

  // Puts a finished drawing in the page. A legend's button keeps the focus
  // through a redraw.
  function place(el, ...nodes) {
    const a = document.activeElement;
    const key = a && el.contains(a) && a.dataset ? a.dataset.key : undefined;
    const plot = a && el.contains(a) && a.classList.contains('tek-plot');
    el.replaceChildren(...nodes);
    if (plot) el.querySelector('.tek-plot').focus({ preventScroll: true });
    if (key !== undefined) [...el.querySelectorAll('.tek-key')].filter((b) => b.dataset.key === key).forEach((b) => b.focus());
  }

  function nothing(el) {
    const p = document.createElement('p');
    p.className = 'tek-note';
    p.textContent = 'No data for these choices.';
    el.replaceChildren(p);
  }

  const styleText = (t, ink) => t.style('fill', ink || SVG_TEXT.ink).style('font-size', SVG_TEXT.size)
    .style('font-family', 'var(--font-anthropic-sans)');

  // The places along the category axis, in the query's order. Two fields
  // make groups: the outer's values, each with its own inner ones.
  function places(s, rows, fill) {
    const [outer, inner] = s.cats.length === 2 ? s.cats : [null, s.cats[0]];
    const by = new Map();
    const add = (g, v) => {
      const id = (outer ? idOf(g) + '\u0001' : '') + idOf(v);
      if (!by.has(id)) by.set(id, { id, v, g: outer ? idOf(g) : '', gname: outer ? word(g, outer) : '', name: word(v, inner), brief: brief(v, inner), rows: [] });
      return by.get(id);
    };
    rows.forEach((r) => add(outer ? r[outer.name] : null, r[inner.name]).rows.push(r));
    let out = [...by.values()];
    // On a date axis, a month with no rows keeps its empty place.
    const every = { year: d3.utcYear, 'quarter-year': d3.utcMonth.every(3), 'month-year': d3.utcMonth, day: d3.utcDay }[inner.unit];
    if (fill && s.continuous && inner.type === 'date' && every) {
      const nulls = out.filter((p) => p.v === null || p.v === undefined);
      const have = new Map(out.filter((p) => !nulls.includes(p)).map((p) => [+parseDate(p.v), p]));
      const [a, b] = d3.extent([...have.keys()]);
      const all = a === undefined ? [] : every.range(new Date(a), new Date(b + 1));
      if (all.length <= 400 && [...have.keys()].every((t) => all.some((d) => +d === t))) {
        out = [...nulls, ...all.map((d) => have.get(+d) || { id: String(+d), v: d.toISOString(), g: '', gname: '', name: word(d.toISOString(), inner), brief: brief(d.toISOString(), inner), rows: [] })];
      }
    }
    return out;
  }

  // Every how many places to name: for months, a number that keeps to the year.
  const stride = (least, unit) => ((unit || '').startsWith('month') && [1, 2, 3, 6, 12, 24, 60].find((k) => k >= least)) || Math.ceil(least);

  // Names centred under their places: the end ones moved in where they would
  // leave the drawing, one that would touch the last left out.
  function upright(el, items, from, to) {
    const wide = measure(el, items.map((d) => d[1]));
    let last = -Infinity;
    return items.map(([x, t], i) => {
      const half = wide[i] / 2;
      return [Math.max(from + half, Math.min(to - half, x)), t, half];
    }).filter(([x, , half]) => { const ok = x - half >= last + 6; if (ok) last = x + half; return ok; });
  }

  // How much of its place a bar fills: three quarters, or half its Size.
  const share = (size) => (size ? Math.max(0.03, Math.min(1, size / 2)) : 0.75);

  // Bars: one per category, stacked by a series, or side by side in groups.
  // A crosstab: names down the left and across the top, each written once
  // over what it heads, and a cell where Tableau has one.
  const MOST = 300;
  function cross(el, s, rows) {
    if (!rows.length) { nothing(el); return; }
    const make = (tag, text, cls) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; };
    // A side's names, in order: one entry per row or column of the table.
    // Measure Names is a level of its own, all its measures under each name.
    const side = (levels) => {
      const names = levels.filter((c) => !c.measures).map((c) => c.name);
      const inOrder = s.sorted ? s.sorted(names) : rows.slice().sort((a, b) => {
        for (const n of names) { const d = ordered(a[n], b[n]); if (d) return d; }
        return 0;
      });
      let out = [{ key: '', path: [], m: null }];
      const deal = (level, had) => had.flatMap((h) => {
        if (levels[level].measures) return s.cells.map((c) => ({ ...h, m: c, path: [...h.path, { id: c.name, text: c.label }] }));
        const c = levels[level], seen = new Map();
        h.rows.forEach((r) => { const id = idOf(r[c.name]); if (!seen.has(id)) seen.set(id, []); seen.get(id).push(r); });
        return [...seen].map(([id, own]) => ({ ...h, rows: own, key: h.key + '\u0001' + id, path: [...h.path, { id, text: word(own[0][c.name], c), label: c.label }] }));
      });
      out[0].rows = inOrder;
      levels.forEach((c, i) => { out = deal(i, out); });
      return out;
    };
    const left = side(s.down), all = side(s.across), top = all.slice(0, MOST);
    const keyBy = (levels) => (r) => levels.filter((c) => !c.measures).map((c) => '\u0001' + idOf(r[c.name])).join('');
    const kl = keyBy(s.down), kt = keyBy(s.across);
    const at = new Map();
    rows.forEach((r) => { const k = kl(r) + '\u0002' + kt(r); if (!at.has(k)) at.set(k, []); at.get(k).push(r); });

    const t = s.tint;
    const sh = t && t.ramp && shades(t.ramp, inScale(s, rows).map((r) => r[t.name]));
    const by = t && !sh && colours(t, rows.map((r) => r[t.name]));
    const tone = (r) => (sh ? sh.of(r[t.name]) : by ? by.get(keyOf(r[t.name], t)) : s.paint);

    const box = make('div', undefined, 'tek-table-wrap');
    const tab = make('table', undefined, 'tek-table');
    tab.setAttribute('aria-label', s.label);
    const head = make('thead'), body = make('tbody');
    const off = (k) => (s.unlabelled || []).includes(k);
    const title = (c) => (c.measures || c.dark ? '' : c.label);
    // A side's levels that are written, each with its place in the path.
    const open = (levels) => levels.map((c, n) => [c, n]).filter(([c]) => !c.dark);
    const downs = open(s.down), acrosses = open(s.across);
    // A total's name is written across the names it is over: 0, none here.
    const over_ = (path, n, levels) => {
      const at = levels.findIndex(([, i]) => i === n), sum = (i) => i >= 0 && i < levels.length && isSum(path[levels[i][1]].id);
      if (!sum(at)) return 1;
      if (sum(at - 1)) return 0;
      let to = at;
      while (sum(to)) to += 1;          // Measure Names between them ends it
      return to - at;
    };
    // How many entries from i on share the first n names of their path.
    const runs = (list, n, levels) => {
      const out = [];
      list.forEach((x, i) => {
        const k = x.path.slice(0, n + 1).map((p) => p.id).join('\u0001');
        if (i && out[out.length - 1].k === k) out[out.length - 1].n += 1;
        else out.push({ i, k, n: 1, text: x.path[n].text, over: over_(x.path, n, levels) });
      });
      return out;
    };
    const stuck = downs.length === 1 ? ' tek-stuck' : '';
    const over = off('cols') ? '' : s.across.map(title).filter(Boolean).join(' / ');
    const corner = (tr, lastRow) => {
      if (!downs.length) return;
      if (lastRow) downs.forEach(([c]) => { const th = make('th', off('rows') ? '' : title(c), 'tek-left' + stuck); th.scope = 'col'; tr.append(th); });
      else { const th = make('th', '', stuck.trim()); th.colSpan = downs.length; tr.append(th); }
    };
    if (over) {
      const tr = make('tr');
      corner(tr, false);
      const th = make('th', over);
      th.colSpan = top.length;
      tr.append(th);
      head.append(tr);
    }
    const tops = [];
    acrosses.forEach(([, n], i) => {
      const tr = make('tr');
      corner(tr, i === acrosses.length - 1);
      runs(top, n, acrosses).forEach((x) => { if (!x.over) return; const th = make('th', x.text); th.colSpan = x.n; if (x.over > 1) th.rowSpan = x.over; th.scope = 'colgroup'; tr.append(th); tops.push([th, top[x.i], n]); });
      head.append(tr);
    });
    const can = new Map(), dim = [];
    // A name stands for itself and the names it is under.
    const heads = (th, x, n, levels) => { if ((s.picks || s.lights) && x.rows.length) can.set(th, [x.rows[0], new Set(levels.slice(0, n + 1).map((c) => c.name))]); };
    if (!acrosses.length && !off('rows') && s.down.some(title)) { const tr = make('tr'); corner(tr, true); tr.append(make('th', '')); head.append(tr); }

    tops.forEach(([th, x, n]) => heads(th, x, n, s.across));
    const about = new Map();
    const starts = downs.map(([, n]) => new Map(runs(left, n, downs).map((x) => [x.i, x])));
    left.forEach((l, i) => {
      const tr = make('tr', undefined, l.path.some((p) => isSum(p.id)) ? 'tek-sum' : '');
      starts.forEach((m, d) => {
        const x = m.get(i);
        if (!x || !x.over) return;
        const th = make('th', x.text, stuck.trim());
        if (x.text.length <= 24) th.style.whiteSpace = 'nowrap';
        if (x.over > 1) th.colSpan = x.over;
        th.rowSpan = x.n;
        th.scope = 'row';
        tr.append(th);
        heads(th, l, downs[d][1], s.down);
      });
      top.forEach((c) => {
        const td = make('td');
        const here = at.get(l.key + '\u0002' + c.key) || [];
        const shown = l.m || c.m ? [l.m || c.m] : s.says ? s.cells.slice(0, 1) : s.cells;
        here.forEach((r) => shown.forEach((m) => {
          const line = make('div', s.says ? words(s.says, s, r, m) : cell(r[m.name], m));
          if (!(t && t.fill) && (t || s.paint) && !plainSum(s, r)) line.style.color = tone(r);
          td.append(line);
        }));
        if (s.abc && here.length) td.append(make('div', 'Abc', 'tek-abc'));
        if (shown.some((m) => m.type === 'number' && !m.dim)) td.className = 'tek-num';
        if (here.length && t && t.fill && !plainSum(s, here[0])) {
          td.classList.add(s.blank ? 'tek-fill' : 'tek-on');
          td.style.background = tone(here[0]);
          td.style.color = inkOf(tone(here[0]));
        }
        if (here.length) {
          const what = here.flatMap((r) => [...shown, ...s.tips].map((m) => ({ id: '', name: m.label, v: r[m.name], text: cell(r[m.name], m) })));
          about.set(td, s.tip ? [here, l.m || c.m] : ['', [...[...l.path, ...c.path].filter((p) => p.text && p.label).map((p) => field(p.label, p.text)),
            ...what.map((w) => ({ ...w, name: `${w.name}:` }))]]);
          if (s.blank) td.setAttribute('aria-label', what.map((w) => `${w.name}: ${w.text}`).join(', '));
          dim.push([td, here]);
          if (s.picks || s.lights) can.set(td, [here[0], here.length > 1 ? new Set([...s.down, ...s.across].map((q) => q.name)) : undefined]);
        }
        tr.append(td);
      });
      body.append(tr);
    });
    if (!s.down.length && !s.across.length) tab.classList.add('tek-alone');
    tab.append(head, body);
    box.append(tab);
    const extra = [];
    if (by && s.tips.some((c) => c.name === t.name)) {
      // Colours of a name that is written nowhere else.
      const key_ = make('div', undefined, 'tek-legend');
      new Map(rows.map((r) => [keyOf(r[t.name], t), r])).forEach((r) => { const x = make('span'), i = make('i'); i.style.background = tone(r); x.append(i, word(r[t.name], t)); key_.append(x); });
      extra.push(key_);
    }
    if (sh && s.blank) extra.push(rampKey(t, sh));
    if (all.length > top.length) extra.push(make('p', `The first ${top.length} of ${all.length} columns are shown.`, 'tek-note'));
    el.classList.toggle('tek-many', top.length > 6);
    el.replaceChildren(box, ...extra);
    const tip = tooltip(el, s);
    const point = (ev) => {
      const td = ev.target.closest && ev.target.closest('td');
      const x = about.get(td);
      if (x) tip.show(ev, s.tip ? x[0].slice(0, 10).flatMap((r) => told(s, r, x[1])) : tipLines(x[0], x[1])); else tip.hide(ev);
    };
    tab.addEventListener('pointermove', point);
    tab.addEventListener('pointerdown', point);
    tab.addEventListener('pointerleave', (ev) => tip.hide(ev));
    lit(s, () => { const on = bright(s); dim.forEach(([td, here]) => { td.style.opacity = !on || here.some((r) => on(r)) ? '' : FAINT; }); });
    if (!s.picks && !s.lights) return;
    const under = (ev) => can.get(ev.target.closest('td, th')) || [];
    if (taps(s)) can.forEach((_, e) => { e.style.cursor = 'pointer'; });
    tab.addEventListener('click', (ev) => { tap(s, ...under(ev)); press(s, ...under(ev)); });
    tab.addEventListener('pointermove', (ev) => hover_(ev, s, ...under(ev)));
    tab.addEventListener('pointerleave', (ev) => hover_(ev, s));
  }

  // Lines: one, or one per value of a series, over dates, numbers or names.
  // A line starts again at each value of an outer field, as Tableau's panes do.
  // --- maps ------------------------------------------------------------------
  // Outlines come from the geo files the builder adds (geo-world.js, geo-us.js, ...):
  // {topology, object, places: {key: {name, shape, c}}, aliases: {name: key}}.

  // The same as normalize() in the skill's geo.py, so a name matches here as
  // it did when the migration checked it.
  const normalize = (t) => {
    const s = String(t).normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase()
      .replace(/&/g, ' and ').replace(/[^0-9a-z]+/g, ' ').trim();
    return s.startsWith('the ') ? s.slice(4) : s;
  };

  // A city's key, looked for in the country and US state given; null for
  // none or an ambiguous one. The same as city() in the skill's geo.py.
  // As geo.city: with a state, that state's city of the name; without, a
  // name places in two regions share (small towns too) is drawn nowhere.
  function cityKey(v, country, state) {
    const c = (window.TEK_GEO || {}).city;
    if (!c) return null;
    const n = normalize(v);
    let keys = (c.aliases[n] || []).filter((k) => !country || c.places[k].cc === country);
    if (state) {
      keys = keys.filter((k) => c.places[k].a1 === state);
      return keys.length ? keys[0] : null;
    }
    const regions = new Set(keys.map((k) => c.places[k].cc + '\u0000' + c.places[k].r));
    ((c.others || {})[n] || []).forEach((o) => {
      if (!country || o[0] === country) regions.add(o[0] + '\u0000' + o[2]);
    });
    return keys.length && regions.size === 1 ? keys[0] : null;
  }

  // TopoJSON -> GeoJSON features, in the outlines' order (as topojson-client).
  const SHAPES = new Map();
  function shapes(level) {
    if (SHAPES.has(level)) return SHAPES.get(level);
    const g = (window.TEK_GEO || {})[level];
    if (!g) return null;
    const topo = g.topology;
    const t = topo.transform;
    const arcs = topo.arcs.map((arc) => {
      let x = 0, y = 0;
      return arc.map((p) => {
        if (!t) return p;
        x += p[0]; y += p[1];
        return [x * t.scale[0] + t.translate[0], y * t.scale[1] + t.translate[1]];
      });
    });
    const ring = (ids) => {
      const pts = [];
      ids.forEach((i, k) => {
        const a = i < 0 ? arcs[~i].slice().reverse() : arcs[i];
        pts.push(...(k ? a.slice(1) : a));
      });
      return pts;
    };
    const features = topo.objects[g.object].geometries.map((geom) => ({
      type: 'Feature', properties: {},
      geometry: geom.type === 'Polygon' ? { type: 'Polygon', coordinates: geom.arcs.map(ring) }
        : geom.type === 'MultiPolygon' ? { type: 'MultiPolygon', coordinates: geom.arcs.map((p) => p.map(ring)) }
          : null,
    })).filter((f) => f.geometry);
    const out = { g, features };
    SHAPES.set(level, out);
    return out;
  }

  // A US county's FIPS code, by its name and state or by the code itself.
  // The same as county() in the skill's geo.py.
  function countyKey(v, state) {
    const c = (window.TEK_GEO || {}).county;
    if (!c) return null;
    const text = String(v);
    if (/^\d{4,5}$/.test(text)) return c.places[text.padStart(5, '0')] ? text.padStart(5, '0') : null;
    const n = normalize(v);
    let keys = c.aliases[n] || c.aliases[n.replace(/ (county|parish|borough|census area|municipality|municipio|city and borough|city)$/, '')] || [];
    if (state) {
      keys = keys.filter((k) => c.places[k].st === state);
      const towns = keys.filter((k) => k.slice(2) >= '500');
      keys = (n.endsWith(' city') && towns.length ? towns : keys).slice(0, 1);
    }
    return keys.length === 1 ? keys[0] : null;
  }
  // A ZIP code's five digits, as zip_code() in the skill's geo.py.
  const zipKey = (v) => { const m = /^(\d{3,5})(\.0+|-?\d{4})?$/.exec(String(v).trim()); return m ? m[1].padStart(5, '0') : ''; };

  // Several rows as one mark: totals over the fields only another layer
  // shows. how: [column, "sum", "min", "max", "join" or "same"]. Null when
  // they cannot be one.
  function merged(rows, key, how) {
    const by = new Map();
    let wrong = false;
    rows.forEach((r) => {
      const k = key(r), was = by.get(k);
      if (!was) { by.set(k, { ...r }); return; }
      how.forEach(([n, to]) => {
        const v = r[n];
        if (to === 'same') { if (idOf(v) !== idOf(was[n])) wrong = true; return; }
        if (to === 'join') { was[n] = [...new Set(`${was[n] || ''}\n${v || ''}`.split('\n').filter(Boolean))].join('\n'); return; }
        if (typeof v !== 'number') return;
        was[n] = typeof was[n] !== 'number' ? v : to === 'min' ? Math.min(was[n], v) : to === 'max' ? Math.max(was[n], v) : was[n] + v;
      });
    });
    return wrong ? null : [...by.values()];
  }

  const point = (c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c } });
  // A place's largest piece of land, so France frames France and not French
  // Guiana too.
  const mainland = (f) => (f.geometry.type !== 'MultiPolygon' ? f : {
    type: 'Feature',
    geometry: { type: 'Polygon', coordinates: d3.greatest(f.geometry.coordinates,
      (c) => d3.geoArea({ type: 'Polygon', coordinates: c })) },
  });
  // Places as one: a region made of states.
  const together = (shapes_) => (shapes_.length < 2 ? shapes_[0] || null : { type: 'Feature', geometry: { type: 'MultiPolygon',
    coordinates: shapes_.flatMap((f) => (f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [f.geometry.coordinates])) } });

  // A value's place in a layer: {key, shape, lonlat}, or null for none.
  function placeOf(L, r, v) {
    if (L.level === 'zip') {
      const c = window.TEK_GEO.zip.places[zipKey(v)];
      return c ? { key: zipKey(v), shape: null, lonlat: c } : null;
    }
    if (L.level === 'city' || L.level === 'county') {
      // The row's country and state, else Edit Locations' fixed ones.
      const pick = (level) => {
        const alias = (L.context || {})[level], x = alias && r[alias];
        if (!alias) return { key: (L.defaults || {})[level] || null, ok: true };
        if (x === null || x === undefined || x === '') return { key: null, ok: true };
        const g = (window.TEK_GEO || {})[level], key = g ? g.aliases[normalize(x)] : null;
        return { key: key || null, ok: !!key };
      };
      const st = pick('us_state');
      if (!st.ok) return null;
      if (L.level === 'county') {
        const key = countyKey(v, st.key), geo = shapes('county');
        return key ? { key, shape: geo.features[geo.g.places[key].shape], lonlat: null } : null;
      }
      const cc = pick('country'), key = cc.ok ? cityKey(v, cc.key, st.key) : null;
      const place = key && window.TEK_GEO.city.places[key];
      return place ? { key, shape: null, lonlat: place.c } : null;
    }
    const geo = shapes(L.level), key = geo.g.aliases[normalize(v)], place = key && geo.g.places[key];
    return place ? { key, shape: place.shape === null ? null : geo.features[place.shape], lonlat: place.c } : null;
  }

  // Each row's place in a layer: an outline, or a dot where it is too small.
  function placed(L, rows, unknown) {
    const marks = [];
    rows.forEach((r) => {
      if (L.level === 'xy') {
        const lat = +r[L.lat], lon = +r[L.lon];
        if (Number.isFinite(lat) && Number.isFinite(lon) && r[L.lat] !== null && r[L.lon] !== null) {
          marks.push({ L, r, shape: null, lonlat: [lon, lat], name: '' });
        }
        return;
      }
      const v = r[L.geo], name = String(v);
      if (v === null || v === undefined || v === '') return;
      if (L.members) {
        const all = String(r[L.members] || '').split('\n').filter(Boolean).map((x) => placeOf(L, r, x) || (unknown.add(x), null)).filter(Boolean);
        const shape = together([...new Set(all.map((p) => p.shape).filter(Boolean))]);
        // Places with no outline here (ZIP codes): a dot for each.
        if (shape) marks.push({ L, r, key: name, shape, lonlat: null, name, region: true });
        else marks.push(...all.map((p) => ({ L, r, ...p, name, region: true })));
        return;
      }
      const at = placeOf(L, r, v);
      if (at) marks.push({ L, r, ...at, name }); else unknown.add(name);
    });
    return marks;
  }

  // A layer's colours: shades of one colour for a number (a second for
  // negatives), the series colours for a category; the same without one.
  function mapInks(L, marks) {
    const vals = L.color ? marks.map((m) => m.r[L.color]) : [], clear = (x) => (L.alpha === undefined ? x : L.alpha);
    if (L.color && L.colorType === 'number') {
      const sh = shades(L.colorCol.ramp || { stops: ['#b9ddf1', '#2a5783'] }, vals.filter((v) => typeof v === 'number'));
      return { paint: (m) => sh.of(m.r[L.color]), shade: (m) => (typeof m.r[L.color] === 'number' ? clear(1) : 0.3), dot: 1, key: { sh } };
    }
    if (!L.color) return { paint: () => L.paint || TEN[0], shade: () => clear(0.85), dot: clear(0.75) };
    const by = colours(L.colorCol, vals);
    const pick = new Map(vals.slice().sort(ordered).map((v) => [cell(v, L.colorCol), by.get(keyOf(v, L.colorCol))]));
    return { paint: (m) => pick.get(cell(m.r[L.color], L.colorCol)), shade: () => clear(0.85), dot: clear(0.75), key: { pick } };
  }

  function map(el, s, rows) {
    const box = document.createElement('div');
    box.className = 'tek-chart-box tek-map';
    const usa = ['us_state', 'county', 'zip'], all = [s, ...(s.over || [])];
    const atHome = all.some((L) => usa.includes(L.level)) && !all.some((L) => L.level === 'country');
    const geo = shapes(atHome ? 'us_state' : 'country');
    if (all.some((L) => (L.level === 'xy' ? false : !(window.TEK_GEO || {})[L.level] || !geo))) {
      const p = document.createElement('p');
      p.className = 'tek-msg';
      p.textContent = 'The map outlines did not load.';
      el.replaceChildren(p);
      return;
    }
    const by = s.by || { down: [], across: [] }, unknown = new Set();
    let lacking = 0;
    const layers = all.map((L) => {
      const mine = L.merge ? merged(rows, (r) => L.split.map((n) => idOf(r[n])).join('\u0001'), L.merge) : rows;
      if (!mine) lacking += 1;
      const marks = placed(L, mine || [], unknown);
      return { L, marks, inks: mapInks(L, marks), stands: L.merge ? new Set(L.split) : undefined };
    });
    const marks = layers.flatMap((x) => x.marks);

    // A map for each value of the other fields on Rows and Columns.
    const at = (cols) => (r) => cols.map((c) => idOf(r[c.name])).join('\u0001');
    // With no rows, the outlines alone.
    const heads = (cols) => (rows.length ? [...new Map(rows.map((r) => [at(cols)(r), r])).entries()].map(([k, r]) => ({ k, t: cols.map((c) => cell(r[c.name], c)).join(' · ') })) : [{ k: '', t: '' }]);
    const down = heads(by.down), across = heads(by.across), side = by.down.length ? 90 : 0;
    const wide = Math.max(el.clientWidth || 600, 240);
    const w = across.length > 1 || side ? Math.max((wide - side) / Math.max(1, across.length) - 4, 180) : wide;

    // Zoom to the data, as Tableau does; the US keeps its usual frame.
    const projection = atHome ? d3.geoAlbersUsa() : d3.geoNaturalEarth1();
    const whole = atHome && all.some((L) => L.level === 'us_state');
    const focus = whole ? geo.features
      : marks.filter((m) => !atHome || m.shape || projection(m.lonlat)).map((m) => (m.shape ? mainland(m.shape) : point(m.lonlat)));
    const fc = { type: 'FeatureCollection', features: focus.length ? focus : (geo ? geo.features : []) };
    if (!whole && focus.length) {
      // Some country around nearby places, as Tableau keeps: at least 30
      // degrees across and 15 high, and less for ZIP codes and counties.
      const [[x0, b0], [x1, b1]] = d3.geoBounds(fc), least = atHome ? 3 : 30;
      const cx = (x0 + x1) / 2, cy = (b0 + b1) / 2;
      const dx = Math.max(least / 2, (x1 - x0) / 2), dy = Math.max(least / 4, (b1 - b0) / 2);
      if (x1 - x0 < least || b1 - b0 < least / 2) {
        const corners = [[cx - dx, Math.max(-85, cy - dy)], [cx + dx, Math.min(85, cy + dy)]];
        fc.features = fc.features.concat([{ type: 'Feature', geometry: { type: 'MultiPoint',
          coordinates: atHome ? corners.filter((c) => projection(c)) : corners } }]);
      }
    }
    layers.forEach((x) => {
      const sizes = x.marks.map((m) => Math.abs(+m.r[x.L.size] || 0)), most = Math.max(8, Math.min(28, w / 30));
      x.filled = x.L.style === 'filled' && x.L.level !== 'xy' && x.L.level !== 'city';
      x.big = x.L.size ? d3.scaleSqrt().domain([0, d3.max(sizes) || 1]).range([2, most]) : null;
      x.radius = (m) => (x.big ? x.big(Math.abs(+m.r[x.L.size] || 0)) : x.filled || m.region ? 4 : 6);
      x.pad = x.filled ? 0 : x.L.style === 'heat' ? 30 : x.L.style === 'pie' ? 14 : x.big ? most : 6;
    });
    const pad = 8 + d3.max(layers, (x) => x.pad);        // room for a mark at the edge
    projection.fitWidth(w - 2 * pad, fc);
    const path = d3.geoPath(projection);
    const [[, y0], [, y1]] = path.bounds(fc);
    const h = Math.min(520, Math.max(side || across.length > 1 ? 120 : 180, Math.ceil(y1 - y0) + 2 * pad));
    projection.fitExtent([[pad, pad], [w - pad, h - pad]], fc);

    // Where a place's point or label goes: the centre of its largest piece
    // of land (France's mainland, not French Guiana), else the point stored
    // for a place too small for an outline. Null when off the map.
    const spot = new Map();
    const pos = (m) => {
      if (!spot.has(m)) {
        const p = projection(m.shape ? d3.geoCentroid(m.region ? m.shape : mainland(m.shape)) : m.lonlat);
        spot.set(m, p && Number.isFinite(p[0]) && Number.isFinite(p[1]) ? p : null);
      }
      return spot.get(m);
    };
    const tip = tooltip(box, s);
    const describe = (m) => (m.L.tip ? words(m.L.tip, m.L, m.r) : '') || [m.name, ...m.L.tips.map((c) => `${c.label}: ${cell(m.r[c.name], c)}`)]
      .filter(Boolean).join(' · ');
    const tells = (sel) => sel.attr('aria-label', describe)
      .on('pointermove pointerdown', (ev, m) => {
        if (m.L.tip !== false) tip.show(ev, m.L.tip ? told(m.L, m.r) : tipLines('', [m.name && field(m.L.place || 'Place', m.name), ...m.L.tips.map((c) => field(c.label, cell(m.r[c.name], c)))].filter(Boolean)));
      })
      .on('pointerleave', (ev) => tip.hide(ev));

    // One layer, on one of the maps. labels: where there is one already.
    const draw = (svg, x, mine, labels) => {
      const { L, inks, filled, radius } = x, { paint, shade } = inks;
      const dots = mine.filter((m) => (!filled || !m.shape) && pos(m));
      const round = (sel) => sel.attr('cx', (m) => pos(m)[0]).attr('cy', (m) => pos(m)[1]);
      if (filled) {
        tells(svg.append('g').selectAll('path').data(mine.filter((m) => m.shape)).join('path')
          .attr('d', (m) => path(m.shape)).style('fill', paint).style('fill-opacity', shade)
          .style('stroke', (m) => (m.region ? paint(m) : 'var(--color-border-line)')).attr('stroke-width', 0.5));
      }
      if (L.style === 'heat') {
        // How close the marks are, each counted as much as its colour's number.
        const much = (m) => (L.color && L.colorType === 'number' ? Math.max(0, +m.r[L.color] || 0) : 1);
        const hills = d3.contourDensity().x((m) => pos(m)[0]).y((m) => pos(m)[1]).weight(much).size([w, h]).bandwidth(14).thresholds(16)(dots);
        const top = d3.max(hills, (c) => c.value) || 1;
        const hot = d3.piecewise(d3.interpolateRgb, ((L.colorCol || {}).ramp || { stops: ['#b9ddf1', '#2a5783'] }).stops);
        svg.append('g').attr('class', 'tek-heat').style('pointer-events', 'none').selectAll('path').data(hills).join('path').attr('d', d3.geoPath())
          .style('fill', (c) => hot(c.value / top)).style('fill-opacity', 0.18);
        tells(round(svg.append('g').selectAll('circle').data(dots).join('circle')).attr('r', 6).style('fill', 'transparent'));
      } else if (L.style === 'line') {
        const lines = d3.groups(dots, (m) => L.lines.map((n) => idOf(m.r[n])).join('\u0001')).map(([, list]) => (
          L.path ? list.slice().sort((a, b) => ordered(a.r[L.path], b.r[L.path])) : list));
        const ways = svg.append('g').selectAll('path').data(lines.filter((l) => l.length > 1)).join('path')
          .attr('class', 'tek-way').attr('d', (l) => d3.line()(l.map(pos))).style('fill', 'none').style('stroke', (l) => paint(l[0]))
          .style('stroke-opacity', (l) => shade(l[0])).attr('stroke-width', 2);
        ways.style('pointer-events', 'none');
        tells(round(svg.append('g').selectAll('circle').data(dots).join('circle')).attr('r', (m) => (lines.some((l) => l.length < 2 && l[0] === m) ? 3 : 5))
          .style('fill', (m) => (lines.some((l) => l.length < 2 && l[0] === m) ? paint(m) : 'transparent')));
      } else if (L.style === 'pie') {
        const pies = d3.groups(dots, (m) => pos(m).join()), size = (list) => d3.sum(list, (m) => Math.abs(+m.r[L.size] || 0));
        const big = d3.scaleSqrt().domain([0, d3.max(d3.groups(x.marks.filter(pos), (m) => pos(m).join() + at(by.down)(m.r) + at(by.across)(m.r)), ([, l]) => size(l)) || 1]).range([3, Math.max(8, Math.min(22, w / 36))]);
        const wedge = d3.pie().sort(null).value((m) => (L.angle ? Math.abs(+m.r[L.angle] || 0) : 1));
        pies.sort((a, b) => size(b[1]) - size(a[1])).forEach(([, list]) => {
          const slices = new Map(wedge(list).map((q) => [q.data, q])), out = d3.arc().innerRadius(0).outerRadius(L.size ? big(size(list)) : 10);
          tells(svg.append('g').selectAll('path').data(list).join('path').attr('class', 'tek-slice').attr('d', (m) => out(slices.get(m)))
            .attr('transform', (m) => `translate(${pos(m)})`).style('fill', paint).style('fill-opacity', shade)
            .style('stroke', 'var(--color-panel)').attr('stroke-width', 0.5));
        });
      } else if (L.style !== 'text') {
        // Points: every place in a point map, and the places too small for
        // an outline in a filled one.
        tells(round(svg.append('g').selectAll('circle').data(dots.sort((a, b) => (L.size ? radius(b) - radius(a) : 0))).join('circle'))
          .attr('r', radius).style('fill', paint).style('fill-opacity', (m) => (L.color && L.colorType === 'number' ? shade(m) : inks.dot))
          .style('stroke', 'var(--color-panel)').attr('stroke-width', 1));
      }
      // Labels where an outline has room for one
      if ((L.text || L.says) && L.style !== 'pie') {
        // and no other label is, as Tableau leaves them out.
        const says = (m) => (L.says ? flatLabel(L, m.r) : cell(m.r[L.text], L.textCol));
        const room = mine.filter((m) => pos(m) && (filled && m.shape ? path.area(m.shape) > 900 : !filled)).filter((m) => {
          const [px, py] = pos(m), half = says(m).length * 3.2, on = py - (filled || L.style === 'text' ? 0 : 10);
          if (labels.some((o) => Math.abs(o.x - px) < o.half + half && Math.abs(o.y - on) < 12)) return false;
          labels.push({ x: px, y: on, half });
          return true;
        });
        svg.append('g').selectAll('text').data(room).join('text')
          .attr('x', (m) => pos(m)[0])
          .attr('y', (m) => pos(m)[1] - (filled || L.style === 'text' ? 0 : 10))
          .attr('text-anchor', 'middle').attr('dy', '0.35em').style('pointer-events', 'none')
          .style('font-size', 'var(--cds-font-size-caption)').style('fill', 'var(--color-fg)')
          .text(says);
      }
    };

    const stands = new Map(layers.map((x) => [x.L, x.stands]));
    const drawn = down.flatMap((d) => across.map((a) => {
      const here = (m) => at(by.down)(m.r) === d.k && at(by.across)(m.r) === a.k;
      const svg = d3.create('svg').attr('width', w).attr('height', h).attr('role', 'img')
        .attr('aria-label', [s.label, d.t, a.t].filter(Boolean).join(', '));
      // Every outline, faint, for the setting; then the data.
      svg.append('g').selectAll('path').data(geo ? geo.features : []).join('path').attr('d', path)
        .style('fill', 'var(--color-panel)').style('stroke', 'var(--color-border-line)').attr('stroke-width', 0.5);
      const labels = [];
      layers.forEach((x) => draw(svg, x, x.marks.filter(here), labels));
      const spots = svg.selectAll('path, circle').filter((m) => m && m.r), under = (ev) => d3.select(ev.target).datum() || {};
      lit(s, () => { const on = bright(s); spots.style('opacity', (m) => (!on || on(m.r, stands.get(m.L)) ? null : FAINT)); });
      if (taps(s)) { spots.style('cursor', 'pointer'); svg.on('click', (ev) => tap(s, under(ev).r, stands.get(under(ev).L))); }
      svg.on('pointermove', (ev) => hover_(ev, s, under(ev).r, stands.get(under(ev).L))).on('pointerleave', (ev) => hover_(ev, s))
        .on('click.press', (ev) => press(s, under(ev).r, stands.get(under(ev).L)));
      return svg.node();
    }));
    if (!by.down.length && !by.across.length) box.prepend(...drawn);
    else {
      const grid = div('tek-maps'), head = (t) => div('tek-maps-head', t);
      grid.style.gridTemplateColumns = `${side ? side + 'px ' : ''}repeat(${across.length}, ${w}px)`;
      if (by.across.length) { if (side) grid.append(head('')); across.forEach((a) => grid.append(head(a.t))); }
      down.forEach((d, i) => { if (side) grid.append(head(d.t)); grid.append(...drawn.slice(i * across.length, (i + 1) * across.length)); });
      box.prepend(grid);
    }

    layers.forEach(({ L, inks }) => {
      if (!inks.key || (L.style === 'heat' && L.colorType === 'number')) return;
      const lg = document.createElement('div');
      lg.className = 'tek-legend';
      if (inks.key.sh) lg.append(...rampKey(L.colorCol, inks.key.sh).childNodes);
      else {
        inks.key.pick.forEach((ink, c) => {
          const item = document.createElement('span');
          const sw = document.createElement('i');
          sw.style.background = ink;
          item.append(sw, document.createTextNode(c));
          lg.appendChild(item);
        });
      }
      box.appendChild(lg);
    });
    const note = (t) => { const p = document.createElement('p'); p.className = 'tek-note'; p.textContent = t; box.appendChild(p); };
    // Places this projection has no room for (the usual US map shows the 50
    // states and DC, not Puerto Rico or Guam), named rather than dropped.
    const off = layers.flatMap((x) => x.marks.filter((m) => !pos(m) && !(x.filled && m.shape && path(m.shape))));
    if (off.length) note(`Not shown on this map (${off.length}): ${off.map((m) => m.name).sort().join(', ')}`);
    if (unknown.size) {
      const list = [...unknown].sort();
      note(`Not on the map (${list.length}): ${list.slice(0, 12).join(', ')}${list.length > 12 ? ', …' : ''}`);
    }
    if (lacking) note('Not drawn: marks Tableau adds here from a total these rows do not have.');
    el.replaceChildren(box);
  }

  // --- a sheet as Tableau builds it (viz.py) ------------------------------------
  // A grid of panes, an axis or a band of names each way, and layers of marks.

  const V = 'tek:value', N = 'tek:name', M = 'tek:measure';
  const SYMBOLS = ['circle-open', 'square-open', 'plus', 'times', 'asterisk', 'diamond-open', 'triangle-open', 'triangle-down-open', 'star-open'];
  const down = { draw(c, size) { const k = -Math.sqrt(size / (Math.sqrt(3) * 3)); c.moveTo(0, -k * -2); c.lineTo(-Math.sqrt(3) * k, k); c.lineTo(Math.sqrt(3) * k, k); c.closePath(); } };
  function symbol(kind, r) {
    const base = kind.replace('-open', '');
    const types = { circle: d3.symbolCircle, square: d3.symbolSquare, diamond: d3.symbolDiamond2, plus: d3.symbolPlus, times: d3.symbolTimes,
      asterisk: d3.symbolAsterisk, triangle: d3.symbolTriangle, 'triangle-down': down, star: d3.symbolStar };
    const line = kind.endsWith('-open') || ['plus', 'times', 'asterisk'].includes(base);
    return { d: d3.symbol(types[base] || d3.symbolCircle, Math.PI * r * r * (base === 'square' ? 4 / Math.PI : 1))(), line };
  }

  // A pie of negative values, or of nothing: its numbers.
  function plain(el, s, rows) {
    const t = document.createElement('table'), head = document.createElement('tr'), body = document.createElement('tbody');
    t.className = 'tek-table';
    s.columns.forEach((c) => { const th = document.createElement('th'); th.textContent = c.label; head.appendChild(th); });
    table(body, s, rows);
    t.append(head, body);
    const p = div('tek-note'), wrap = div('tek-table-wrap');
    p.textContent = 'Shown as a table: a pie cannot show negative values, or a total of zero.';
    wrap.appendChild(t);
    el.replaceChildren(wrap, p);
  }

  function viz(el, spec, given, name) {
    const SEP = '\u0001';
    // The axes as this drawing has them: dates as numbers, a bin's own size.
    const binOf = (b) => (typeof b === 'number' ? b : b ? +(dash.params ? dash.params() : {})[b.w] || b.size : undefined);
    const ends = (a) => Object.fromEntries(['min', 'max'].filter((k) => a[k] !== undefined).map((k) => [k, +parseDate(a[k])]).filter(([, v]) => !Number.isNaN(v)));
    const own_ = (blocks) => blocks.map((b) => b.map(({ min, max, ...a }) => ({ ...a, ...ends({ min, max }), step: binOf(a.col.bin) })));
    const s = { ...spec, ys: own_(spec.ys), xs: own_(spec.xs) };
    let rows = given;
    if (s.melt) rows = rows.flatMap((r) => s.melt.map((c) => ({ ...r, [V]: r[c.name], [N]: c.name, [M]: c })));
    if (!rows.length) { nothing(el); return; }
    // Coloured by two fields: a name of both.
    const pairs = s.layers.map((L) => L.color).filter((c) => c && c.of);
    if (pairs.length) rows = rows.map((r) => ({ ...r, ...Object.fromEntries(pairs.map((p) => [p.name, p.of.map((c) => word(r[c.name], c)).join(', ')])) }));
    const kindsAll = (k) => s.layers.every((L) => L.mark === k);
    const place_ = new Map((s.layers.map((L) => L.color).find((c) => c && c.name === N) || { names: [] }).names.map(([k, t]) => [k, t.toLowerCase()]).sort((a, b) => d3.ascending(a[1], b[1])).map(([k], i) => [k, i]));
    const say = (r, c) => (c.name === V && r[M] ? cell(r[V], r[M]) : cell(r[c.name], c));
    const num = (v, c) => { const x = c.type === 'date' ? (v === null || v === undefined ? NaN : +parseDate(v)) : typeof v === 'number' ? v : NaN; return x; };

    // --- the grid: the names on each side, in the sheet's order ---
    const names = (levels) => {
      const real = levels.filter((c) => c.name !== N).map((c) => c.name);
      const sorted = (s.sorted && real.every((n) => s.order.some((o) => o.name === n)) ? s.sorted(real) : given.slice().sort((a, b) => {
        for (const n of real) { const d = ordered(a[n], b[n]); if (d) return d; }
        return 0;
      }));
      let out = [{ key: '', path: [], rows: sorted }];
      levels.forEach((c) => {
        out = out.flatMap((t) => {
          if (c.name === N) return s.melt.map((m) => ({ ...t, key: t.key + SEP + m.name, path: [...t.path, { id: m.name, v: m.name, text: m.label }] }));
          const seen = new Map();
          t.rows.forEach((r) => { const id = idOf(r[c.name]); if (!seen.has(id)) seen.set(id, []); seen.get(id).push(r); });
          return [...seen].map(([id, own]) => ({ key: t.key + SEP + id, rows: own, path: [...t.path, { id, v: own[0][c.name], text: dark(c) ? '' : word(own[0][c.name], c), brief: dark(c) ? '' : brief(own[0][c.name], c) }] }));
        });
      });
      return out;
    };
    const keyFor = (levels) => (r) => levels.map((c) => SEP + idOf(r[c.name])).join('');
    // One side's tracks: a pane's stretch of it, with an axis or names on it.
    const side = (levels, blocks) => {
      const all = names(levels), at = new Map(), tracks = [];
      if (blocks.length) {
        all.forEach((t, i) => blocks.forEach((b, bi) => {
          at.set(t.key + SEP + SEP + bi, { t: tracks.length, i: 0 });
          tracks.push({ path: t.path, block: b, bi, pane: i });
        }));
      } else {
        all.forEach((t) => {
          const outer = t.path.slice(0, -1), k = outer.map((p) => SEP + p.id).join('');
          let last = tracks[tracks.length - 1];
          if (!last || last.k !== k) { last = { k, path: outer, bands: [], pane: tracks.length }; tracks.push(last); }
          at.set(t.key + SEP + SEP + 0, { t: tracks.length - 1, i: last.bands.length });
          last.bands.push(t.path.length ? t.path[t.path.length - 1] : { id: '', text: '' });
        });
      }
      const key = keyFor(levels);
      return { levels, blocks, tracks, find: (r, b) => at.get(key(r) + SEP + SEP + (blocks.length ? b : 0)) };
    };
    const dark = (c) => (s.unheaded || []).includes(c.name);
    const off = (k) => (s.unlabelled || []).includes(k);
    const Y = side(s.down, s.ys), X = side(s.across, s.xs);

    // --- colours, one set for each field on Color ---
    const inkSets = new Map();
    // What tells a layer's largest names, where there are too many to colour.
    const amount = (L) => ([L.angle, L.y && s.ys[L.y[0]][L.y[1]].col, L.x && s.xs[L.x[0]][L.x[1]].col, L.size].find((c) => c && !c.dim && c.type === 'number') || {}).name;
    s.layers.forEach((L) => {
      const c = L.color;
      if (!c || inkSets.has(c.name)) return;
      if (!c.dim) { inkSets.set(c.name, { c, sh: shades(c.ramp || { stops: ['#b9ddf1', '#2a5783'] }, inScale(s, rows).map((r) => r[c.name])) }); return; }
      const id = `${name}/${c.name}`;
      const set = palette(id, c, c.name === N ? rows.filter((r) => r[N]).concat(s.layers.filter((q) => q.named).map((q) => ({ [N]: q.named }))) : rows, amount(L), c.name === N ? place_ : s.rank[c.name]);
      inkSets.set(c.name, { c, pal: set, by: new Map(set.list.map((x) => [x.id, x])) });
    });
    const inkFor = (L, r) => {
      const k = L.color && inkSets.get(L.color.name);
      if (k && k.sh && SUM in r && !s.totals.coloured) return L.paint || TEN[0];
      return !k ? L.paint : k.sh ? k.sh.of(r[L.color.name]) : k.by.get(idOf(r[L.color.name])).color;
    };
    const rankOf = (L, r) => { const k = L.color && inkSets.get(L.color.name); return k && k.pal ? k.pal.list.findIndex((x) => x.id === idOf(r[L.color.name])) : 0; };

    // --- the marks, first as values ---
    const marks = [];
    let lacking = 0;      // layers whose totals the rows cannot give
    s.layers.forEach((L, li) => {
      const yb = L.y ? L.y[0] : 0, xb = L.x ? L.x[0] : 0;
      const ay = L.y && s.ys[L.y[0]][L.y[1]], ax = L.x && s.xs[L.x[0]][L.x[1]];
      let mine = rows;
      if (L.merge || (s.melt && ![...s.down, ...s.across].some((c) => c.name === N) && !L.split.includes(N))) {
        // The same mark once: totals over what only other layers show, and
        // once for all measures where this layer shows none of them.
        const once = merged(rows, keyFor([...s.down, ...s.across, ...[ay, ax].filter((a) => a && a.col.dim).map((a) => a.col), ...L.split.map((n) => ({ name: n }))]), L.merge || []);
        if (!once) { lacking += 1; return; }
        mine = once;
        // Such a mark stands for these fields alone.
        L.stands = new Set([...s.down, ...s.across, ...[ay, ax].filter(Boolean).map((a) => a.col)].map((c) => c.name).concat(L.split));
      }
      if (L.named) mine = mine.map((r) => ({ ...r, [N]: L.named }));
      mine.forEach((r) => {
        const y = Y.find(r, yb), x = X.find(r, xb);
        if (!y || !x) return;
        const m = { L, li, r, y, x, vy: ay ? num(r[ay.col.name], ay.col) : null, vx: ax ? num(r[ax.col.name], ax.col) : null };
        if (Number.isNaN(m.vy) || Number.isNaN(m.vx)) return;
        marks.push(m);
      });
    });
    if (!marks.length) { nothing(el); return; }
    const slice = (m) => (m.L.angle ? m.r[m.L.angle.name] : 1);
    const slices = marks.filter((m) => m.L.mark === 'Pie');
    if (slices.some((m) => slice(m) < 0) || (kindsAll('Pie') && !slices.some((m) => slice(m) > 0))) { plain(el, s, given); return; }
    // A pie stands at its slices' total.
    d3.groups(marks.filter((m) => m.L.whole), (m) => `${m.li}|${m.y.t}|${m.x.t}|${m.y.i}|${m.x.i}|${m.L.x && !m.L.whole.includes('x') ? m.vx : ''}|${m.L.y && !m.L.whole.includes('y') ? m.vy : ''}`).forEach(([, p]) => {
      p[0].L.whole.forEach((side_) => { const v = d3.sum(p, (m) => m[`v${side_}`]); p.forEach((m) => { m[`v${side_}`] = v; }); });
    });
    // Which way a layer's bars and lines run, and where they stand on it.
    const stands = (L) => {
      if (!L.y || !L.x) return Boolean(L.y) || !L.x;
      const y = L.y && !s.ys[L.y[0]][L.y[1]].col.dim, x = L.x && !s.xs[L.x[0]][L.x[1]].col.dim;
      return y || !x;
    };
    const spot = (m) => (stands(m.L) ? (m.L.x ? m.vx : `b${m.x.i}`) : (m.L.y ? m.vy : `b${m.y.i}`));
    const paneOf = (m) => `${m.li}|${m.y.t}|${m.x.t}`;
    d3.groups(marks.filter((m) => m.L.mark === 'Bar' || m.L.mark === 'Area' || m.L.mark === 'GanttBar'), paneOf).forEach(([, list]) => {
      const L = list[0].L, up = stands(L), val = (m) => (up ? m.vy : m.vx);
      if (L.mark === 'GanttBar') {
        // From where it stands, as long as its size says: a date's in days.
        const c = (up ? s.ys[L.y[0]][L.y[1]] : s.xs[L.x[0]][L.x[1]]).col;
        list.forEach((m) => {
          const n = L.size && typeof m.r[L.size.name] === 'number' ? m.r[L.size.name] : 0;
          m.from = val(m); m.to = m.from + n * (c.type === 'date' ? 86400000 : 1);
        });
        return;
      }
      const sum = (at, m, v) => { const k = v < 0 ? 'neg' : 'pos'; m.from = at[k]; m.to = at[k] + v; at[k] = m.to; };
      const order = list.slice().sort((a, b) => rankOf(L, b.r) - rankOf(L, a.r));    // the first of the legend furthest out
      // Dates are no amounts to add up.
      if (L.loose || (up ? s.ys[L.y[0]][L.y[1]] : s.xs[L.x[0]][L.x[1]]).col.type === 'date') { list.forEach((m) => { m.from = 0; m.to = val(m); }); return; }
      if (L.mark === 'Bar') {
        d3.groups(order, spot).forEach(([, stack]) => { const at = { pos: 0, neg: 0 }; stack.forEach((m) => sum(at, m, val(m))); const last = stack[stack.length - 1]; stack.forEach((m) => { m.stacked = stack.length > 1; }); if (last) last.end = true; });
        return;
      }
      // Areas: each on the one before it, nothing where a series has no value.
      const spots = [...new Set(order.map(spot))];
      const atSpot = new Map(spots.map((p) => [p, { pos: 0, neg: 0 }]));
      d3.groups(order, (m) => L.split.map((n) => idOf(m.r[n])).join(SEP)).forEach(([k, line]) => {
        const has = new Map(line.map((m) => [spot(m), m])), k_ = d3.sum(line, val) < 0 ? 'neg' : 'pos';
        spots.forEach((p) => {
          const m = has.get(p), at = atSpot.get(p);
          if (m) { sum(at, m, val(m)); return; }
          const like = order.find((o) => spot(o) === p);
          const gap = { ...like, r: line[0].r, gap: true, series: k };
          gap.from = at[k_]; gap.to = at[k_];
          marks.push(gap);
        });
      });
    });

    // --- reference lines, worked out from the marks that are shown ---
    // A box plot's five numbers: Tukey's hinges (the medians of each half, the
    // middle in both), and the last marks its whiskers may reach.
    const five = (list, far) => {
      const v = list.slice().sort(d3.ascending), half = Math.ceil(v.length / 2), lo = d3.median(v.slice(0, half)), hi = d3.median(v.slice(-half));
      const reach_ = far ? Infinity : 1.5 * (hi - lo), in_ = v.filter((x) => x >= lo - reach_ && x <= hi + reach_);
      return [in_[0], lo, d3.median(v), hi, in_[in_.length - 1]];
    };
    const refs = [], COMPUTE = { median: d3.median, min: d3.min, max: d3.max, sum: d3.sum };
    s.layers.forEach((L, li) => (L.lines || []).forEach((q) => {
      const up = q.side === 'y', [bi, ai] = up ? L.y : L.x, { col } = (up ? s.ys : s.xs)[bi][ai];
      const own = marks.filter((m) => m.li === li && !m.gap && !(SUM in m.r));
      const set = q.at && typeof q.at === 'object' ? (dash.params ? dash.params() : {})[q.at.w] ?? q.at.saved : q.at;
      const at = set === undefined ? null : num(col.type === 'number' && set !== null ? +set : set, col);
      const pane = (m) => `${m.y.t}|${m.x.t}`, cell_ = (m) => `${pane(m)}|${m.y.i}|${m.x.i}`;
      d3.groups(own, { cell: cell_, pane, table: () => '' }[q.scope]).forEach(([, ms]) => {
        const from = (at === null ? ms.map((m) => num(m.r[q.of], col)) : [at]).filter((v) => !Number.isNaN(v));
        const v = from.length ? (COMPUTE[q.how] || d3.mean)(from) : NaN;
        const spread = q.how === 'stdev' ? (q.population ? Math.sqrt(d3.mean(from, (x) => (x - v) ** 2)) : d3.deviation(from)) : 0;
        const vals = q.how === 'box' ? (from.length ? five(from, q.far) : []) : q.tiles ? d3.range(1, q.tiles).map((i) => d3.quantile(from, i / q.tiles)) : !q.steps ? [v] : q.steps.map((p) => (q.how === 'stdev' ? v + p * spread : v * p / 100));
        if (!vals.length || vals.some((x) => !Number.isFinite(x))) return;
        // Where only the box and what is past its whiskers are to be seen.
        if (q.alone) ms.forEach((m) => { const at_ = num(m.r[q.of], col); m.boxed = at_ >= vals[0] && at_ <= vals[4]; });
        const first = d3.min(ms, (m) => (up ? m.x.t : m.y.t));
        new Map(ms.map((m) => [pane(m), m])).forEach((m) => {
          const cell = q.scope === 'cell' ? (up ? m.x.i : m.y.i) : null, k = `${pane(m)}|${bi}|${q.side}|${q.scope === 'cell' ? cell_(m) : ''}`;
          // A line of an axis that several layers share is one line.
          if (!refs.some((o) => o.k === k && o.q.id === q.id)) refs.push({ q, k, up, bi, ai, col, vals, cell, y: m.y.t, x: m.x.t, named: q.scope !== 'table' || (up ? m.x.t : m.y.t) === first });
        });
      });
    }));
    const refsOn = (up, bi, ai, t) => refs.filter((o) => o.up === up && o.bi === bi && o.ai === ai && (t === undefined || (up ? o.y : o.x) === t)).flatMap((o) => o.vals);

    // --- axes: how far each reaches ---
    let unlogged = false;       // an axis Tableau has as logarithmic, drawn plain
    // Whether these marks can stand on a logarithmic axis: a bar's zero has no
    // place on one, and is left at its edge.
    const reach = (m, up) => (m.from === undefined || stands(m.L) !== up ? [up ? m.vy : m.vx] : m.L.mark === 'GanttBar' ? [m.from, m.to] : [m.to]);
    const isBar = (m, up) => m.from !== undefined && stands(m.L) === up && m.L.mark !== 'GanttBar';
    const canLog = (own, up) => !own.length || (own.some((m) => reach(m, up)[0] > 0) && own.every((m) => reach(m, up).every((v) => v > 0 || (v === 0 && isBar(m, up)))));
    const scaleFor = (axis, own, up, log, also) => {
      const c = axis.col, day = c.type === 'date', zero = !c.dim && !day && !axis.no_zero;
      const long_ = (m) => m.from !== undefined && stands(m.L) === up;
      if (log) {
        const [least, most_] = own.length ? d3.extent(own.flatMap((m) => reach(m, up)).concat(also).filter((v) => v > 0)) : [1, 10];
        if (least === undefined) return d3.scaleLog().domain([1, 10]);
        const tens = 10 ** Math.floor(Math.log10(least));
        let start = axis.min > 0 ? axis.min : own.some((m) => isBar(m, up)) ? (tens < least ? tens : least / 10) : least;
        if (axis.max > 0 && axis.max <= start && !(axis.min > 0)) start = axis.max / 10;
        const end = axis.max > start ? axis.max : most_;
        return d3.scaleLog().domain([start, end > start ? end : start * 10]);
      }
      // A bar of dates starts at the axis's edge, not at a day called zero.
      const vals = own.flatMap((m) => (long_(m) ? (day && m.L.mark !== 'GanttBar' ? [m.to] : [m.from, m.to]) : [up ? m.vy : m.vx]));
      const bars = !day && own.some((m) => (m.L.mark === 'Bar' || m.L.mark === 'Area') && stands(m.L) === up);
      let [lo, hi] = d3.extent(vals.concat(also));
      if (lo === undefined) { lo = 0; hi = 1; }
      if (zero || bars) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
      if (c.bin && own.some((m) => m.L.mark === 'Bar')) {
        // A bin's bar runs from its start to the next one's.
        axis.step = axis.step || d3.min(d3.pairs([...new Set(vals)].sort(d3.ascending)), ([a, b]) => b - a) || 1;
        hi += axis.step;
      }
      if (lo === hi) { if (lo === 0) { hi = 1; if (own.some((m) => m.L.mark === 'Pie' || m.L.mark === 'Circle')) lo = -1; } else if (c.dim || day) { lo -= day ? 864e5 : 1; hi += day ? 864e5 : 1; } else if (lo > 0) lo = Math.min(0, lo - 1); else hi = 0; }
      // Bars along this axis stand whole on it, the first and last too.
      if (!axis.step && own.some((m) => m.L.mark === 'Bar' && stands(m.L) !== up)) {
        const half = (d3.min(d3.pairs([...new Set(vals)].sort(d3.ascending)), ([a, b]) => b - a) || 0) / 2;
        lo -= half; hi += half;
      }
      const fixed = axis.min !== undefined || axis.max !== undefined;
      let scale;
      if (day) {
        if (!c.dim && own.some((m) => m.L.mark === 'Bar' && stands(m.L) === up)) lo -= (hi - lo) * 0.04;
        scale = d3.scaleUtc().domain([axis.min ?? lo, axis.max ?? hi]);
      }
      else {
        // A little room beside the outermost marks that are not bars.
        const pad = bars || fixed ? 0 : (hi - lo) * 0.04;
        const less = axis.step ? 0 : pad;
        scale = d3.scaleLinear().domain([axis.min ?? (lo < 0 || c.dim ? lo - less : lo), axis.max ?? (hi > 0 || c.dim ? hi + less : hi)]);
        if (!fixed && !c.dim) scale.nice(5);
      }
      const [from, to] = scale.domain().map(Number);
      if (from >= to) {
        // All of the data is past the one end that is fixed: that end stays.
        const span = hi - lo || (day ? 864e5 : 1);
        scale.domain(axis.max !== undefined && axis.min === undefined ? [to - span, to] : [from, from + span]);
      }
      return scale;
    };
    const fitAxes = (S, up) => {
      S.blocks.forEach((block, bi) => {
        const where = (m) => (up ? m.L.y : m.L.x);
        const ofAxis = (m, i) => where(m) && where(m)[0] === bi && where(m)[1] === i;
        const on = block.map((_a, i) => marks.filter((m) => ofAxis(m, i)));
        // Two axes that are one scale are logarithmic together, or neither is.
        const sync = block.length > 1 && block[1].sync, able = on.map((ms) => canLog(ms, up));
        const logs = block.map((axis, i) => (sync ? block[0].log && able.every(Boolean) : axis.log && able[i]));
        if (block.some((axis, i) => (sync ? block[0].log : axis.log) && !logs[i])) unlogged = true;
        const joint = (scales) => {
          const mine = scales.filter((q) => q.own);
          if (!sync || !mine.length) return;
          const d = d3.extent(mine.flatMap((q) => q.domain()));
          scales.forEach((q) => q.domain(d));
        };
        const one = block.map((axis, i) => { const q = scaleFor(axis, on[i], up, logs[i], refsOn(up, bi, i)); q.own = on[i].length > 0; return q; });
        joint(one);
        S.tracks.forEach((t, ti) => {
          if (t.bi !== bi) return;
          t.scales = block.map((axis, i) => {
            const at = (m) => (up ? m.y.t : m.x.t) === ti;
            const q = (sync ? block.some((a) => a.alone) : axis.alone) ? on[i].filter(at) : [];
            const scale = q.length ? scaleFor(axis, q, up, logs[i], refsOn(up, bi, i, ti)) : one[i].copy();
            scale.own = q.length > 0;
            return scale;
          });
          joint(t.scales);
        });
      });
    };
    fitAxes(Y, true); fitAxes(X, false);

    // --- how large ---
    const W = Math.max(el.clientWidth || 600, 240);
    const cells = !s.ys.length && !s.xs.length;
    const kinds = new Set(s.layers.map((L) => L.mark));
    const lone = cells && Y.tracks.length === 1 && Y.tracks[0].bands.length === 1 && X.tracks.length === 1 && X.tracks[0].bands.length === 1;
    const nb = (S) => d3.sum(S.tracks, (t) => t.bands.length);
    const gapY = Y.tracks.length > 1 ? (s.ys.length ? 16 : 8) : 0, gapX = X.tracks.length > 1 ? (s.xs.length ? 20 : 10) : 0;
    let stepY = 0, trackY = 0;
    if (!s.ys.length) {
      const big_ = kinds.has('Pie') ? 110 : s.layers.some((L) => L.layout) ? 130 : cells && s.layers.some((L) => L.size) ? 40 : cells && s.layers.some((L) => L.mark !== 'Square') ? 32 : 24;
      stepY = lone ? 280 : Math.min(kinds.has('Pie') ? 200 : 44, Math.max(big_, 240 / nb(Y)));
    } else trackY = Y.tracks.length === 1 ? 240 : Math.max(92, Math.min(170, 460 / Y.tracks.length));

    // The names on the left: a column for each level but a band's own.
    const lv = s.down.map((c, i) => {
      const text = [...new Set((s.ys.length || i < s.down.length - 1 ? Y.tracks.map((t) => t.path[i]) : Y.tracks.flatMap((t) => t.bands)).map((p) => p.text))];
      if (dark(c)) return { w: 0 };
      return { w: (d3.max(measure(el, c.name === N || off('rows') ? text : [c.label, ...text])) || 0) + 1 };
    });
    // Together no more than their part of the page: the longest give way.
    for (let spare = d3.sum(lv, (x) => x.w) - W * (lv.length > 1 ? 0.45 : 0.32); spare > 0;) {
      const wmax = d3.max(lv, (x) => x.w), next = d3.max(lv.filter((x) => x.w < wmax), (x) => x.w) ?? 0;
      const top = lv.filter((x) => x.w === wmax), cut = Math.min(spare / top.length, wmax - next);
      top.forEach((x) => { x.w = wmax - cut; });
      spare -= cut * top.length;
      if (cut < 0.5) break;
    }
    lv.forEach((x) => { x.most = x.w + 1; x.w += x.w ? 12 : 0; });
    const leftNames = d3.sum(lv, (x) => x.w);
    const tickOf = (axis, scale, len, up) => {
      if (axis.quiet) return [];
      const c = axis.col;
      if (c.type === 'date') {
        const t = scale.ticks(Math.max(2, Math.floor(len / 90)));
        const f = scale.tickFormat();
        const units = { year: utc.year, 'quarter-year': (d) => brief(d.toISOString(), c), 'month-year': (d) => brief(d.toISOString(), c), month: (d) => brief(d.toISOString(), c) };
        const wrote = t.map((d) => (c.bare ? '' : units[c.unit] ? units[c.unit](d) : f(d)));
        return t.map((d, i) => [d, wrote[i]]).filter(([, x], i) => !i || x !== wrote[i - 1]);
      }
      let t;
      if (scale.base) {
        // Powers of ten; with fewer than two of them, 2 and 5 times one too.
        const all = scale.ticks(), of = (k) => all.filter((v) => k.includes(+(v / 10 ** Math.floor(Math.log10(v) + 1e-9)).toPrecision(3)));
        t = [of([1]), of([1, 2, 5]), all].find((q) => q.length > 1) || all;
      } else t = scale.ticks(Math.max(2, Math.min(6, Math.floor(len / (up ? 34 : 64)))));
      if (c.dim && t.every((v) => Number.isInteger(v)) === false && marks.every((m) => Number.isInteger(up ? m.vy : m.vx))) t = t.filter(Number.isInteger);
      const f = scale.base ? (v) => (c.bare ? '' : value(v, c)) : c.dim ? (v) => (c.bare ? '' : c.names || c.unit ? word(v, c) : fmtYear(v)) : axisNumber(t, c);
      return t.map((v) => [v, f(v)]);
    };
    const fmtYear = (v) => (Number.isInteger(v) && v >= 1000 && v < 3000 ? String(v) : fmt(v, 'number'));
    const named = (c) => (c.bare ? '' : c.title ?? (c.name === V ? 'Value' : c.label));
    const wideTicks = (i) => d3.max(Y.tracks.flatMap((t) => (t.block[i] ? measure(el, tickOf(t.block[i], t.scales[i], trackY, true).map((x) => x[1])) : [0]))) || 0;
    // Words on as many lines as they need, no more than `most`: an axis's
    // title on two.
    const lines2 = (t, len, most = 2) => {
      if (measure(el, [t])[0] <= len) return [t];
      const parts = t.split(' ');
      let a = parts.shift();
      while (parts.length && measure(el, [`${a} ${parts[0]}`])[0] <= len) a += ` ${parts.shift()}`;
      if (!parts.length) return [fit(el, a, len)];
      return [fit(el, a, len), ...(most > 2 ? lines2(parts.join(' '), len, most - 1) : [fit(el, parts.join(' '), len)])];
    };
    const titled = d3.max(s.ys, (b) => (named(b[0].col) ? lines2(named(b[0].col), trackY + 6).length : 0)) || 0;
    const leftAxis = s.ys.length ? wideTicks(0) + 12 + (titled ? 4 + 14 * titled : 0) : 6;
    const twin = s.ys.some((b) => b.length > 1 && !b[1].sync), twinX = s.xs.some((b) => b.length > 1 && !b[1].sync);
    const right = twin ? wideTicks(1) + 12 + 18 : 14;
    const left = leftNames + leftAxis;

    // Labels beside flat bars need room on the right of the longest.
    const flatText = marks.filter((m) => m.L.labels && m.L.mark === 'Bar' && !stands(m.L) && !m.stacked);
    const beside = flatText.length ? Math.min(W * 0.3, (d3.max(measure(el, flatText.slice(0, 400).map((m) => text(m)))) || 0) + 10) : 0;
    const room = Math.max(60, W - left - right - gapX * (X.tracks.length - 1) - beside * (s.xs.length ? X.tracks.length : 0));
    let stepX = 0, trackX = 0;
    if (s.xs.length) trackX = Math.max(X.tracks.length > 1 ? 90 : 60, room / X.tracks.length);
    else {
      const least = kinds.has('Pie') ? 110 : cells ? 56 : kinds.has('Bar') ? 9 : 6;
      stepX = Math.max(least, room / nb(X));
      if (cells && !lone) stepX = Math.min(stepX, kinds.has('Pie') ? 240 : 120);
    }
    // Room above each pane for its name.
    if (X.tracks.length > 1) {
      const need = Math.min(110, (d3.max(measure(el, X.tracks.map((t) => (t.path.length ? t.path[t.path.length - 1].text : '')))) || 0) + 6);
      if (s.xs.length) trackX = Math.max(trackX, need / Math.max(1, s.xs.length)); else stepX = Math.max(stepX, need / d3.max(X.tracks, (t) => t.bands.length));
    }
    let p0 = 0;
    Y.tracks.forEach((t) => { t.at = p0; t.len = s.ys.length ? trackY : stepY * t.bands.length; p0 += t.len + gapY; });
    const H = p0 - gapY;
    p0 = 0;
    X.tracks.forEach((t) => { t.at = p0; t.len = s.xs.length ? trackX : stepX * t.bands.length; p0 += t.len + gapX + (s.xs.length ? beside : 0); });
    const wide = p0 - gapX;
    Y.tracks.forEach((t) => t.scales && t.scales.forEach((q, i) => q.range(t.block[i].reverse ? [0, t.len] : [t.len, 0])));
    X.tracks.forEach((t) => t.scales && t.scales.forEach((q, i) => q.range(t.block[i].reverse ? [t.len, 0] : [0, t.len])));

    // The names above: every level but the one written under the bands.
    const under = !s.xs.length && !cells ? s.across.length - 1 : s.across.length;
    const over = Math.max(0, under), overNames = s.across.slice(0, off('cols') ? 0 : s.across.length).filter((c) => c.name !== N && !dark(c)).map((c) => c.label).join(' / ');
    const topNames = over * 18 + (overNames ? 18 : 0);
    const lowText = !s.xs.length && !cells && s.across.length ? X.tracks.flatMap((t) => t.bands.map((b) => b.brief ?? b.text)) : [];
    const lastC = s.across[s.across.length - 1];
    let foot = lowText;
    if (foot.length && (d3.max(measure(el, foot)) || 0) + 6 > stepX && lastC && (lastC.unit === 'month' || lastC.unit === 'weekday')) foot = foot.map((t) => (t === 'Null' ? t : t.slice(0, 3)));
    let turned = foot.length > 0 && (d3.max(measure(el, foot)) || 0) + 6 > stepX;
    let every = 1, tall = 1;
    if (turned && lastC && ((lastC.type !== 'text' && !lastC.names) || lastC.unit)) { turned = false; every = stride(((d3.max(measure(el, foot)) || 0) + 10) / stepX, lastC.unit); }
    if (turned && foot.every((t) => (d3.max(measure(el, t.split(' '))) || 0) + 6 <= stepX)) {
      // Each word fits its place: written across, on a few lines.
      const across = foot.map((t) => lines2(t, stepX - 6, 4));
      if (across.every((q) => !q[q.length - 1].endsWith('…'))) { foot = across; turned = false; tall = d3.max(across, (q) => q.length); }
    }
    if (turned) { foot = foot.map((t) => fit(el, t, 110)); every = Math.ceil(13 / stepX); }
    const footH = turned ? (d3.max(measure(el, foot)) || 0) + 14 : foot.length ? 22 + 13 * (tall - 1) : 0;
    const xTitles = d3.max(X.tracks, (t) => (t.block && named(t.block[0].col) ? lines2(named(t.block[0].col), t.len + gapX * 0.6).length : 0)) || 0;
    const axisH = s.xs.length ? 22 + (xTitles ? 4 + 14 * xTitles : 0) : 0;
    const long = H + axisH + footH > 400 && s.xs.length;       // a list that scrolls has its axis on top too
    const labelTop = marks.some((m) => m.L.labels) && s.ys.length ? 14 * d3.max(s.layers, (L) => (L.labels && L.says ? 1 + L.says.filter((q) => String(q.t || '').includes('\n')).length : 1)) : 7;
    const top = topNames + (twinX ? 22 + 18 : 0) + (long ? axisH : 0) + labelTop + (s.down.length && !topNames && !off('rows') ? 16 : 0);
    const w = Math.max(left + wide + right, 60), h = top + H + axisH + footH + 6;

    const f = frame(s, w, h);
    const g = f.svg.append('g').attr('transform', `translate(${left},${top})`);
    const bg = g.append('g'), shade = g.append('g'), body = g.append('g'), rules = g.append('g').style('pointer-events', 'none'), front = g.append('g').style('pointer-events', 'none');
    const line = (x1, y1, x2, y2, ink) => bg.append('line').attr('x1', x1).attr('y1', y1).attr('x2', x2).attr('y2', y2).style('stroke', ink || 'var(--cds-chart-grid)').attr('shape-rendering', 'crispEdges');
    const write = (x, y, t, anchor, ink) => bg.append('text').attr('x', x).attr('y', y).attr('dy', '0.32em').attr('text-anchor', anchor).text(t).call(styleText, ink);

    // --- names, lines and axes ---
    // A name can be clicked: it stands for itself and the names it is under.
    const heads = (node, levels, path) => {
      const mine = path.map((p, i) => [levels[i].name, p.v]).filter(([n]) => n !== N);
      if (mine.some(([n]) => answers(s, n))) node.datum({ head: [Object.fromEntries(mine), new Set(mine.map(([n]) => n))] }).style('cursor', taps(s) ? 'pointer' : null);
      return node;
    };
    const pieAxis = kinds.has('Pie') && s.layers.every((L) => L.mark === 'Pie' || L.mark === 'Circle');
    const headY = -labelTop - (long ? axisH : 0) - (twinX ? 40 : 0);
    let lx = -left;
    s.down.forEach((c, i) => {
      if (dark(c)) return;
      if (c.name !== N && !off('rows')) write(lx, topNames ? headY - 9 : headY - 6, fit(el, c.label, lv[i].w - 6), 'start');
      const band = !s.ys.length && i === s.down.length - 1;
      let last = null;
      Y.tracks.forEach((t) => {
        if (band) { t.bands.forEach((b, j) => heads(write(s.down.length > 1 || cells ? lx : lx + lv[i].w - 8, t.at + stepY * (j + 0.5), fit(el, b.text, lv[i].most), s.down.length > 1 || cells ? 'start' : 'end', cells ? 'var(--color-fg)' : undefined), s.down, [...t.path, b])); return; }
        const k = t.path.slice(0, i + 1).map((p) => p.id).join(SEP);
        if (k === last) return;
        last = k;
        heads(write(lx, s.ys.length ? t.at + 8 : t.at + stepY / 2, fit(el, t.path[i].text, lv[i].most), 'start', 'var(--color-fg)'), s.down, t.path.slice(0, i + 1));
      });
      lx += lv[i].w;
    });
    Y.tracks.forEach((t, i) => { if (i) line(-left, t.at - gapY / 2, wide, t.at - gapY / 2, 'var(--color-border-line)'); });
    X.tracks.forEach((t, i) => { if (i) line(t.at - gapX / 2 - (s.xs.length ? beside : 0) * 0, -labelTop - (over ? 14 : 0), t.at - gapX / 2, H, 'var(--color-border-line)'); });
    if (topNames) {
      if (overNames) write(wide / 2, headY - topNames + 8, fit(el, overNames, wide), 'middle');
      for (let i = 0; i < over; i += 1) {
        const runs = [];
        const cellsX = under === s.across.length && !s.xs.length
          ? X.tracks.flatMap((t) => t.bands.map((b, j) => ({ path: [...t.path, b], at: t.at + stepX * j, len: stepX })))
          : X.tracks.map((t) => ({ path: t.path, at: t.at, len: t.len }));
        cellsX.forEach((t) => {
          const k = t.path.slice(0, i + 1).map((p) => p.id).join(SEP), z = runs[runs.length - 1];
          if (z && z.k === k) z.to = t.at + t.len; else runs.push({ k, from: t.at, to: t.at + t.len, text: t.path[i].text, path: t.path.slice(0, i + 1) });
        });
        const y = headY - topNames + (overNames ? 18 : 0) + 18 * i + 8;
        runs.forEach((k) => heads(write((k.from + k.to) / 2, y, fit(el, k.text, Math.max(14, k.to - k.from - 4)), 'middle', 'var(--color-fg)'), s.across, k.path));
      }
    }
    foot.forEach((t, i) => {
      let j = i; const tr = X.tracks.find((q) => { if (j < q.bands.length) return true; j -= q.bands.length; return false; });
      if (j % every) return;
      const x = tr.at + stepX * (j + 0.5);
      if (tall > 1) { t.forEach((q, n) => heads(write(x, H + 13 + 13 * n, q, 'middle'), s.across, [...tr.path, tr.bands[j]])); return; }
      const e = heads(write(turned ? 0 : x, turned ? 0 : H + 13, t, turned ? 'end' : 'middle'), s.across, [...tr.path, tr.bands[j]]);
      if (turned) e.attr('transform', `translate(${x},${H + 8}) rotate(-90)`);
    });
    Y.tracks.forEach((t) => {
      if (!t.scales) return;
      t.block.forEach((axis, i) => {
        if (i && axis.sync) return;
        const ticks = tickOf(axis, t.scales[i], t.len, true);
        ticks.forEach(([v, x]) => {
          const y = t.at + t.scales[i](v);
          if (!i && !axis.col.bare) X.tracks.forEach((q) => line(q.at, y, q.at + q.len, y));
          write(i ? wide + 8 : -8, y, x, i ? 'start' : 'end');
        });
        if (!i && !axis.col.dim && !t.scales[i].base && !pieAxis) { const [a, b] = t.scales[i].domain(); if (a < 0 && b > 0) X.tracks.forEach((q) => line(q.at, t.at + t.scales[i](0), q.at + q.len, t.at + t.scales[i](0), 'var(--cds-chart-axis)')); }
        const title = named(axis.col);
        if (title) (i ? [fit(el, title, t.len + 6)] : lines2(title, t.len + 6)).forEach((q, n) => bg.append('text').attr('text-anchor', 'middle').attr('transform', `translate(${i ? wide + right - 6 : -leftAxis + 8 + 14 * n},${t.at + t.len / 2}) rotate(-90)`).text(q).call(styleText));
      });
    });
    X.tracks.forEach((t) => {
      if (!t.scales) return;
      t.block.forEach((axis, i) => {
        if (i && axis.sync) return;
        const ticks = tickOf(axis, t.scales[i], t.len, false);
        if (!i && !axis.col.bare) ticks.forEach(([v]) => { const x = t.at + t.scales[i](v); Y.tracks.forEach((q) => line(x, q.at, x, q.at + q.len)); });
        if (!i && !axis.col.dim && !t.scales[i].base && !pieAxis) { const [a, b] = t.scales[i].domain(); if (a <= 0 && b >= 0) Y.tracks.forEach((q) => line(t.at + t.scales[i](0), q.at, t.at + t.scales[i](0), q.at + q.len, 'var(--cds-chart-axis)')); }
        const put = (y, ty) => {
          upright(el, ticks.map(([v, x]) => [t.at + t.scales[i](v), x]), t.at - (i || X.tracks.length > 1 ? gapX / 2 : 8), t.at + t.len + (X.tracks.length > 1 ? gapX / 2 + beside : right + beside)).forEach((d) => write(d[0], y, d[1], 'middle'));
          const title = named(axis.col);
          if (title) (i ? [fit(el, title, t.len + gapX)] : lines2(title, t.len + gapX * 0.6)).forEach((q, n) => write(t.at + t.len / 2, ty + 14 * n, q, 'middle'));
        };
        if (i) put(-labelTop - 8, -labelTop - 26);
        else { put(H + 13, H + 31); if (long) put(-labelTop - 8 - (twinX ? 40 : 0), -labelTop - 12 - 14 * xTitles - (twinX ? 40 : 0)); }
      });
    });

    // --- the marks, now as shapes ---
    const clipId = `tek-clip-${name}`;
    const limited = s.ys.concat(s.xs).some((b) => b.some((a) => a.min !== undefined || a.max !== undefined || a.log));
    const trended = s.layers.some((L) => L.trend);
    const clipOf = (m) => (limited ? `url(#${clipId}-${m.y.t}-${m.x.t})` : null);
    if (limited || trended) {
      const defs = f.svg.append('defs');
      Y.tracks.forEach((t, i) => X.tracks.forEach((q, j) => defs.append('clipPath').attr('id', `${clipId}-${i}-${j}`).append('rect').attr('x', q.at - 1).attr('y', t.at - 1).attr('width', q.len + 2).attr('height', t.len + 2)));
    }
    // Where a mark is drawn: cut to its own pane, never over the next one.
    const within = (gg, m) => {
      if (!limited) return gg;
      const k = `pane-${m.y.t}-${m.x.t}`, had = gg.select(`.${k}`);
      return had.empty() ? gg.append('g').attr('class', k).attr('clip-path', clipOf(m)) : had;
    };
    const mid = (S, m, up) => {
      const w_ = up ? m.y : m.x, t = S.tracks[w_.t], L = up ? m.L.y : m.L.x;
      return t.scales ? t.at + t.scales[L[1]](up ? m.vy : m.vx) : t.at + (up ? stepY : stepX) * (w_.i + 0.5);
    };
    const along = (m, v) => {
      const up = stands(m.L), t = up ? Y.tracks[m.y.t] : X.tracks[m.x.t], q = t.scales[(up ? m.L.y : m.L.x)[1]];
      const nowhere = q.base ? v <= 0 : v === 0 && (up ? s.ys : s.xs)[(up ? m.L.y : m.L.x)[0]][(up ? m.L.y : m.L.x)[1]].col.type === 'date';
      return t.at + q(nowhere ? q.domain()[0] : v);
    };
    const card = d3.lab(getComputedStyle(el).getPropertyValue('--color-panel').trim() || '#fff');
    const near = (c, to, by = 6) => { const q = d3.lab(c); return Math.hypot(q.l - to.l, q.a - to.a, q.b - to.b) < by; };
    // The colour of the card, or of the sheet in Tableau: a hole there, and here.
    const ground = d3.lab(s.ground || '#ffffff');
    const pale = (c) => near(c, card) || near(c, ground);
    // Pies alone on the sheet: the largest fills it, the others by their share.
    const onlyPies = kinds.has('Pie') && Y.tracks.length === 1 && X.tracks.length === 1 && (Y.tracks[0].bands || [1]).length === 1 && (X.tracks[0].bands || [1]).length === 1
      && s.layers.every((L) => L.mark === 'Pie' || L.mark === 'Circle') && [...new Set(marks.map((m) => `${m.vy ?? ''}|${m.vx ?? ''}`))].length === 1;
    const piesMost = d3.max(s.layers, (L) => L.scale || 1);
    // Room beside and above them for their labels.
    const beside_ = onlyPies ? marks.filter((m) => m.L.mark === 'Pie' && m.L.labels).map((m) => text(m).split('\n')) : [];
    const pieR = Math.max(30, Math.min(114, H / 2 - (beside_.length ? 4 + 14 * d3.max(beside_, (t) => t.length) : 6),
      wide / 2 - (beside_.length ? Math.min(wide * 0.3, d3.max(measure(el, beside_.flat())) + 12) : 6)));
    const cellR = Math.min(stepY || Infinity, stepX || Infinity, 64) / 2 - 2;
    const all = [];       // what the pointer can be on
    let unsized = false;    // marks packed by size that have none
    const layerNodes = [];
    s.layers.forEach((L, li) => {
      const gg = body.append('g').attr('fill-opacity', L.alpha ?? null).attr('stroke-opacity', L.alpha ?? null);
      const mine = marks.filter((m) => m.li === li);
      L.group = gg;
      const real = mine.filter((m) => !m.gap && !m.boxed);
      const up = stands(L), scale = L.scale || 1;
      real.forEach((m) => { m.color = inkFor(L, m.r); m.cx = onlyPies ? wide / 2 : mid(X, m, false); m.cy = onlyPies ? H / 2 : mid(Y, m, true); });
      // Size by a number: its area; by names: the first the largest.
      const steps = L.size && L.size.dim ? new Map([...new Map(real.map((m) => [idOf(m.r[L.size.name]), m.r[L.size.name]]))].sort((a, b) => ordered(a[1], b[1])).map(([id], i, l) => [id, l.length < 2 ? 1 : 1 - 0.65 * i / (l.length - 1)])) : null;
      const most = L.size && !steps ? d3.max(real, (m) => Math.abs(m.r[L.size.name]) || 0) || 1 : 1;
      const bySize = (m) => (!L.size ? 1 : steps ? steps.get(idOf(m.r[L.size.name])) : Math.sqrt((Math.abs(m.r[L.size.name]) || 0) / most));
      const add = (m, node, hit) => {
        m.node = node; m.hit = hit; layerNodes.push(m);
        // What a fixed axis leaves out cannot be pointed at or labelled.
        // A bar that goes past its end can, where it is seen.
        const t = Y.tracks[m.y.t], q = X.tracks[m.x.t], a = m.tipAt, b = m.box || { x: a.x, y: a.y, w: 0, h: 0 };
        if (limited) {
          if (b.w < 0 || b.h < 0 || b.x > q.at + q.len + 2 || b.x + b.w < q.at - 2 || b.y > t.at + t.len + 2 || b.y + b.h < t.at - 2) return;
          m.tipAt = { x: Math.max(q.at, Math.min(q.at + q.len, a.x)), y: Math.max(t.at, Math.min(t.at + t.len, a.y)) };
          m.cut = m.box && Math.hypot(m.tipAt.x - a.x, m.tipAt.y - a.y) > 2;
        }
        all.push(m);
      };
      if (L.layout) { packed(L, real, gg, add); return; }
      if (L.mark === 'Bar' || L.mark === 'GanttBar') {
        // Across a band, or a stretch of a continuous axis.
        const bandLen = up ? stepX : stepY;
        const onAxis = up ? L.x : L.y;
        const part = share(L.scale);
        let thick = bandLen * part;
        if (onAxis) {
          const at = [...new Set(real.map((m) => Math.round(up ? m.cx : m.cy)))].sort((a, b) => a - b);
          const step = d3.min(d3.pairs(at), ([a, b]) => b - a) || 32;
          thick = Math.max(1, L.thick ? Math.min(step, L.thick) : step * part);
        }
        const bin = onAxis && (up ? s.xs : s.ys)[onAxis[0]][onAxis[1]];
        if (bin && bin.step) {
          // Beside each other, with a thin line between.
          const S = up ? X : Y, len = (m) => { const q = S.tracks[(up ? m.x : m.y).t].scales[onAxis[1]]; return q(bin.step) - q(0); };
          real.forEach((m) => { if (up) m.cx += len(m) / 2; else m.cy += len(m) / 2; });
          thick = Math.max(1, Math.abs(len(real[0] || { x: { t: 0 }, y: { t: 0 } })) - 1);
        } else thick = Math.max(1, Math.min(120, thick));
        thick = Math.max(1, Math.min(bin && bin.step ? Infinity : 120, thick));
        (L.loose || L.size ? real.slice().sort((a, b) => bySize(b) - bySize(a) || rankOf(L, b.r) - rankOf(L, a.r)) : real).forEach((m) => {
          const a = along(m, m.from), b = along(m, m.to), c = up ? m.cx : m.cy;
          const t = L.mark === 'Bar' && L.size ? Math.max(1, thick * bySize(m)) : thick;
          let lo = Math.min(a, b), len = Math.abs(b - a);
          if (L.mark === 'GanttBar' && len < 2) { lo -= 1; len = 2; }
          if (m.stacked && !m.end && len > 3) { len -= 1; if (up) lo += 1; }
          let box = up ? { x: c - t / 2, y: lo, w: t, h: len } : { x: lo, y: c - t / 2, w: len, h: t };
          if (limited) {
            // As much of it as its pane shows.
            const q = X.tracks[m.x.t], z = Y.tracks[m.y.t], x = Math.max(box.x, q.at - 1), y = Math.max(box.y, z.at - 1);
            box = { x, y, w: Math.min(box.x + box.w, q.at + q.len + 1) - x, h: Math.min(box.y + box.h, z.at + z.len + 1) - y };
          }
          const node = within(gg, m).append('rect').attr('x', box.x).attr('y', box.y).attr('width', Math.max(0, box.w)).attr('height', Math.max(0, box.h)).style('fill', m.color);
          m.box = box; m.tipAt = up ? { x: c, y: b } : { x: b, y: c };
          add(m, node, (px, py) => px >= box.x - 1 && px <= box.x + box.w + 1 && py >= box.y - 1 && py <= box.y + box.h + 1);
        });
        return;
      }
      if (L.mark === 'Line' || L.mark === 'Area' || L.mark === 'Polygon') {
        const splits = L.split.filter((n) => !(L.path && n === L.path.name));
        d3.groups(mine, (m) => `${m.y.t}|${m.x.t}|${L.path && !L.y ? m.y.i : ''}|${L.path && !L.x ? m.x.i : ''}|${m.gap ? m.series : L.mark === 'Area' ? L.split.map((n) => idOf(m.r[n])).join(SEP) : splits.map((n) => idOf(m.r[n])).join(SEP)}`).forEach(([, pts]) => {
          pts.forEach((m) => { m.cx = mid(X, m, false); m.cy = mid(Y, m, true); });
          if (L.path) pts.sort((a, b) => ordered(a.r[L.path.name], b.r[L.path.name]));
          else pts.sort((a, b) => (up ? a.cx - b.cx : a.cy - b.cy));
          const lead = pts.find((m) => !m.gap) || pts[0], color = inkFor(L, lead.r);
          let node;
          if (L.mark === 'Area') {
            const shape = up ? d3.area().x((m) => m.cx).y0((m) => along(m, m.from)).y1((m) => along(m, m.to))
              : d3.area().y((m) => m.cy).x0((m) => along(m, m.from)).x1((m) => along(m, m.to));
            node = within(gg, lead).append('path').attr('d', shape(pts)).style('fill', color).attr('fill-opacity', L.alpha ?? (L.split.length ? 0.85 : 0.7));
            if (pts.length === 1) node.attr('d', up ? `M${lead.cx - 2},${along(lead, lead.from)}V${along(lead, lead.to)}h4V${along(lead, lead.from)}Z` : `M${along(lead, lead.from)},${lead.cy - 2}H${along(lead, lead.to)}v4H${along(lead, lead.from)}Z`);
            pts.forEach((m) => { if (up) m.cy = along(m, m.to); else m.cx = along(m, m.to); });
          } else {
            const shape = d3.line().x((m) => m.cx).y((m) => m.cy);
            const poly = L.mark === 'Polygon';
            node = within(gg, lead).append('path').attr('d', shape(pts) + (poly ? 'Z' : '')).style('fill', poly ? color : 'none').style('stroke', poly ? 'var(--color-panel)' : color)
              .attr('stroke-width', poly ? 0.5 : Math.max(1, Math.min(8, 2 * scale))).attr('stroke-linejoin', 'round').attr('stroke-linecap', 'round');
            // Coloured by a number, or a value of each point's own: piece by piece.
            const own = L.color && (!L.color.dim || pts.some((m) => idOf(m.r[L.color.name]) !== idOf(lead.r[L.color.name])));
            if (!poly && own) {
              node.remove();
              node = within(gg, lead).append('g');
              d3.pairs(pts, (a, b) => node.append('path').attr('d', shape([a, b])).style('fill', 'none').style('stroke', inkFor(L, b.r)).attr('stroke-width', Math.max(1, Math.min(8, 2 * scale))).attr('stroke-linecap', 'round'));
            }
            if (!poly && (pts.length === 1 || (L.markers))) {
              within(gg, lead).append('g').selectAll('circle').data(pts).join('circle').attr('r', pts.length === 1 ? 3 : 2.5).attr('cx', (m) => m.cx).attr('cy', (m) => m.cy).style('fill', (m) => inkFor(L, m.r)).each(function dot(m) { m.dot = d3.select(this); });
            }
          }
          pts.filter((m) => !m.gap).forEach((m) => { m.tipAt = { x: m.cx, y: m.cy }; m.near = true; m.up = up; add(m, node, null); });
        });
        return;
      }
      if (L.mark === 'Pie') {
        const R = Math.min(stepX || 64, stepY || 64, 220) / 2 - (L.labels ? 20 : 8);
        const wholes = d3.groups(real, (m) => `${m.y.t}|${m.x.t}|${m.y.i}|${m.x.i}|${m.vy ?? ''}|${m.vx ?? ''}`);
        const size = new Map(wholes.map(([k, p]) => [k, L.size && !(L.angle && L.size.name === L.angle.name) ? d3.sum(p, (m) => Math.abs(m.r[L.size.name]) || 0) : 1]));
        const big = d3.max(size.values()) || 1;
        wholes.forEach(([k, p]) => {
          const r = Math.max(4, (onlyPies ? pieR * scale / piesMost : s.ys.length || s.xs.length ? Math.min(40, 14 * scale) : R) * Math.sqrt(size.get(k) / big));
          const parts = p.filter((m) => slice(m) > 0).sort((a, b) => rankOf(L, a.r) - rankOf(L, b.r));
          const arc = d3.arc().innerRadius(0).outerRadius(r);
          d3.pie().sort(null).value(slice)(parts).forEach((a) => {
            const m = a.data, node = within(gg, m).append('path').attr('transform', `translate(${m.cx},${m.cy})`).attr('d', arc(a)).style('fill', m.color).style('stroke', 'var(--color-panel)').attr('stroke-width', parts.length > 1 ? 1 : 0);
            const [ox, oy] = arc.centroid(a), full = a.endAngle - a.startAngle;
            m.tipAt = { x: m.cx + ox, y: m.cy + oy };
            const mid_ = (a.startAngle + a.endAngle) / 2;
            m.beside = [m.cx + Math.sin(mid_) * (r + 7), m.cy - Math.cos(mid_) * (r + 7), Math.sin(mid_)];
            add(m, node, (px, py) => {
              const dx = px - m.cx, dy = py - m.cy;
              if (dx * dx + dy * dy > r * r) return false;
              const t = (Math.atan2(dx, -dy) + 2 * Math.PI) % (2 * Math.PI);
              return t >= a.startAngle && t <= a.endAngle;
            });
          });
        });
        return;
      }
      if (L.mark === 'Text') { real.forEach((m) => { m.tipAt = { x: m.cx, y: m.cy }; add(m, null, null); m.near = true; }); return; }
      // Circles, squares and shapes; squares in a grid fill their cell.
      const shapeAt = L.shape && new Map([...new Set(real.map((m) => idOf(m.r[L.shape.name])))].sort((a, b) => ordered(a, b)).map((id, i) => [id, SYMBOLS[i % SYMBOLS.length]]));
      const drawnAs = (m) => {
        if (!L.shape) return L.symbol;
        const k = keyOf(m.r[L.shape.name], L.shape), given_ = (L.shape.shapes || []).find((x) => x[0] === k);
        return given_ ? given_[1] : shapeAt.get(idOf(m.r[L.shape.name]));
      };
      L.drawnAs = drawnAs;
      const top_ = cells ? Math.max(6, cellR) : Math.max(8, Math.min(26, 13 * Math.max(0.6, scale)));
      const lots = real.length > 400 ? 0.8 : 1;
      // A donut's hole goes by the pie's own measure, a dot in a cell by the
      // cell; one at the end of a thin bar is wider than the bar.
      const hole = !cells && kinds.has('Pie'), dot = cells ? Math.max(4, Math.min(stepX, stepY) / 4) : hole ? 14 : 4;
      const bar = s.layers.find((q) => q.mark === 'Bar');
      // Dots along one line: small ones still show in a wide column.
      const strip = cells || (up ? L.x : L.y) ? 0 : Math.min(4, (up ? stepX : stepY) * 0.28 * scale);
      const over = bar && !L.size && (share(bar.scale) < 0.35) ? Math.min(24, (stands(bar) ? stepX : stepY) * share(bar.scale) * 0.8) : 0;
      const mates = new Map();
      if (cells) {
        d3.groups(real, (m) => `${m.y.t}|${m.x.t}|${m.y.i}|${m.x.i}`).forEach(([, list]) => {
          const step = Math.min(cellR * 2 + 2, (stepX - 6) / list.length);
          list.forEach((m, i) => { mates.set(m, list.length); if (list.length > 1) m.cx += (i - (list.length - 1) / 2) * step; m.most = Math.max(1.5, step / 2 - 0.5); });
        });
      }
      real.slice().sort((a, b) => bySize(b) - bySize(a)).forEach((m) => {
        if (cells && L.mark === 'Square' && !L.size && mates.get(m) === 1) {
          const box = { x: m.cx - stepX / 2 + 1, y: m.cy - stepY / 2 + 1, w: stepX - 2, h: stepY - 2 };
          const node = gg.append('rect').attr('x', box.x).attr('y', box.y).attr('width', box.w).attr('height', box.h).attr('class', 'tek-cell').style('fill', m.color);
          m.box = box; m.filled = true; m.tipAt = { x: m.cx, y: m.cy };
          add(m, node, (px, py) => px >= box.x && px <= box.x + box.w && py >= box.y && py <= box.y + box.h);
          return;
        }
        let r = L.size ? Math.max(1.5, top_ * bySize(m)) : Math.max(1.5, Math.min(cells ? cellR : Infinity, Math.max(dot * scale, strip) * lots), over);
        if (onlyPies) r = pieR * scale / piesMost;
        if (m.most < r) r = m.most;
        if (pale(m.color) || (hole && near(m.color, ground, 15))) m.color = hole ? 'var(--color-panel)' : String(d3.rgb(card));
        const sym = symbol(drawnAs(m), r), faint = !hole && !sym.line && pale(m.color);
        const node = within(gg, m).append('path').attr('transform', `translate(${m.cx},${m.cy})`).attr('d', sym.d).style('fill', sym.line ? 'none' : m.color).style('stroke', sym.line ? m.color : faint ? 'var(--cds-text-secondary)' : 'var(--color-panel)').attr('stroke-width', sym.line ? 1.5 : faint ? 1 : 0.5).attr('fill-opacity', sym.line ? null : L.alpha ?? (hole || faint ? 1 : 0.85));
        m.r0 = r; m.tipAt = { x: m.cx, y: m.cy };
        add(m, node, (px, py) => Math.hypot(px - m.cx, py - m.cy) <= r + 2);
      });
    });

    // Marks the colour of the page, where there are no others: an outline.
    if (all.every((m) => pale(m.color || m.L.paint))) all.forEach((m) => { if (m.node && m.L.mark !== 'Line') m.node.style('stroke', 'var(--cds-chart-axis)').attr('stroke-width', 1).attr('stroke-opacity', 1); });

    // --- labels, as many as stand clear of each other ---
    function text(m) {
      return (m.L.says ? words(m.L.says, s, m.r, m.r[M] || valueOf(m)) : (() => { const c = valueOf(m); return c ? say(m.r, c) : ''; })()).trim();
    }
    function valueOf(m) {
      const c = m.L.angle || (m.L.y && stands(m.L) ? s.ys[m.L.y[0]][m.L.y[1]].col : m.L.x ? s.xs[m.L.x[0]][m.L.x[1]].col : m.L.y ? s.ys[m.L.y[0]][m.L.y[1]].col : (s.melt && m.r[M]) || m.L.size || (m.L.color && !m.L.color.dim ? m.L.color : null));
      return c && c.name === V ? m.r[M] || c : c;
    }
    const put = clear(), wrote = [];
    s.layers.forEach((L, li) => {
      if (!L.labels && L.mark !== 'Text') return;
      const mine = all.filter((m) => m.li === li);
      d3.groups(mine, (m) => `${m.y.t}|${m.x.t}|${L.split.filter((n) => (L.mark === 'Line' ? !(L.path && n === L.path.name) : L.color && n === L.color.name)).map((n) => idOf(m.r[n]))}`).forEach(([, list]) => {
        const some = labelled(L, list.map((m) => ({ v: stands(L) ? m.vy : m.vx })));
        const lines_ = list.map((m) => text(m).split('\n').map((t) => t.trim()).filter(Boolean));
        const wides = lines_.map((t) => (t.length ? d3.max(measure(el, t)) : 0));
        list.forEach((m, i) => {
          let t = lines_[i], ww = wides[i];
          if (!t.length || m.cut || !some({ v: stands(L) ? m.vy : m.vx }, i)) return;
          const up = stands(L), hh = 13;
          let x = m.tipAt.x, y = m.tipAt.y, anchor = 'middle', ink = 'var(--color-fg)';
          if (L.layout || m.filled || (L.mark === 'Bar' && m.stacked) || (m.r0 && ww <= m.r0 * 2 - 2)) {
            // Inside its mark, where it fits.
            const bw = m.box ? m.box.w : m.r0 * 2, bh = m.box ? m.box.h : m.r0 * 1.8;
            if (L.layout) { t = t.map((q) => (measure(el, [q])[0] > bw - 6 && bw > 30 ? fit(el, q, bw - 6) : q)); while (t.length && t.length * hh > bh - 2) t = t.slice(0, -1); ww = t.length ? d3.max(measure(el, t)) : 0; }
            if (!t.length || ww > bw - 2 || t.length * hh > bh + (m.filled ? 6 : 0)) return;
            if (m.box) { x = m.box.x + m.box.w / 2; y = m.box.y + m.box.h / 2; }
            ink = (L.alpha !== undefined && L.alpha < 0.4) || m.color === 'var(--color-panel)' ? ink : inkOf(m.color);
          } else if (m.beside) {
            // Beside its slice, each line of its own.
            [x, y] = m.beside;
            anchor = Math.abs(m.beside[2]) < 0.25 ? 'middle' : m.beside[2] > 0 ? 'start' : 'end';
            const room_ = anchor === 'middle' ? wide : anchor === 'start' ? wide + right - x - 2 : x + left - 2;
            t = t.map((q) => fit(el, q, Math.max(20, room_)));
            ww = d3.max(measure(el, t));
            if (anchor === 'middle') y += Math.sign(y - m.cy) * (hh / 2) * (t.length - 1);
          } else {
            const bar_ = L.mark === 'Bar' || L.mark === 'GanttBar';
            if (bar_ && !up && t.length * hh > stepY && s.ys.length === 0) { t = [t.join(' ')]; ww = measure(el, t)[0]; }
            const more = (t.length - 1) * hh / 2;      // several lines, away from the mark
            if (L.mark === 'Bar' || L.mark === 'GanttBar') {
              const neg = m.to < m.from;
              if (up) y += neg ? 9 + more : -8 - more; else { t = t.map((q) => fit(el, q, Math.max(40, W * 0.3))); if (t.some((q) => /\d…$/.test(q))) return; ww = d3.max(measure(el, t)); anchor = neg ? 'end' : 'start'; x += neg ? -5 : 5; if (neg && x - ww < X.tracks[m.x.t].at) return; }
              if (up && L.x === null && ww > Math.max(stepX * 1.4, 26)) return;
            } else if (L.mark === 'Line' && L.only && up && (L.only.first || L.only.last) && list.length > 1) {
              // At a line's end, beside it.
              const first = i === 0, room_ = first ? x + leftAxis - 8 : wide + right - x - 8;
              if (ww <= room_) { anchor = first ? 'end' : 'start'; x += first ? -7 : 7; } else y -= 9 + more;
            } else if (m.r0) y += m.r0 + 8 + more;
            else if (L.mark !== 'Text') y -= 9 + more;
          }
          const x0 = anchor === 'middle' ? x - ww / 2 : anchor === 'end' ? x - ww : x;
          if (anchor === 'middle' && (x0 < -leftAxis || x0 + ww > wide + right + beside)) x = Math.max(-leftAxis + ww / 2 + 1, Math.min(wide + right - ww / 2 - 2, x));
          const ok = t.every((q, n) => { const yy = y + (n - (t.length - 1) / 2) * hh; return m.r0 && !m.beside && y === m.tipAt.y || m.box && t.length > 1 && ink !== 'var(--color-fg)' ? true : put(anchor === 'middle' ? x - ww / 2 : x0, yy, ww); });
          if (!ok) return;
          const node = front.append('text').attr('x', x).attr('text-anchor', anchor).call(styleText, ink);
          node.selectAll('tspan').data(t).join('tspan').attr('x', x).attr('y', (q, n) => y + (n - (t.length - 1) / 2) * hh).attr('dy', '0.32em').text((q) => q);
          if (ink === 'var(--color-fg)') node.style('paint-order', 'stroke').style('stroke', 'var(--color-panel)').attr('stroke-width', 3).attr('stroke-linejoin', 'round');
          wrote.push([node, m]);
        });
      });
    });

    // --- reference lines: bands under the marks, lines and their words over them ---
    const said_ = (v, q, c) => (c.type === 'date' ? brief(new Date(v).toISOString(), c) : value(v, q.fmt ? { ...c, fmt: q.fmt } : c));
    const ruled = [], tones = {}, GREY = (a) => ['var(--color-fg)', a];
    refs.forEach((o) => {
      const { q, up, vals, col } = o, T = (up ? Y : X).tracks[up ? o.y : o.x], O = (up ? X : Y).tracks[up ? o.x : o.y], sc = T.scales[o.ai];
      const [lo, hi] = d3.extent(sc.domain(), Number), step = up ? stepX : stepY, narrow = o.cell !== null && O.bands;
      const from = narrow ? O.at + step * o.cell : O.at, to = narrow ? from + step : O.at + O.len;
      const place_at = (v) => T.at + sc(Math.max(lo, Math.min(hi, v)));
      const fill = (a, b, [ink, alpha]) => {
        const p = place_at(a), r = place_at(b), at = Math.min(p, r), n = Math.abs(p - r);
        if (!alpha || n < 0.5) return;
        // One tone is one layer: it is no darker where two bands cross.
        (tones[ink + alpha] ||= shade.append('g').attr('opacity', alpha)).append('rect').attr('class', 'tek-band').attr('x', up ? from : at).attr('y', up ? at : from).attr('width', up ? to - from : n).attr('height', up ? n : to - from).style('fill', ink);
      };
      if (q.how === 'box') {
        // As Tableau's: half as wide as its column, over the marks, darker
        // below the median, and a stem only where there are columns or rows.
        const a = from + (to - from) / 4, b = to - (to - from) / 4, names = up ? s.across : s.down, seen = q.seen ?? 0.655;
        const place = vals.map(place_at), GREYS = ['#9a9a9a', '#d3d3d3'];
        const rule = (p, w, x1 = a, x2 = b) => rules.append('line').attr('class', 'tek-ref').attr('x1', up ? x1 : p).attr('x2', up ? x2 : p).attr('y1', up ? p : x1).attr('y2', up ? p : x2).style('stroke', 'var(--cds-text-secondary)').attr('stroke-width', w);
        [1, 2].forEach((i) => rules.append('rect').attr('class', 'tek-band').attr('x', up ? a : Math.min(place[i], place[i + 1])).attr('y', up ? Math.min(place[i], place[i + 1]) : a)
          .attr('width', up ? b - a : Math.abs(place[i + 1] - place[i])).attr('height', up ? Math.abs(place[i + 1] - place[i]) : b - a).style('fill', q.fill ? q.fill[0] : GREYS[i - 1]).attr('fill-opacity', seen * (q.fill && i === 2 ? 0.6 : 1)));
        vals.forEach((v, i) => { if (i !== 2 && v >= lo && v <= hi) rule(place[i], i % 4 ? 1 : 2); });
        if (names.length) [[0, 1], [3, 4]].forEach(([i, j]) => {
          rules.append('line').attr('class', 'tek-stem').attr('x1', up ? (a + b) / 2 : place[i]).attr('x2', up ? (a + b) / 2 : place[j]).attr('y1', up ? place[i] : (a + b) / 2).attr('y2', up ? place[j] : (a + b) / 2).style('stroke', 'var(--cds-text-secondary)');
        });
        const said = ['Upper Whisker', 'Upper Hinge', 'Median', 'Lower Hinge', 'Lower Whisker'].map((name, i) => ({ id: '', name, v: null, text: said_(vals[4 - i], q, col) }));
        const [l, h] = d3.extent(place);
        ruled.push({ hit: (x, y) => (up ? x >= a && x <= b && y >= l - 3 && y <= h + 3 : y >= a && y <= b && x >= l - 3 && x <= h + 3), show: [col.title || col.label, said] });
        return;
      }
      const other = q.to && refs.find((x) => x.k === o.k && x.q.id === q.to);
      if (other && refs.indexOf(other) > refs.indexOf(o)) fill(vals[0], other.vals[0], q.fill || other.q.fill || GREY(0.16));
      if (q.steps || q.tiles) {
        // Tableau's greys, from dark to light; from the middle out if symmetric.
        const areas = d3.pairs([...(q.below ? [lo] : []), ...vals, ...(q.above ? [hi] : [])]), n = q.symmetric ? Math.ceil(areas.length / 2) : areas.length;
        areas.forEach(([a, b], i) => {
          const k = q.symmetric ? n - 1 - Math.min(i, areas.length - 1 - i) : i, part = n < 2 ? 0.4 : (q.reverse ? n - 1 - k : k) / (n - 1);
          fill(a, b, q.fill || GREY(0.225 - 0.17 * part));
        });
      }
      if (q.fill_below) fill(lo, vals[0], q.fill_below);
      if (q.fill_above) fill(vals[0], hi, q.fill_above);
      vals.forEach((v, i) => {
        if (v < lo || v > hi) return;
        const p = place_at(v), said = said_(v, q, col);
        if (!q.bare) {
          rules.append('line').attr('class', 'tek-ref').attr('x1', up ? from : p).attr('x2', up ? to : p).attr('y1', up ? p : from).attr('y2', up ? p : to)
            .style('stroke', q.ink ? q.ink[0] : 'var(--cds-text-secondary)').attr('stroke-opacity', q.ink ? q.ink[1] : 0.8).attr('stroke-width', q.width || 1).attr('stroke-dasharray', q.dash || null);
          ruled.push({ hit: (x, y) => Math.abs((up ? y : x) - p) <= 3 && (up ? x : y) >= from && (up ? x : y) <= to, show: [`${q.word}${q.word && ' '}${col.title || col.label}: ${said}`, []] });
        }
        if (!q.says || !o.named) return;
        const t = q.says.map((x) => (typeof x === 'string' ? x : x.v ? said : `${fmt(q.steps[i], 'number')}%`)).join('').trim(), ww = measure(el, [t])[0];
        // Along its line: over its start, or beside its foot.
        if (!t || ((up || q.turn) && ww > to - from)) return;
        const side_ = q.align || 'left', left_ = !up && !q.turn && p + 4 + ww > wide + right;
        if (left_ && p - 4 - ww < T.at) return;
        const x = !up ? p + (left_ ? -4 : 4) : side_ === 'right' ? to - 3 : side_ === 'center' ? (from + to) / 2 : from + 3;
        const half = q.turn ? ww / 2 + 3 : 7, y = !up ? (q.valign === 'top' ? from + half : q.valign === 'center' ? (from + to) / 2 : to - half) : p + (q.valign === 'bottom' || p - 12 < -top ? 8 + (q.width || 1) / 2 : -7 - (q.width || 1) / 2);
        const beside = p + 16 > wide + right ? p - 9 : p + 9, turned = q.turn ? `rotate(${q.turn} ${beside} ${y})` : null;
        rules.append('text').attr('x', turned ? beside : x).attr('y', y).attr('transform', turned).attr('dy', '0.32em').attr('text-anchor', turned ? 'middle' : up ? { left: 'start', center: 'middle', right: 'end' }[side_] : left_ ? 'end' : 'start').text(t)
          .call(styleText, q.word_ink).style('paint-order', 'stroke').style('stroke', 'var(--color-panel)').attr('stroke-width', 3).attr('stroke-linejoin', 'round');
      });
    });

    // --- trend lines: across each pane, one for each colour ---
    s.layers.forEach((L, li) => {
      const q = L.trend, up = stands(L), O = up ? X : Y, T = up ? Y : X, axis = up ? L.x : L.y, value_ = up ? L.y : L.x;
      const names = up ? s.across : s.down, c = axis ? (up ? s.xs : s.ys)[axis[0]][axis[1]].col : names[names.length - 1];
      const out = value_ && (up ? s.ys : s.xs)[value_[0]][value_[1]].col;
      if (!q || !c || !out || out.type !== 'number' || (c.type !== 'number' && c.type !== 'date')) return;
      // Dates by the day, as Tableau counts them; names by their place.
      const day = axis && c.type === 'date', xOf = (m) => (!axis ? (up ? m.x.i : m.y.i) : day ? (up ? m.vx : m.vy) / 864e5 + 25569 : up ? m.vx : m.vy);
      const own = marks.filter((m) => m.li === li && !m.gap && !(SUM in m.r) && (axis || m.r[c.name] !== null));
      const pooled = (q.without || []).some((n) => [...s.down, ...s.across].some((d) => d.name === n));
      const factors = [...s.down, ...s.across].filter((d) => (axis || d !== c) && !(q.without || []).includes(d.name)).map((d) => d.name);
      // By colour, unless the colour is only what the rows or columns say
      // again, or every mark has its own.
      const pane = (m) => `${m.y.t}|${m.x.t}`, tinted = q.by && ![...s.down, ...s.across].some((d) => d.name === q.by)
        && new Set(own.map((m) => pane(m) + SEP + idOf(m.r[q.by]))).size < own.length, by = (m) => (tinted ? idOf(m.r[q.by]) : '');
      const fits = d3.groups(own, (m) => `${pooled ? factors.map((n) => idOf(m.r[n])).join(SEP) : pane(m)}${SEP}${by(m)}`);
      fits.forEach(([, ms]) => {
        const fit = trendOf(ms.map((m) => [xOf(m), up ? m.vy : m.vx]), q);
        if (!fit || q.bare) return;
        new Map(ms.map((m) => [pane(m), m])).forEach((m) => {
          const o = O.tracks[(up ? m.x : m.y).t], t = T.tracks[(up ? m.y : m.x).t], sc = t.scales[value_[1]], along = axis && o.scales[axis[1]], step = up ? stepX : stepY;
          const places = d3.extent(ms, xOf), [a, b] = axis ? [o.at, o.at + o.len] : places.map((i) => o.at + step * (i + 0.5));
          const at = d3.range(65).map((i) => a + (b - a) * i / 64), xs = at.map((p) => (!axis ? (p - o.at) / step - 0.5 : day ? +along.invert(p - o.at) / 864e5 + 25569 : +along.invert(p - o.at)));
          const put = (ys) => ys.map((y, i) => { const v = t.at + sc(y); return [at[i], Number.isFinite(v) ? Math.max(-1e4, Math.min(1e4, v)) : NaN]; });
          const line = d3.line(up ? (d) => d[0] : (d) => d[1], up ? (d) => d[1] : (d) => d[0]).defined((d) => !Number.isNaN(d[1]));
          const flat = ['Line', 'Area'].includes(L.mark), over = ['Bar', 'Area', 'GanttBar'].includes(L.mark);
          const ink = tinted ? [m.color, 1] : q.ink || ['var(--cds-text-secondary)', 1];
          const gg = body.insert('g', () => (over ? L.group.node().nextSibling : L.group.node())).attr('clip-path', `url(#${clipId}-${m.y.t}-${m.x.t})`).style('pointer-events', 'none');
          const path = (d, name, w, dash) => gg.append('path').attr('class', name).attr('d', line(d)).style('fill', 'none').style('stroke', ink[0]).attr('stroke-opacity', ink[1]).attr('stroke-width', w).attr('stroke-dasharray', dash || null);
          const main = put(xs.map(fit.at)), dash = q.dash ?? (flat ? '5 3' : '');
          if (q.likely) [0, 1].forEach((i) => path(put(xs.map((x) => fit.ends(x)[i])), 'tek-likely', 0.75, flat ? '1 1.5' : ''));
          path(main, 'tek-trend', q.width || 1.5, dash);
          const near_ = (p) => main[Math.round((p - a) / (b - a || 1) * 64)];
          const n6 = d3.format('.6~g'), x_ = c.title || c.label, y_ = out.title || out.label;
          const said = [axis && !q.degree && { name: fit.ly ? `ln(${y_})` : y_, text: `${n6(fit.slope)} × ${fit.lx ? `ln(${x_})` : x_}${fit.start ? ` ${fit.start < 0 ? '−' : '+'} ${n6(Math.abs(fit.start))}` : ''}` },
            // Of one line only: with several, Tableau's are of them all.
            fits.length === 1 && fit.r2 !== null && { name: 'R-Squared', text: d3.format('.4~f')(fit.r2) },
            fits.length === 1 && fit.p !== null && { name: 'P-value', text: fit.p < 0.0001 ? '< 0.0001' : d3.format('.4~g')(fit.p) }].filter(Boolean).map((x) => ({ id: '', v: null, ...x }));
          ruled.push({ hit: (px, py) => { const d = near_(up ? px : py); return Boolean(d) && Math.abs((up ? py : px) - d[1]) <= 4 && (up ? py : px) >= t.at && (up ? py : px) <= t.at + t.len; }, show: ['Trend line', said] });
        });
      });
    });

    // --- pointing at a mark ---
    const tell = (m) => {
      if (m.L.tip === false) return null;
      if (m.L.tip) return told({ ...m.L, val: valueOf(m) }, m.r, m.r[M] || valueOf(m));
      // Tableau's own: each field of the mark and its value, the names first.
      const seen = new Set([N]);
      return tipLines('', [...m.L.tips.filter((c) => c.dim), ...m.L.tips.filter((c) => !c.dim)].filter((c) => !seen.has(c.name) && seen.add(c.name))
        .map((c) => field(c.name === V && m.r[M] ? m.r[M].label : c.label, say(m.r, c), c.dim ? undefined : m.color)));
    };
    const ring = front.append('rect').style('fill', 'none').style('stroke', 'var(--color-fg)').attr('stroke-width', 1).style('display', 'none');
    const spotOn = (m) => {
      const b = m.box || (m.r0 ? { x: m.cx - m.r0 - 2, y: m.cy - m.r0 - 2, w: 2 * m.r0 + 4, h: 2 * m.r0 + 4 } : { x: m.tipAt.x - 4, y: m.tipAt.y - 4, w: 8, h: 8 });
      ring.style('display', null).attr('clip-path', clipOf(m)).attr('x', b.x).attr('y', b.y).attr('width', Math.max(0, b.w)).attr('height', Math.max(0, b.h)).attr('rx', m.box ? 0 : (b.w + 4) / 2);
    };
    const leave = (ev) => { f.tip.hide(ev); if (!ev || ev.pointerType !== 'touch') ring.style('display', 'none'); };
    const awake = all.filter((m) => m.tipAt);
    const find = (px, py) => {
      for (let i = awake.length - 1; i >= 0; i -= 1) if (awake[i].hit && awake[i].hit(px, py)) return awake[i];
      // The nearest point of a line, or of an area under the pointer.
      return d3.least(awake.filter((q) => q.near && Math.abs(q.tipAt.x - px) < 40 && Math.abs(q.tipAt.y - py) < 40), (q) => Math.hypot(q.tipAt.x - px, q.tipAt.y - py));
    };
    const choose = (m) => tap(s, m && m.r, m && m.L.stands), point = (m) => shine('hover', s, m && m.r, m && m.L.stands);
    const away = (ev) => { leave(ev); if (!ev || ev.pointerType !== 'touch') point(); };
    f.svg.on('click.press', (ev) => {
      const at = d3.select(ev.target).datum(), m = find(...d3.pointer(ev, g.node()));
      if (at && at.head) press(s, ...at.head); else press(s, m && m.r, m && m.L.stands);
    });
    if (taps(s)) {
      f.svg.on('click', (ev) => {
        const at = d3.select(ev.target).datum();
        if (at && at.head) tap(s, ...at.head); else choose(find(...d3.pointer(ev, g.node())));
      });
    }
    f.svg.on('pointermove pointerdown', (ev) => {
      const [px, py] = d3.pointer(ev, g.node());
      let m = find(px, py);
      if (taps(s)) f.svg.style('cursor', m ? 'pointer' : null);
      const named = !m && d3.select(ev.target).datum();
      if (named && named.head) hover_(ev, s, ...named.head); else if (ev.pointerType !== 'touch') point(m);
      const rule = !m && ruled.find((q) => q.hit(px, py));
      if (rule) { ring.style('display', 'none'); f.tip.show(ev, tipLines(...rule.show)); return; }
      if (!m) {
        // The row or column of a bar answers too, not only its paint.
        const inPane = (q) => { const y = Y.tracks[q.y.t], x = X.tracks[q.x.t]; return px >= x.at && px <= x.at + x.len && py >= y.at && py <= y.at + y.len; };
        m = d3.least(awake.filter((q) => q.box && !q.L.layout && !q.filled && inPane(q) && (stands(q.L) ? Math.abs(q.box.x + q.box.w / 2 - px) <= Math.max(stepX / 2, q.box.w / 2, 4) : Math.abs(q.box.y + q.box.h / 2 - py) <= Math.max(stepY / 2, q.box.h / 2, 4))),
          (q) => (stands(q.L) ? Math.max(q.box.y - py, py - q.box.y - q.box.h) : Math.max(q.box.x - px, px - q.box.x - q.box.w)));
      }
      const what = m && tell(m);
      if (!what) { leave(ev); return; }
      spotOn(m);
      f.tip.show(ev, what);
    }).on('pointerleave', away);
    walk(f, awake.length, (i, seen) => {
      const what = tell(awake[i]);
      const at = seen(left + awake[i].tipAt.x, top + awake[i].tipAt.y);
      spotOn(awake[i]);
      point(awake[i]);
      if (what) f.tip.show(at, what);
    }, away, taps(s) && ((i) => choose(awake[i])));

    // --- legends ---
    const legends = [];
    // A line is one drawing for all its points: seen if one of them is.
    let named_ = null, was = false;
    const show = () => {
      const on = bright(s), is = (m) => (!named_ || named_(m)) && (!on || on(m.r, m.L.stands));
      if (!on && !named_ && !was) return;
      was = Boolean(on || named_);
      const nodes = new Map();
      const see = (node, yes) => { if (node) nodes.set(node.node(), nodes.get(node.node()) || yes); };
      layerNodes.forEach((m) => { see(m.node, is(m)); see(m.dot, is(m)); });
      wrote.forEach(([node, m]) => see(node, is(m)));
      nodes.forEach((yes, node) => { node.style.opacity = yes ? 1 : 0.15; });
      // The points of a line, or under an area, where they are not all of it.
      const some = !on ? [] : d3.groups(awake.filter((m) => m.near && m.node), (m) => m.node).flatMap(([, ms]) => { const yes = ms.filter(is); return yes.length < ms.length ? yes : []; });
      front.selectAll('.tek-chosen').data(some).join('circle').attr('class', 'tek-chosen').style('pointer-events', 'none')
        .attr('cx', (m) => m.tipAt.x).attr('cy', (m) => m.tipAt.y).attr('r', 4).style('fill', (m) => m.color).style('stroke', 'var(--color-panel)').attr('stroke-width', 1.5);
    };
    inkSets.forEach((k, field) => {
      if (k.sh) { legends.push({ box: rampKey(k.c, k.sh) }); return; }
      if (k.pal.list.length < 2) return;
      // Names already on the drawing, each in its colour, need no legend.
      const paint = (ids, told) => {
        named_ = ids && ((m) => !m.L.color || m.L.color.name !== field || ids.has(idOf(m.r[field])));
        show();
        if (told) shineKeys(s, field, ids);
      };
      legends.push(keys(k.pal, s.layers.every((L) => !L.color || L.color.name !== field || L.mark === 'Line'), paint));
    });
    const drawn = new Set();
    s.layers.forEach((L) => {
      if (!L.shape || drawn.has(L.shape.name)) return;
      drawn.add(L.shape.name);
      const box = div('tek-legend');
      const each = new Map(marks.filter((m) => m.L === L).map((m) => [idOf(m.r[L.shape.name]), m]));
      [...each.values()].sort((a, b) => ordered(a.r[L.shape.name], b.r[L.shape.name])).slice(0, 12).forEach((m) => {
        const item = document.createElement('span'), sym = symbol(L.drawnAs(m), 5);
        const svg = d3.create('svg').attr('width', 14).attr('height', 14);
        svg.append('path').attr('transform', 'translate(7,7)').attr('d', sym.d).style('fill', sym.line ? 'none' : 'var(--cds-text-secondary)').style('stroke', 'var(--cds-text-secondary)').attr('stroke-width', sym.line ? 1.5 : 0);
        item.append(svg.node(), say(m.r, L.shape));
        box.append(item);
      });
      legends.push({ box });
    });
    // Tableau cuts off what is past an axis its author fixed, and says nothing.
    const past = [['y', s.ys, 'vy'], ['x', s.xs, 'vx']].some(([k, blocks, v]) => marks.some((m) => {
      const a = m.L[k] && !m.gap && blocks[m.L[k][0]][m.L[k][1]];
      if (!a) return false;
      const [lo, hi] = m.from !== undefined && stands(m.L) === (k === 'y') ? [m.from, m.to].sort((p, q) => p - q) : [m[v], m[v]];
      return hi > a.max || (lo < a.min && (lo < 0 || lo === hi));
    }));
    const lack = [lacking && 'Not drawn: marks Tableau adds here from a total these rows do not have.',
      past && 'Some marks go past this axis, whose range is fixed in the workbook.',
      unsized && 'Not drawn: marks whose size is zero, negative or empty.',
      unlogged && 'Tableau’s axis is logarithmic. This one is not, as it has values that are zero or less.'].filter(Boolean).map((t) => div('tek-note', t));
    place(el, ...legends.map((x) => x.box), f.box, ...lack);
    legends.forEach((x) => { if (x.show) x.show(); });
    lit(s, show);

    // Many marks with no axis: a tree map, or a heap of bubbles.
    function packed(L, real, gg, add) {
      d3.groups(real, (m) => `${m.y.t}|${m.x.t}|${m.y.i}|${m.x.i}`).forEach(([, list]) => {
        const bw = stepX - 4, bh = stepY - 4, x0 = list[0].cx - bw / 2, y0 = list[0].cy - bh / 2;
        const v = (m) => (typeof m.r[L.size.name] === 'number' && m.r[L.size.name] > 0 ? m.r[L.size.name] : 0);
        // The largest first, a colour's own together, as Tableau lays them.
        const some = list.filter(v).sort((a, b) => v(b) - v(a));
        if (some.length < list.length) unsized = true;
        if (!some.length) return;
        const groups = L.color && L.color.dim && L.split.length > 1 ? d3.groups(some, (m) => idOf(m.r[L.color.name])).map(([, c]) => ({ children: c })) : some;
        const root = d3.hierarchy({ children: groups }, (q) => q.children).sum((q) => (q.r ? v(q) : 0)).sort((a, b) => b.value - a.value);
        if (L.layout === 'tree') {
          d3.treemap().size([bw, bh]).paddingInner(1)(root);
          root.leaves().forEach((q) => {
            const m = q.data, box = { x: x0 + q.x0, y: y0 + q.y0, w: q.x1 - q.x0, h: q.y1 - q.y0 };
            const node = gg.append('rect').attr('x', box.x).attr('y', box.y).attr('width', box.w).attr('height', box.h).style('fill', m.color);
            m.box = box; m.tipAt = { x: box.x + box.w / 2, y: box.y + box.h / 2 };
            add(m, node, (px, py) => px >= box.x && px <= box.x + box.w && py >= box.y && py <= box.y + box.h);
          });
        } else {
          d3.pack().size([bw, bh]).padding(1)(d3.hierarchy({ children: some }, (q) => q.children).sum((q) => (q.r ? v(q) : 0))).leaves().forEach((q) => {
            const m = q.data;
            m.cx = x0 + q.x; m.cy = y0 + q.y; m.r0 = q.r; m.tipAt = { x: m.cx, y: m.cy };
            const node = gg.append('circle').attr('cx', m.cx).attr('cy', m.cy).attr('r', q.r).style('fill', m.color);
            m.box = { x: m.cx - q.r * 0.9, y: m.cy - q.r * 0.75, w: q.r * 1.8, h: q.r * 1.5 };
            add(m, node, (px, py) => Math.hypot(px - m.cx, py - m.cy) <= q.r);
          });
        }
      });
    }
  }

  // A filter's value in a title or a text, as it changes.
  document.querySelectorAll('[data-word]').forEach((at) => {
    const said = JSON.parse(at.dataset.said);
    dash.draw(at.dataset.draw, (el) => {
      const v = (dash.params ? dash.params() : {})[el.dataset.word];
      if (v === undefined || v === null) return;
      el.textContent = chosen(v, said);
    });
  });

  const TOTALS = new Map([...SPECS.values()].filter((s) => s.totals).map((s) => [s.source, s.totals]));
  SPECS.forEach((s, name) => {
    dash.draw(name, (el) => {
      const d = dash.data(s.source);
      if (!state(el, d)) return;
      const T = TOTALS.get(s.source), own = T ? d.data.filter((r) => !+r[T.name]) : d.data;
      if (T && !own.length) { nothing(el); return; }
      const rows = arrange(own, s, s.totals ? summed(own, d.data.filter((r) => +r[T.name]), T) : []);
      if (s.kind === 'word') {
        // A value in a title: the one all the rows share. Of several,
        // Tableau writes "All" for a dimension; a number has its name here.
        const all = new Set(rows.map((r) => cell(r[s.col.name], s.col)));
        el.textContent = all.size === 1 ? [...all][0] : all.size ? (s.col.dim ? 'All' : s.col.label) : '';
      } else if (s.kind === 'kpi') kpi(el, s, rows);
      else if (s.kind === 'table') table(el, s, rows);
      else if (s.kind === 'cross') cross(el, s, rows);
      else if (s.kind === 'viz') viz(el, s, rows, name);
      else if (s.kind === 'map') map(el, s, rows);
      visible(el);
    });
  });
})();
