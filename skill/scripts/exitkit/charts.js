// Tableau Exit Kit: one drawing for every migrated chart.
// Each chart is an element with data-draw and a data-chart spec written by
// the builder (build.py, chart_spec): {source, kind, label, ...}. What the data
// decides is drawn here; every word known at build time is in the HTML.
(function () {
  const SPECS = new Map();
  document.querySelectorAll('[data-chart]').forEach((el) => {
    SPECS.set(el.dataset.draw, JSON.parse(el.dataset.chart));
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
  function arrange(rows, s) {
    s.rank = {};
    s.sorted = null;
    if (!s.order) return rows;
    const cols = new Map(s.columns.map((c) => [c.name, c]));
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
    });
    s.order.forEach((o, i) => {
      if (!o.list && !o.by && !o.desc && !o.shown) return;
      if (o.within && o.within.length) return;
      const one = new Map(rows.map((r) => [idOf(r[o.name]), r]));
      s.rank[o.name] = new Map([...one.entries()].sort((a, b) => steps[i](a[1], b[1])).map(([id], n) => [id, n]));
    });
    // The same order by some of the fields only: a crosstab's sides.
    s.sorted = (names) => {
      const some = names.map((n) => steps[s.order.findIndex((o) => o.name === n)]);
      return rows.slice().sort((a, b) => { for (const f of some) { const d = f(a, b); if (d) return d; } return 0; });
    };
    return rows.slice().sort((a, b) => { for (const f of steps) { const d = f(a, b); if (d) return d; } return 0; });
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

  function styleAxis(g) {
    g.selectAll('text').style('fill', 'var(--cds-text-secondary)').style('font-size', 'var(--cds-font-size-caption)');
    g.selectAll('line,path').style('stroke', 'var(--cds-chart-axis)');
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

  function table(el, s, rows) {
    // Its numbers in the marks' colour, or on it in a highlight table.
    const t = s.tint;
    const sh = t && t.ramp && shades(t.ramp, rows.map((r) => r[t.name]));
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
        if (!c.dim && (t || s.paint)) {
          td.style[t && t.fill ? 'background' : 'color'] = tone(r);
          if (t && t.fill) td.style.color = inkOf(tone(r));
        }
        tr.appendChild(td);
      });
      return tr;
    }));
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
      const clock = +d % 86400000 ? d3.utcFormat(' %H:%M')(d) : '';
      return utc.day(d) + clock;
    }
    if (c.fmt && typeof v === 'number') return written(c.fmt, v);
    if (c.type === 'number' && !Number.isInteger(v)) return fmt(v, 'number');
    return String(v);
  }
  // The same on an axis, where room is short: "Mar 2025".
  const brief = (v, c) => (c.type === 'date' ? word(v, c).replace(/^([A-Z][a-z]{2})[a-z]+(?= )/, '$1') : word(v, c));
  const idOf = (v) => (v === null || v === undefined ? '\u0000' : String(v));
  const ordered = (a, b) => (a === b ? 0 : a === null || a === undefined ? -1 : b === null || b === undefined ? 1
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
  // it, fades the others; a press keeps it picked. extra adds a pie's numbers.
  function keys(pal, line, paint, extra) {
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
    const show = () => {
      const on = items.filter((s) => picked.has(s.id) || s.id === over);
      paint(on.length ? new Set(on.flatMap((s) => s.ids)) : null);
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
      b.append(sw, t, ...(extra ? extra(s) : []));
      b.addEventListener('pointerenter', (ev) => { if (ev.pointerType === 'mouse') { over = s.id; show(); } });
      b.addEventListener('pointerleave', () => { over = null; show(); });
      b.addEventListener('focus', () => { if (b.matches(':focus-visible')) { over = s.id; show(); } });
      b.addEventListener('blur', () => { over = null; show(); });
      b.addEventListener('click', () => {
        if (picked.has(s.id)) picked.delete(s.id); else picked.add(s.id);
        b.setAttribute('aria-pressed', String(picked.has(s.id)));
        over = null;
        show();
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

  // A tooltip's lines: a heading, then a value per series, the one pointed at
  // in bold; past ten, the largest, and how many more there are.
  function tipLines(head, items, on, foot) {
    const out = [div('tek-tip-head', head)];
    let list = items;
    if (items.length > 10) {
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
  const extras = (s, r) => (s.tips || []).map((c) => [c.label, cell(r[c.name], c)]);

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
    el.querySelectorAll('svg path, svg circle').forEach((m) => {
      if (m.closest('defs')) return;
      const st = getComputedStyle(m);
      if (st.fill === 'none') { if (fades(st.stroke)) m.style.stroke = 'var(--color-fg-muted)'; }
      else if (fades(st.fill) && m.style.fill && !m.style.fill.includes('var(')) { m.style.stroke = 'var(--color-fg-muted)'; m.style.strokeWidth = '0.75'; }
    });
    el.querySelectorAll('td, td > div').forEach((td) => {
      if (td.style.color && !td.style.background && !(td.parentElement.style || {}).background && apart(getComputedStyle(td).color, card) < 1.5) td.style.color = '';
    });
  }

  const inkOn = (node) => inkOf(getComputedStyle(node).fill || '');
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
  function walk(f, n, at, leave) {
    let i = -1;
    f.svg.attr('tabindex', 0).on('keydown', (ev) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
      if (ev.key === 'Escape') { leave(); return; }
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
    el.replaceChildren(...nodes);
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

  // Names under an upright chart: side by side where they fit, every second
  // or third for dates, turned for the rest. Gives the room they need.
  function footLabels(el, s, at, step) {
    const inner = s.cats[s.cats.length - 1];
    // Bars side by side in colours are named by the legend.
    if (s.series && s.series.name === inner.name) return { turn: false, text: at.map(() => ''), show: () => false, h: 4 };
    let text = at.map((p) => p.brief);
    let widest = d3.max(measure(el, text)) || 0;
    if (widest + 8 > step && (inner.unit === 'month' || inner.unit === 'weekday')) {
      text = text.map((t) => (t === 'Null' ? t : t.slice(0, 3)));
      widest = d3.max(measure(el, text)) || 0;
    }
    if (widest + 8 <= step) return { turn: false, text, show: () => true, h: 24 };
    // Counted from the start of each group, so every group shows the same.
    let n = -1;
    const local = at.map((p, i) => { n = i && p.g === at[i - 1].g ? n + 1 : 0; return n; });
    // Dates out of their order cannot be told from their neighbours: each
    // keeps its name.
    const mixed = (s.order || []).some((o) => o.name === inner.name && (o.list || o.by));
    if (!mixed && (inner.type === 'date' || inner.type === 'number' || inner.unit)) {
      const every = stride((widest + 12) / step, inner.unit);
      return { turn: false, text, show: (i) => local[i] % every === 0, h: 24 };
    }
    text = text.map((t) => fit(el, t, 110));
    const w = measure(el, text);
    const every = Math.ceil(15 / step);
    return { turn: true, text, show: (i) => local[i] % every === 0, h: 24 + (d3.max(w) || 0) * 0.65, w };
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

  function drawFoot(g, el, foot, pos, ih, from, to) {
    const items = foot.text.map((x, i) => [pos[i], x]).filter((d, i) => foot.show(i));
    if (foot.turn) {
      g.append('g').selectAll('text').data(items).join('text').text((d) => d[1]).call(styleText).attr('text-anchor', 'end')
        .attr('transform', ([x]) => `translate(${x + 4},${ih + 14}) rotate(-40)`);
    } else {
      g.append('g').selectAll('text').data(upright(el, items, from, to)).join('text').text((d) => d[1]).call(styleText)
        .attr('text-anchor', 'middle').attr('x', (d) => d[0]).attr('y', ih + 17);
    }
  }

  // The runs of places that share an outer value.
  function groupsOf(at) {
    const out = [];
    at.forEach((p, i) => {
      const last = out[out.length - 1];
      if (last && last.g === p.g) last.to = i; else out.push({ g: p.g, name: p.gname, from: i, to: i });
    });
    return out;
  }

  // The grid, the numbers beside it and the line at zero.
  function valueAxis(g, y, iw, ticks, say) {
    g.append('g').selectAll('line').data(ticks).join('line').attr('x2', iw).attr('y1', y).attr('y2', y)
      .style('stroke', 'var(--cds-chart-grid)').attr('shape-rendering', 'crispEdges');
    g.append('g').selectAll('text').data(ticks).join('text').attr('x', -8).attr('y', y).attr('dy', '0.32em')
      .attr('text-anchor', 'end').text(say).call(styleText).style('font-variant-numeric', 'tabular-nums');
  }

  function groupNames(g, el, groups, pos, step, ih, y) {
    g.append('g').selectAll('text').data(groups).join('text').attr('text-anchor', 'middle')
      .attr('x', (k) => (pos[k.from] + pos[k.to]) / 2).attr('y', y)
      .text((k) => fit(el, k.name, Math.max(12, pos[k.to] - pos[k.from] + step - 6))).call(styleText, 'var(--color-fg)');
    g.append('g').selectAll('line').data(groups.slice(1)).join('line')
      .attr('x1', (k) => (pos[k.from] + pos[k.from - 1]) / 2).attr('x2', (k) => (pos[k.from] + pos[k.from - 1]) / 2)
      .attr('y1', 0).attr('y2', y + 4).style('stroke', 'var(--cds-chart-grid)');
  }

  // Bars: one per category, stacked by a series, or side by side in groups.
  function bars(el, s, rows, name) {
    if (!rows.length) { nothing(el); return; }
    const flat = s.kind === 'hbar';
    const val = s.val.name;
    const at = places(s, rows, !flat);
    const pal = palette(name, s.series, rows, val, s.series && s.rank[s.series.name], s.paint);
    // Coloured by the field on the axis, or shaded by a number.
    const byValue = s.by && colours(s.by, rows.map((r) => r[s.by.name]));
    const sh = s.tint && shades(s.tint.ramp, rows.map((r) => r[s.tint.name]));
    const own = (r, x) => (sh ? { ...x, color: sh.of(r[s.tint.name]) } : byValue ? { ...x, color: byValue.get(keyOf(r[s.by.name], s.by)) } : x);
    const where = new Map(pal.list.map((x, i) => [x.id, i]));
    const stacked = s.series && !s.cats.some((c) => c.name === s.series.name);

    // Each place's pieces, up from zero and down from it, as Tableau stacks.
    at.forEach((p) => {
      let up = 0, down = 0;
      p.parts = p.rows.map((r) => ({ r, id: pal.of(r), v: r[val], x: own(r, pal.list[where.get(pal.of(r))]) }))
        .sort((a, b) => where.get(a.id) - where.get(b.id));
      p.parts.forEach((k) => {
        const v = typeof k.v === 'number' ? k.v : 0;
        k.from = v < 0 ? down : up;
        k.to = k.from + v;
        if (v < 0) down = k.to; else up = k.to;
      });
      const last = (sign) => p.parts.filter((k) => Math.sign(k.v) === sign).pop();
      [last(1), last(-1)].forEach((k) => { if (k) k.end = true; });
      p.up = up;
      p.down = down;
      p.sum = p.parts.some((k) => typeof k.v === 'number') ? up + down : null;
    });
    const lin = d3.scaleLinear().domain([Math.min(0, d3.min(at, (p) => p.down)), Math.max(0, d3.max(at, (p) => p.up)) || (d3.min(at, (p) => p.down) < 0 ? 0 : 1)]);
    const groups = s.cats.length === 2 ? groupsOf(at) : [];
    const gap = groups.length ? 12 : 0;
    // The number at a bar's end (on the free side of zero for a loss, clear
    // of the names on the left), where the Tableau sheet shows labels. A
    // stack's pieces have theirs inside.
    const alone = !stacked || at.every((p) => p.parts.length < 2);
    const ends = s.labels && alone;
    const pick = labelled(s, at.map((p) => ({ v: p.sum })));
    // Nothing where there is no number: a missing value is not a zero.
    const endText = (p, i) => (p.sum === null || !pick({ v: p.sum }, i) ? '' : flatLabel(s, p.rows[0]));
    const W = Math.max(el.clientWidth || 600, 240);
    // Long words beside a bar leave the bar its room.
    const endTexts = ends ? at.map((p, i) => (flat ? fit(el, endText(p, i), W * 0.3) : endText(p, i))) : [];
    const endW = ends ? (d3.max(measure(el, endTexts)) || 0) + 8 : 0;

    let w = W, h, m, pos, step, names, outer, foot, ticks, say;
    if (flat) {
      names = at.map((p) => fit(el, p.name, W * (groups.length ? 0.26 : 0.38)));
      outer = groups.map((k) => fit(el, k.name, W * 0.26));
      const outerW = groups.length ? (d3.max(measure(el, outer)) || 0) + 12 : 0;
      ticks = lin.nice(5).ticks(5);
      say = axisNumber(ticks, s.val);
      const lastTick = measure(el, [say(ticks[ticks.length - 1])])[0];
      m = { t: 4, r: Math.max(12, lastTick / 2 + 4, endW + 4), b: 28, l: outerW + (d3.max(measure(el, names)) || 0) + 12 };
      const room = 260 - m.t - m.b - gap * Math.max(0, groups.length - 1);
      step = Math.min(44, Math.max(24, room / at.length));
      h = m.t + m.b + step * at.length + gap * Math.max(0, groups.length - 1);
      // A list long enough to scroll has its axis at the top, in sight.
      if (h > 420) { m.t = 24; m.b = 8; }
    } else {
      h = 280;
      ticks = lin.nice(5).ticks(5);
      say = axisNumber(ticks, s.val);
      m = { t: ends ? 20 : 10, r: 12, b: 0, l: (d3.max(measure(el, ticks.map(say))) || 20) + 14 };
      const fitStep = () => Math.max(8, (W - m.l - m.r - gap * Math.max(0, groups.length - 1)) / at.length);
      step = fitStep();
      foot = footLabels(el, s, at, step);
      if (foot.turn) {
        // A turned name runs to the left of its bar: leave it the room.
        m.l = Math.max(m.l, d3.max(foot.w, (x, i) => (!foot.show(i) ? 0 : x * 0.77 - step * (i + 0.5) + 8)));
        step = fitStep();
      }
      m.b = foot.h + (groups.length ? 20 : 4);
      w = m.l + m.r + step * at.length + gap * Math.max(0, groups.length - 1);
    }
    let shift = 0;
    pos = at.map((p, i) => {
      if (groups.length && i && p.g !== at[i - 1].g) shift += gap;
      return step * (i + 0.5) + shift;
    });
    const iw = w - m.l - m.r, ih = h - m.t - m.b;
    const [lo, hi] = lin.domain();
    // Room for the numbers under the columns below zero.
    if (ends && lo < 0 && !flat) {
      const part = 20 / ih;
      lin.domain([Math.min(lo, (d3.min(at, (p) => p.down) - part * hi) / (1 - part)), hi]);
    }
    lin.range(flat ? [0, iw] : [ih, 0]);
    const f = frame(s, w, h);
    const g = f.svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
    // Wider where the numbers go inside the columns.
    const thick = Math.min(!flat && s.labels && !ends ? 64 : 24, step * 0.72);

    const lit = g.append('rect').style('fill', 'var(--cds-chart-grid)').style('opacity', 0.35).style('display', 'none')
      .attr(flat ? 'height' : 'width', step).attr(flat ? 'width' : 'height', flat ? iw : ih);
    if (flat) {
      // Fewer numbers when they would touch.
      const each = d3.max(measure(el, ticks.map(say))) + 12;
      let shown = ticks;
      const touch = () => shown.length > 1 && lin(shown[1]) - lin(shown[0]) < each;
      for (let n = 4; n > 0 && touch(); n -= 1) shown = lin.ticks(n);
      // Tight still: the two ends, or the far one alone.
      if (touch()) shown = each <= iw ? [ticks[0], ticks[ticks.length - 1]] : ticks.slice(-1);
      g.append('g').selectAll('line').data(shown).join('line').attr('y2', ih).attr('x1', lin).attr('x2', lin)
        .style('stroke', 'var(--cds-chart-grid)').attr('shape-rendering', 'crispEdges');
      g.append('g').selectAll('text').data(shown).join('text').attr('x', lin).attr('y', m.t > 4 ? -10 : ih + 17).attr('text-anchor', 'middle')
        .text(say).call(styleText).style('font-variant-numeric', 'tabular-nums');
      g.append('g').selectAll('text').data(names).join('text').attr('x', -8).attr('y', (d, i) => pos[i]).attr('dy', '0.32em')
        .attr('text-anchor', 'end').text((d) => d).call(styleText);
      if (groups.length) {
        g.append('g').selectAll('text').data(groups).join('text').attr('x', -m.l).attr('y', (k) => pos[k.from]).attr('dy', '0.32em')
          .text((k, i) => outer[i]).call(styleText, 'var(--color-fg)');
        g.append('g').selectAll('line').data(groups.slice(1)).join('line').attr('x1', -m.l).attr('x2', iw)
          .attr('y1', (k) => (pos[k.from] + pos[k.from - 1]) / 2).attr('y2', (k) => (pos[k.from] + pos[k.from - 1]) / 2)
          .style('stroke', 'var(--cds-chart-grid)');
      }
    } else {
      valueAxis(g, lin, iw, ticks, say);
      drawFoot(g, el, foot, pos, ih, -m.l, iw + m.r);
      if (groups.length) groupNames(g, el, groups, pos, step, ih, ih + foot.h + 12);
    }

    // A piece: square where it stands on another or on zero, rounded at the
    // bar's end, and two pixels of the card between two pieces.
    const shape = (k, i) => {
      let a = lin(k.from), b = lin(k.to);
      const dir = Math.sign(b - a);
      const len = Math.abs(b - a);
      if (!len) return null;
      if (k.from !== 0) a += dir * Math.min(2, len * 0.5);
      const c = pos[i] - thick / 2, d = c + thick;
      const q = k.end ? Math.min(4, thick / 2, Math.abs(b - a)) : 0;
      const e = b - dir * q;
      return flat
        ? `M${a},${c}H${e}Q${b},${c} ${b},${c + q}V${d - q}Q${b},${d} ${e},${d}H${a}Z`
        : `M${c},${a}V${e}Q${c},${b} ${c + q},${b}H${d - q}Q${d},${b} ${d},${e}V${a}Z`;
    };
    const parts = at.flatMap((p, i) => p.parts.map((k) => ({ k, p, i, d: shape(k, i) }))).filter((x) => x.d);
    const marks = g.append('g').selectAll('path').data(parts).join('path').attr('d', (x) => x.d)
      .style('fill', (x) => x.k.x.color);
    g.append('line').attr(flat ? 'x1' : 'y1', lin(0)).attr(flat ? 'x2' : 'y2', lin(0)).attr(flat ? 'y2' : 'x2', flat ? ih : iw)
      .style('stroke', 'var(--cds-chart-axis)').attr('shape-rendering', 'crispEdges');

    if (ends) {
      g.append('g').selectAll('text').data(at.map((p, i) => ({ p, i })).filter((x) => x.p.rows.length
        && (flat || step >= endW - 4))).join('text').text((x) => endTexts[x.i])
        .attr('x', (x) => (flat ? lin(x.p.up) + 6 : pos[x.i]))
        .attr('y', (x) => (flat ? pos[x.i] : x.p.up > 0 || !x.p.down ? lin(x.p.up) - 6 : lin(x.p.down) + 14))
        .attr('dy', flat ? '0.32em' : null)
        .attr('text-anchor', flat ? 'start' : 'middle')
        .call(styleText, 'var(--color-fg)');
    }

    const tell = (i, on) => {
      const p = at[i];
      const head = (p.gname ? p.gname + ' · ' : '') + p.name;
      if (!stacked) {
        const r = p.rows[0];
        if (r && s.tip) return told(s, r);
        return tipLines(head, p.rows.length ? [{ id: '', name: s.val.label, v: r[val], text: value(r[val], s.val), color: p.parts[0].x.color }] : [],
          null, r ? extras(s, r) : [['No data', '']]);
      }
      if (!p.parts.length) return tipLines(head, [], null, [['No data', '']]);
      const one = p.parts.find((k) => k.id === on) || (p.parts.length === 1 ? p.parts[0] : null);
      if (one && s.tip) return told(s, one.r);
      return tipLines(head, p.parts.map((k) => ({ id: k.id, name: k.x.name, v: k.v, text: value(k.v, s.val), color: k.x.color })), on,
        [...(s.additive && p.parts.length > 1 ? [['Total', value(p.sum, s.val)]] : []), ...(one ? extras(s, one.r) : [])]);
    };
    const light = (i) => lit.style('display', null).attr(flat ? 'y' : 'x', pos[i] - step / 2);
    const leave = (ev) => { f.tip.hide(ev); if (!ev || ev.pointerType !== 'touch') lit.style('display', 'none'); };
    // The whole row or column answers the pointer, not only the painted bar.
    g.append('rect').attr('width', iw).attr('height', ih).style('fill', 'transparent')
      .on('pointermove pointerdown', (ev) => {
        const [px, py] = d3.pointer(ev);
        const along = flat ? py : px;
        const i = d3.minIndex(pos, (c) => Math.abs(c - along));
        const v = lin.invert(flat ? px : py);
        const hit = at[i].parts.find((k) => (v >= Math.min(k.from, k.to) && v <= Math.max(k.from, k.to)));
        light(i);
        f.tip.show(ev, tell(i, hit && hit.id));
      }).on('pointerleave', leave);
    walk(f, at.length, (i, seen) => {
      light(i);
      const end = lin(at[i].up || at[i].down);
      f.tip.show(seen(m.l + (flat ? end : pos[i]), m.t + (flat ? pos[i] : end)), tell(i));
    }, leave);

    const values = [];
    const paint = (on) => {
      marks.style('opacity', (x) => (!on || on.has(x.k.id) ? 1 : 0.2));
      values.forEach(([node, id]) => { node.style.opacity = !on || on.has(id) ? 1 : 0.2; });
    };
    const legend = s.series ? keys(pal, false, paint) : null;
    place(el, ...(legend ? [legend.box] : []), f.box, ...(sh && s.tint.name !== val ? [rampKey(s.tint, sh)] : []));

    // A piece's own number, where it fits inside with room to spare.
    if (s.labels && !ends) {
      const text = parts.map((x) => flatLabel(s, x.k.r));
      const some = labelled(s, parts.map((x) => ({ v: x.k.v })));
      const wide = measure(el, text);
      const layer = g.append('g').style('pointer-events', 'none');
      const nodes = marks.nodes();
      parts.forEach((x, n) => {
        const len = Math.abs(lin(x.k.to) - lin(x.k.from));
        if (!some({ v: x.k.v }, n) || (flat ? len < wide[n] + 12 || thick < 14 : len < 18 || thick < wide[n] + 4)) return;
        const mid = (lin(x.k.to) + lin(x.k.from)) / 2;
        const t = layer.append('text').attr('x', flat ? mid : pos[x.i]).attr('y', flat ? pos[x.i] : mid).attr('dy', '0.32em')
          .attr('text-anchor', 'middle').text(text[n]).call(styleText, inkOn(nodes[n]));
        values.push([t.node(), x.k.id]);
      });
    }
    if (legend) legend.show();
  }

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
        return [...seen].map(([id, own]) => ({ ...h, rows: own, key: h.key + '\u0001' + id, path: [...h.path, { id, text: word(own[0][c.name], c) }] }));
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
    const sh = t && t.ramp && shades(t.ramp, rows.map((r) => r[t.name]));
    const by = t && !sh && colours(t, rows.map((r) => r[t.name]));
    const tone = (r) => (sh ? sh.of(r[t.name]) : by ? by.get(keyOf(r[t.name], t)) : s.paint);

    const box = make('div', undefined, 'tek-table-wrap');
    const tab = make('table', undefined, 'tek-table');
    tab.setAttribute('aria-label', s.label);
    const head = make('thead'), body = make('tbody');
    const title = (c) => (c.measures ? '' : c.label);
    // How many entries from i on share the first n names of their path.
    const runs = (list, n) => {
      const out = [];
      list.forEach((x, i) => {
        const k = x.path.slice(0, n + 1).map((p) => p.id).join('\u0001');
        if (i && out[out.length - 1].k === k) out[out.length - 1].n += 1;
        else out.push({ i, k, n: 1, text: x.path[n].text });
      });
      return out;
    };
    const stuck = s.down.length === 1 ? ' tek-stuck' : '';
    const over = s.across.map(title).filter(Boolean).join(' / ');
    const corner = (tr, lastRow) => {
      if (!s.down.length) return;
      if (lastRow) s.down.forEach((c) => { const th = make('th', title(c), 'tek-left' + stuck); th.scope = 'col'; tr.append(th); });
      else { const th = make('th', '', stuck.trim()); th.colSpan = s.down.length; tr.append(th); }
    };
    if (over) {
      const tr = make('tr');
      corner(tr, false);
      const th = make('th', over);
      th.colSpan = top.length;
      tr.append(th);
      head.append(tr);
    }
    s.across.forEach((c, n) => {
      const tr = make('tr');
      corner(tr, n === s.across.length - 1);
      runs(top, n).forEach((x) => { const th = make('th', x.text); th.colSpan = x.n; th.scope = 'colgroup'; tr.append(th); });
      head.append(tr);
    });
    if (!s.across.length && s.down.some((c) => title(c))) { const tr = make('tr'); corner(tr, true); tr.append(make('th', '')); head.append(tr); }

    const about = new Map();
    const starts = s.down.map((c, n) => new Map(runs(left, n).map((x) => [x.i, x])));
    left.forEach((l, i) => {
      const tr = make('tr');
      starts.forEach((m) => {
        const x = m.get(i);
        if (!x) return;
        const th = make('th', x.text, stuck.trim());
        th.rowSpan = x.n;
        th.scope = 'row';
        tr.append(th);
      });
      top.forEach((c) => {
        const td = make('td');
        const here = at.get(l.key + '\u0002' + c.key) || [];
        const shown = l.m || c.m ? [l.m || c.m] : s.says ? s.cells.slice(0, 1) : s.cells;
        here.forEach((r) => shown.forEach((m) => {
          const line = make('div', s.says ? words(s.says, s, r, m) : cell(r[m.name], m));
          if (!(t && t.fill) && (t || s.paint)) line.style.color = tone(r);
          td.append(line);
        }));
        if (shown.some((m) => m.type === 'number' && !m.dim)) td.className = 'tek-num';
        if (here.length && t && t.fill) {
          td.classList.add(s.blank ? 'tek-fill' : 'tek-on');
          td.style.background = tone(here[0]);
          td.style.color = inkOf(tone(here[0]));
        }
        if (here.length) {
          const what = here.flatMap((r) => [...shown, ...s.tips].map((m) => ({ id: '', name: m.label, v: r[m.name], text: cell(r[m.name], m) })));
          about.set(td, s.tip ? [here, l.m || c.m] : [[...l.path, ...c.path].filter((p) => p.text).map((p) => p.text).join(' · '), what]);
          if (s.blank) td.setAttribute('aria-label', what.map((w) => `${w.name}: ${w.text}`).join(', '));
        }
        tr.append(td);
      });
      body.append(tr);
    });
    tab.append(head, body);
    box.append(tab);
    const extra = [];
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
  }

  // Lines: one, or one per value of a series, over dates, numbers or names.
  // A line starts again at each value of an outer field, as Tableau's panes do.
  function lines(el, s, rows, name) {
    const val = s.val.name;
    const inner = s.cats[s.cats.length - 1];
    const real = rows.filter((r) => typeof r[val] === 'number' && !(s.continuous && idOf(r[inner.name]) === '\u0000'));
    if (!real.length) { nothing(el); return; }
    const pal = palette(name, s.series, real, val, s.series && s.rank[s.series.name], s.paint);
    const at = places(s, real, false);
    const num_ = (v) => (inner.type === 'date' ? parseDate(v) : +v);
    if (s.continuous) at.sort((a, b) => num_(a.v) - num_(b.v));
    else if (s.series && s.cats.length === 1) at.sort((a, b) => byRank(s.rank[inner.name])(a.v, b.v));
    const groups = s.cats.length === 2 ? groupsOf(at) : [];
    const gap = groups.length ? 16 : 0;
    const W = Math.max(el.clientWidth || 600, 240);
    const h = 280;
    const y = d3.scaleLinear().domain([Math.min(0, d3.min(real, (r) => r[val])), Math.max(0, d3.max(real, (r) => r[val])) || (d3.min(real, (r) => r[val]) < 0 ? 0 : 1)]).nice(5);
    const ticks = y.ticks(5);
    const say = axisNumber(ticks, s.val);
    const m = { t: s.labels ? 22 : 10, r: 16, b: 28, l: (d3.max(measure(el, ticks.map(say))) || 20) + 14 };

    // Each series' points, by place.
    const series = pal.list.map((x) => ({ ...x, pts: [] }));
    const byId = new Map(series.map((x) => [x.id, x]));
    at.forEach((p, i) => p.rows.forEach((r) => byId.get(pal.of(r)).pts.push({ i, g: p.g, v: r[val], r })));

    // Up to four lines are named at their ends, when all end at the last
    // place and the names keep apart. The legend then says nothing more.
    let direct = false;
    if (s.series && series.length > 1 && series.length <= 4 && W >= 420
        && series.every((x) => x.pts.length && x.pts[x.pts.length - 1].i === at.length - 1)) {
      y.range([h - m.t - 48, 0]);
      const ys = series.map((x) => y(x.pts[x.pts.length - 1].v)).sort(d3.ascending);
      direct = ys.every((v, i) => !i || v - ys[i - 1] >= 15);
    }
    const endNames = direct ? series.map((x) => fit(el, x.name, W * 0.22)) : [];
    if (direct) m.r = (d3.max(measure(el, endNames)) || 0) + 18;

    let w = W, pos, step = 0, foot = null, x = null;
    const texts = at.map((p) => p.brief);
    if (s.continuous) {
      const half = (d3.max(measure(el, [texts[0], texts[texts.length - 1]])) || 0) / 2;
      m.r = Math.max(m.r, half + 4);
      const iw0 = W - m.l - m.r;
      x = (inner.type === 'date' ? d3.scaleUtc() : d3.scaleLinear()).domain(d3.extent(at, (p) => num_(p.v))).range([0, iw0]);
      pos = at.map((p) => (at.length === 1 ? iw0 / 2 : x(num_(p.v))));
      step = at.length > 1 ? iw0 / (at.length - 1) : iw0;
    } else {
      const fitStep = () => Math.max(8, (W - m.l - m.r - gap * Math.max(0, groups.length - 1)) / at.length);
      step = fitStep();
      foot = footLabels(el, s, at, step);
      if (foot.turn) {
        m.l = Math.max(m.l, d3.max(foot.w, (t, i) => (!foot.show(i) ? 0 : t * 0.77 - step * (i + 0.5) + 8)));
        step = fitStep();
      }
      m.b = foot.h + (groups.length ? 20 : 4);
      let shift = 0;
      pos = at.map((p, i) => {
        if (groups.length && i && p.g !== at[i - 1].g) shift += gap;
        return step * (i + 0.5) + shift;
      });
      w = m.l + m.r + step * at.length + gap * Math.max(0, groups.length - 1);
    }
    const iw = w - m.l - m.r, ih = h - m.t - m.b;
    y.range([ih, 0]);
    const f = frame(s, w, h);
    const g = f.svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
    valueAxis(g, y, iw, ticks, say);
    g.append('line').attr('x2', iw).attr('y1', y(0)).attr('y2', y(0))
      .style('stroke', 'var(--cds-chart-axis)').attr('shape-rendering', 'crispEdges');
    if (s.continuous) {
      // The data's own dates where few, else round ones, never so many that
      // they touch.
      const wide = (d3.max(measure(el, texts)) || 0) + 16;
      const n = Math.max(1, Math.floor(iw / wide));
      let marks = at.map((p, i) => [pos[i], texts[i]]);
      if (marks.length > n && inner.unit) {
        const every = stride(marks.length / n, inner.unit);
        marks = marks.filter((d, i) => i % every === 0);
      } else if (marks.length > n) {
        let t = [];
        for (let k = n; k > 0; k -= 1) {
          t = x.ticks(k).filter((v) => inner.type === 'date' || !at.every((p) => Number.isInteger(p.v)) || Number.isInteger(v));
          if (t.length <= n) break;
        }
        const said = inner.type === 'date' ? x.tickFormat(n) : (v) => word(v, inner);
        marks = t.map((v) => [x(v), said(v)]);
      }
      g.append('g').selectAll('text').data(upright(el, marks, -m.l, iw + m.r)).join('text').attr('x', (d) => d[0]).attr('y', ih + 18)
        .attr('text-anchor', 'middle').text((d) => d[1]).call(styleText);
    } else {
      drawFoot(g, el, foot, pos, ih, -m.l, iw + m.r);
      if (groups.length) groupNames(g, el, groups, pos, step, ih, ih + foot.h + 12);
    }

    const cross = g.append('line').attr('y2', ih).style('stroke', 'var(--cds-chart-reference)').style('display', 'none');
    const path = d3.line().x((p) => pos[p.i]).y((p) => y(p.v));
    // Greys first, so a named line is never under one.
    const layers = g.append('g').selectAll('g').data(series.slice().reverse()).join('g');
    layers.append('path').attr('fill', 'none').style('stroke', (k) => k.color)
      .attr('stroke-width', (k) => (k.other ? 1.5 : 2)).attr('stroke-linejoin', 'round').attr('stroke-linecap', 'round')
      .attr('d', (k) => d3.groups(k.pts, (p) => p.g).map(([, pts]) => path(pts)).join(''));
    // Dots where there is room; always on a point with no line to show it.
    layers.selectAll('circle').data((k) => {
      const count = d3.rollup(k.pts, (v) => v.length, (p) => p.g);
      return k.pts.filter((p) => (step >= 18 && !k.other) || count.get(p.g) === 1).map((p) => ({ ...p, color: k.color }));
    }).join('circle').attr('r', 3).attr('cx', (p) => pos[p.i]).attr('cy', (p) => y(p.v)).style('fill', (p) => p.color);
    if (direct) {
      series.forEach((k, i) => {
        const last = k.pts[k.pts.length - 1];
        g.append('text').attr('x', pos[last.i] + 10).attr('y', y(last.v)).attr('dy', '0.32em').text(endNames[i])
          .call(styleText, 'var(--color-fg)');
      });
    }
    const numbers = [];
    if (s.labels) {
      // The number at each point, where the sheet shows labels, as many as
      // stand clear of each other and of the lines' names.
      const put = clear();
      if (direct) {
        const wide = measure(el, endNames);
        series.forEach((k, i) => { const p = k.pts[k.pts.length - 1]; put(pos[p.i] + 10, y(p.v), wide[i]); });
      }
      series.filter((k) => !k.other).forEach((k) => {
        const some = labelled(s, k.pts);
        const t = k.pts.map((p) => flatLabel(s, p.r));
        const wide = measure(el, t);
        k.pts.forEach((p, i) => {
          if (!some(p, i) || !t[i]) return;
          const a = Math.max(2, Math.min(iw + m.r - wide[i] - 2, pos[p.i] - wide[i] / 2));
          // Under a low point, over any other, clear of the line.
          const [b, c] = [k.pts[i - 1], k.pts[i + 1]].map((q) => (q && q.g === p.g ? q.v : null));
          const low = (b === null || b > p.v) && (c === null || c > p.v) && y(p.v) < ih - 20;
          const down = y(p.v) + (low ? 18 : -9);
          if (!put(a, down - 4, wide[i])) return;
          const node = g.append('text').attr('x', a).attr('y', down).text(t[i]).call(styleText, 'var(--color-fg)')
            .style('paint-order', 'stroke').style('stroke', 'var(--color-panel)').attr('stroke-width', 3).attr('stroke-linejoin', 'round');
          numbers.push([node, k.id]);
        });
      });
    }

    const dots = g.append('g').style('pointer-events', 'none');
    let on = null;
    const show = (i) => {
      cross.style('display', null).attr('x1', pos[i]).attr('x2', pos[i]);
      const here = series.flatMap((k) => k.pts.filter((p) => p.i === i).map((p) => ({ ...p, k })))
        .sort((a, b) => b.v - a.v);
      dots.selectAll('circle').data(here.filter((p) => !p.k.other && (!on || on.has(p.k.id)))).join('circle').attr('r', 4.5)
        .attr('cx', pos[i]).attr('cy', (p) => y(p.v)).style('fill', (p) => p.k.color)
        .style('stroke', 'var(--color-panel)').attr('stroke-width', 2);
      const p = at[i];
      return { here, head: (p.gname ? p.gname + ' · ' : '') + p.name };
    };
    const tell = ({ here, head }, near) => (s.tip && (near || here.length === 1) ? told(s, (near || here[0]).r) : s.series
      ? tipLines(head, here.map((p) => ({ id: p.k.id, name: p.k.name, v: p.v, text: value(p.v, s.val), color: p.k.color })), near && near.k.id, near ? extras(s, near.r) : [])
      : tipLines(head, here.map((p) => ({ id: '', name: s.val.label, v: p.v, text: value(p.v, s.val), color: p.k.color })), null, here[0] ? extras(s, here[0].r) : []));
    const leave = (ev) => {
      f.tip.hide(ev);
      if (!ev || ev.pointerType !== 'touch') { cross.style('display', 'none'); dots.selectAll('circle').remove(); }
    };
    g.append('rect').attr('x', -8).attr('width', iw + 16).attr('height', ih).style('fill', 'transparent')
      .on('pointermove pointerdown', (ev) => {
        const [px, py] = d3.pointer(ev);
        const got = show(d3.minIndex(pos, (c) => Math.abs(c - px)));
        const near = d3.least(got.here, (p) => Math.abs(y(p.v) - py));
        f.tip.show(ev, tell(got, near && Math.abs(y(near.v) - py) < 16 ? near : null));
      }).on('pointerleave', leave);
    walk(f, at.length, (i, seen) => {
      const got = show(i);
      f.tip.show(seen(m.l + pos[i], m.t + y(got.here[0].v)), tell(got));
    }, leave);

    const paint = (ids) => {
      on = ids;
      layers.style('opacity', (k) => (!ids || ids.has(k.id) ? 1 : 0.2));
      numbers.forEach(([node, id]) => node.style('opacity', !ids || ids.has(id) ? 1 : 0.2));
      layers.select('path').attr('stroke-width', (k) => (ids && ids.has(k.id) ? 3 : k.other ? 1.5 : 2));
    };
    const legend = s.series && !direct ? keys(pal, true, paint) : null;
    place(el, ...(legend ? [legend.box] : []), f.box);
    if (legend) legend.show();
  }

  // A pie, or a donut where Tableau's sheet is one: in the sheet's order, or the
  // largest slice first, clockwise from the top. The legend beside it holds every number, so none
  // is only in the drawing. Values a pie cannot show are listed instead.
  function pie(el, s, rows, name) {
    const val = s.val.name;
    if (!rows.length) { nothing(el); return; }
    const some = rows.filter((r) => typeof r[val] === 'number');
    const total = d3.sum(some, (r) => r[val]);
    if (some.some((r) => r[val] < 0) || !(total > 0)) {
      const t = document.createElement('table');
      t.className = 'tek-table';
      const head = document.createElement('tr');
      s.columns.forEach((c) => { const th = document.createElement('th'); th.textContent = c.label; head.appendChild(th); });
      const body = document.createElement('tbody');
      table(body, s, rows);
      t.append(head, body);
      const p = document.createElement('p');
      p.className = 'tek-note';
      p.textContent = 'Shown as a table: a pie cannot show negative values, or a total of zero.';
      const wrap = div('tek-table-wrap');
      wrap.appendChild(t);
      el.replaceChildren(wrap, p);
      return;
    }
    const pal = palette(name, s.series, rows, val, s.series && s.rank[s.series.name]);
    const byId = new Map(pal.list.map((x) => [x.id, x]));
    const pc = (v) => {
      const p = 100 * v / total;
      return p && p < 0.1 ? '<0.1%' : d3.format('.1f')(p).replace(/\.0$/, '') + '%';
    };
    const data = some.map((r) => ({ r, v: r[val], x: byId.get(pal.of(r)) }))
      .sort((a, b) => (a.x.other - b.x.other)
        || (s.rank[s.series.name] ? byRank(s.rank[s.series.name])(a.r[s.series.name], b.r[s.series.name]) : 0) || (b.v - a.v) || ordered(a.r[s.series.name], b.r[s.series.name]));
    const W = Math.max(el.clientWidth || 600, 240);
    const size = Math.min(228, W);
    const R = size / 2 - 6;
    const inner = s.donut ? R * 0.62 : 0;
    const arcs = d3.pie().sort(null).value((k) => k.v)(data).filter((a) => a.data.v > 0);
    const arc = d3.arc().innerRadius(inner).outerRadius(R);
    const f = frame(s, size, size);
    const g = f.svg.append('g').attr('transform', `translate(${size / 2},${size / 2})`);
    // Two pixels of the card between slices, none around a slice too thin
    // to keep any colour.
    const slices = g.append('g').selectAll('path').data(arcs).join('path').attr('d', arc)
      .style('fill', (a) => a.data.x.color).style('stroke', 'var(--color-panel)').attr('stroke-linejoin', 'round')
      .attr('stroke-width', (a) => (arcs.length < 2 ? 0 : (a.endAngle - a.startAngle) * R < 5 ? 0.5 : 2));
    if (s.donut && s.additive) {
      // The total, short where the format's own would not fit in the hole.
      const whole = [value(total, s.val), s.val.fmt ? written(s.val.fmt, total, 0, true) : '', fmt(total, 'number'), big(total)]
        .filter(Boolean).find((t) => measure(el, [t])[0] * 1.5 < inner * 2 - 16) || '';
      g.append('text').attr('text-anchor', 'middle').attr('dy', '0.35em').style('fill', 'var(--color-fg)')
        .style('font-size', 'var(--cds-font-size-heading)').style('font-weight', 'var(--cds-font-weight-medium)')
        .style('font-family', 'var(--font-anthropic-sans)').text(whole);
    }
    const tell = (a) => (s.tip ? told(s, a.data.r) : tipLines(a.data.x.name, [{ id: '', name: s.val.label, v: a.data.v, text: value(a.data.v, s.val), color: a.data.x.color }], null,
      [...(s.additive ? [['Share', pc(a.data.v)]] : []), ...extras(s, a.data.r)]));
    const paint = (on) => {
      slices.style('opacity', (a) => (!on || on.has(a.data.x.id) ? 1 : 0.2));
      texts.forEach(([node, id]) => { node.style.opacity = !on || on.has(id) ? 1 : 0.2; });
    };
    const texts = [];
    const lift = (a) => slices.attr('transform', (b) => {
      if (b !== a || arcs.length < 2) return null;
      const [x, y] = arc.centroid(b);
      const k = 4 / Math.hypot(x, y);
      return `translate(${x * k},${y * k})`;
    });
    const leave = (ev) => { f.tip.hide(ev); if (!ev || ev.pointerType !== 'touch') lift(null); };
    slices.on('pointermove pointerdown', (ev, a) => { lift(a); f.tip.show(ev, tell(a)); }).on('pointerleave', leave);
    walk(f, arcs.length, (i, seen) => {
      const [x, y] = arc.centroid(arcs[i]);
      lift(arcs[i]);
      f.tip.show(seen(size / 2 + x, size / 2 + y), tell(arcs[i]));
    }, leave);

    // The legend in the slices' order.
    const rank = new Map(data.map((k, i) => [k.x.id, i]));
    pal.list.sort((a, b) => (rank.get(a.id) ?? 1e9) - (rank.get(b.id) ?? 1e9));
    const legend = keys(pal, false, paint, (x) => {
      const mine = data.filter((k) => x.ids.includes(k.x.id));
      const v = d3.sum(mine, (k) => k.v);
      const b = document.createElement('b');
      // Averages and distinct counts do not add up to one number.
      b.textContent = !mine.length ? 'Null' : mine.length === 1 || s.additive ? value(v, s.val) : '';
      const e = document.createElement('em');
      e.textContent = mine.length && s.additive ? pc(v) : '';
      return s.additive ? [b, e] : [b];
    });
    const box = div('tek-pie');
    box.append(f.box, legend.box);
    place(el, box);

    if (s.labels) {
      const said = arcs.map((a) => label(s, a.data.r).trim().split('\n'));
      const wide = said.map((t) => d3.max(measure(el, t)));
      const some = labelled(s, arcs.map((a) => ({ v: a.data.v })));
      const mid = d3.arc().innerRadius(inner || R * 0.3).outerRadius(R);
      const nodes = slices.nodes();
      arcs.forEach((a, i) => {
        const at = inner ? (inner + R) / 2 : R * 0.65;
        const chord = 2 * at * Math.sin(Math.min(Math.PI, a.endAngle - a.startAngle) / 2);
        if (!some({ v: a.data.v }, i) || chord < Math.max(wide[i], said[i].length * 14) + 8 || (inner && R - inner < wide[i] + 4)) return;
        const t = g.append('text').attr('transform', `translate(${mid.centroid(a)})`).attr('text-anchor', 'middle')
          .style('pointer-events', 'none').call(styleText, inkOn(nodes[i]));
        t.selectAll('tspan').data(said[i]).join('tspan').attr('x', 0)
          .attr('y', (d, n) => (n - (said[i].length - 1) / 2) * 14).attr('dy', '0.35em').text((d) => d);
        texts.push([t.node(), a.data.x.id]);
      });
    }
    legend.show();
  }

  // --- maps ------------------------------------------------------------------
  // Outlines come from the geo files the builder adds (geo-world.js, geo-us.js):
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

  function map(el, s, rows) {
    const w = Math.max(el.clientWidth || 600, 240);
    const xy = s.level === 'xy';
    const city = s.level === 'city';
    const geo = shapes(xy || city ? 'country' : s.level);
    const box = document.createElement('div');
    box.className = 'tek-chart-box tek-map';
    if (!geo && !xy) {
      const p = document.createElement('p');
      p.className = 'tek-msg';
      p.textContent = 'The map outlines did not load.';
      el.replaceChildren(p);
      return;
    }

    // Each row's place: an outline, or a dot where the place is too small.
    const marks = [];
    const unknown = new Set();
    rows.forEach((r) => {
      if (xy) {
        const lat = +r[s.lat], lon = +r[s.lon];
        if (Number.isFinite(lat) && Number.isFinite(lon) && r[s.lat] !== null && r[s.lon] !== null) {
          marks.push({ r, lonlat: [lon, lat], name: '' });
        }
        return;
      }
      const v = r[s.geo];
      if (v === null || v === undefined || v === '') return;
      if (city) {
        // The row's country and state, else Edit Locations' fixed ones.
        const ctx = s.context || {}, dflt = s.defaults || {};
        const pick = (level, alias) => {
          if (!alias) return { key: dflt[level] || null, ok: true };
          const x = r[alias];
          if (x === null || x === undefined || x === '') return { key: null, ok: true };
          const g = (window.TEK_GEO || {})[level];
          const key = g ? g.aliases[normalize(x)] : null;
          return { key: key || null, ok: !!key };
        };
        const cc = pick('country', ctx.country), st = pick('us_state', ctx.us_state);
        const key = cc.ok && st.ok ? cityKey(v, cc.key, st.key) : null;
        const place = key && window.TEK_GEO.city.places[key];
        if (!place) { unknown.add(String(v)); return; }
        marks.push({ r, key, shape: null, lonlat: place.c, name: String(v) });
        return;
      }
      const key = geo.g.aliases[normalize(v)];
      const place = key && geo.g.places[key];
      if (!place) { unknown.add(String(v)); return; }
      const shape = place.shape === null ? null : geo.features[place.shape];
      marks.push({ r, key, shape, lonlat: place.c, name: String(v) });
    });

    // Zoom to the data, as Tableau does; the US keeps its usual frame.
    const projection = s.level === 'us_state' ? d3.geoAlbersUsa() : d3.geoNaturalEarth1();
    // Each place's largest piece of land, so France frames France and not
    // French Guiana too.
    const mainland = (f) => (f.geometry.type !== 'MultiPolygon' ? f : {
      type: 'Feature',
      geometry: { type: 'Polygon', coordinates: d3.greatest(f.geometry.coordinates,
        (c) => d3.geoArea({ type: 'Polygon', coordinates: c })) },
    });
    const focus = s.level === 'us_state' ? geo.features
      : marks.map((m) => (m.shape ? mainland(m.shape) : { type: 'Feature', geometry: { type: 'Point', coordinates: m.lonlat } }));
    const fc = { type: 'FeatureCollection', features: focus.length ? focus : (geo ? geo.features : []) };
    if (s.level !== 'us_state' && focus.length) {
      // Some country around nearby places, as Tableau keeps: at least 30
      // degrees across and 15 high.
      const [[x0, b0], [x1, b1]] = d3.geoBounds(fc);
      const cx = (x0 + x1) / 2, cy = (b0 + b1) / 2;
      const dx = Math.max(15, (x1 - x0) / 2), dy = Math.max(7.5, (b1 - b0) / 2);
      if (x1 - x0 < 30 || b1 - b0 < 15) {
        fc.features = fc.features.concat([{ type: 'Feature', geometry: { type: 'MultiPoint', coordinates: [
          [cx - dx, Math.max(-85, cy - dy)], [cx + dx, Math.min(85, cy + dy)]] } }]);
      }
    }
    const pad = 8;
    projection.fitWidth(w - 2 * pad, fc);
    const path = d3.geoPath(projection);
    const [[, y0], [, y1]] = path.bounds(fc);
    const h = Math.min(520, Math.max(180, Math.ceil(y1 - y0) + 2 * pad));
    projection.fitExtent([[pad, pad], [w - pad, h - pad]], fc);

    // Where a place's point or label goes: the centre of its largest piece
    // of land (France's mainland, not French Guiana), else the point stored
    // for a place too small for an outline. Null when off the map.
    const pos = (m) => {
      const p = projection(m.shape ? d3.geoCentroid(mainland(m.shape)) : m.lonlat);
      return p && Number.isFinite(p[0]) && Number.isFinite(p[1]) ? p : null;
    };
    const svg = d3.create('svg').attr('width', w).attr('height', h).attr('role', 'img')
      .attr('aria-label', s.label);
    const tip = tooltip(box, s);
    const describe = (m) => (s.tip ? words(s.tip, s, m.r) : '') || [m.name, ...s.tips.map((c) => `${c.label}: ${cell(m.r[c.name], c)}`)]
      .filter(Boolean).join(' · ');

    // Colour: shades of one colour for a number (a second for negatives),
    // the series colours for a category; the same colour without one.
    const colVals = s.color ? marks.map((m) => m.r[s.color]) : [];
    let paint = () => s.paint || TEN[0];
    let shade = () => 0.85;
    let legend = null;
    if (s.color && s.colorType === 'number') {
      const nums = colVals.filter((v) => typeof v === 'number');
      const sh = shades(s.colorCol.ramp || { stops: ['#b9ddf1', '#2a5783'] }, nums);
      paint = (m) => sh.of(m.r[s.color]);
      shade = (m) => (typeof m.r[s.color] === 'number' ? 1 : 0.3);
      legend = { kind: 'range', sh };
    } else if (s.color) {
      const by = colours(s.colorCol, colVals);
      const pick = new Map(colVals.slice().sort(ordered).map((v) => [cell(v, s.colorCol), by.get(keyOf(v, s.colorCol))]));
      const cats = [...pick.keys()];
      paint = (m) => pick.get(cell(m.r[s.color], s.colorCol));
      legend = { kind: 'cats', cats, pick };
    }

    // Every outline, faint, for the setting; then the data.
    svg.append('g').selectAll('path').data(geo ? geo.features : []).join('path').attr('d', path)
      .style('fill', 'var(--color-panel)').style('stroke', 'var(--color-border-line)').attr('stroke-width', 0.5);
    const filled = s.style === 'filled' && !xy && !city;
    if (filled) {
      svg.append('g').selectAll('path').data(marks.filter((m) => m.shape)).join('path')
        .attr('d', (m) => path(m.shape)).style('fill', paint).style('fill-opacity', shade)
        .style('stroke', 'var(--color-border-line)').attr('stroke-width', 0.5)
        .attr('aria-label', describe)
        .on('pointermove pointerdown', (ev, m) => tip.show(ev, s.tip ? told(s, m.r) : describe(m))).on('pointerleave', (ev) => tip.hide(ev));
    }
    // Points: every place in a point map, and the places too small for an
    // outline in a filled one.
    const dots = marks.filter((m) => (!filled || !m.shape) && pos(m));
    const sizes = s.size ? dots.map((m) => Math.abs(+m.r[s.size] || 0)) : [];
    const radius = s.size ? d3.scaleSqrt().domain([0, d3.max(sizes) || 1]).range([2, Math.max(8, Math.min(28, w / 30))])
      : () => (filled ? 4 : 6);
    svg.append('g').selectAll('circle').data(dots.sort((a, b) => (s.size ? Math.abs(+b.r[s.size] || 0) - Math.abs(+a.r[s.size] || 0) : 0)))
      .join('circle')
      .attr('cx', (m) => pos(m)[0]).attr('cy', (m) => pos(m)[1])
      .attr('r', (m) => (s.size ? radius(Math.abs(+m.r[s.size] || 0)) : radius()))
      .style('fill', paint).style('fill-opacity', (m) => (s.color && s.colorType === 'number' ? shade(m) : 0.75))
      .style('stroke', 'var(--color-panel)').attr('stroke-width', 1)
      .attr('aria-label', describe)
      .on('pointermove pointerdown', (ev, m) => tip.show(ev, s.tip ? told(s, m.r) : describe(m))).on('pointerleave', (ev) => tip.hide(ev));
    // Labels where an outline has room for one.
    if (s.text || s.says) {
      const room = marks.filter((m) => pos(m) && (filled && m.shape ? path.area(m.shape) > 900 : !filled));
      svg.append('g').selectAll('text').data(room).join('text')
        .attr('x', (m) => pos(m)[0])
        .attr('y', (m) => pos(m)[1] - (filled ? 0 : 10))
        .attr('text-anchor', 'middle').attr('dy', '0.35em').style('pointer-events', 'none')
        .style('font-size', 'var(--cds-font-size-caption)').style('fill', 'var(--color-fg)')
        .text((m) => (s.says ? flatLabel(s, m.r) : cell(m.r[s.text], s.textCol)));
    }
    box.prepend(svg.node());

    if (legend) {
      const lg = document.createElement('div');
      lg.className = 'tek-legend';
      if (legend.kind === 'range') {
        lg.append(...rampKey(s.colorCol, legend.sh).childNodes);
      } else {
        legend.cats.forEach((c) => {
          const item = document.createElement('span');
          const sw = document.createElement('i');
          sw.style.background = legend.pick.get(c);
          item.append(sw, document.createTextNode(c));
          lg.appendChild(item);
        });
      }
      box.appendChild(lg);
    }
    // Places this projection has no room for (the usual US map shows the 50
    // states and DC, not Puerto Rico or Guam), named rather than dropped.
    const off = marks.filter((m) => !pos(m) && !(filled && m.shape && path(m.shape)));
    if (off.length) {
      const note = document.createElement('p');
      note.className = 'tek-note';
      note.textContent = `Not shown on this map (${off.length}): ${off.map((m) => m.name).sort().join(', ')}`;
      box.appendChild(note);
    }
    if (unknown.size) {
      const note = document.createElement('p');
      note.className = 'tek-note';
      const list = [...unknown].sort();
      note.textContent = `Not on the map (${list.length}): ${list.slice(0, 12).join(', ')}${list.length > 12 ? ', …' : ''}`;
      box.appendChild(note);
    }
    el.replaceChildren(box);
  }

  // A measure against a measure: one point per mark, coloured by a field
  // when the sheet colours by one, as Tableau draws it.
  function scatter(el, s, rows) {
    const w = Math.max(el.clientWidth || 600, 240);
    const h = 300;
    const pts = rows.filter((r) => typeof r[s.x] === 'number' && typeof r[s.y] === 'number');
    const ext = (k) => {
      const [a, b] = d3.extent(pts, (r) => r[k]);
      return a === undefined ? [0, 1] : a === b ? [a - 1, b + 1] : [Math.min(0, a), Math.max(0, b)];
    };
    const yt = d3.scaleLinear().domain(ext(s.y)).nice().ticks(5);
    const yTicks = yt.map(axisNumber(yt, s.yCol));
    const m = { t: 26, r: 16, b: 40, l: 16 + (d3.max(measure(el, yTicks)) || 20) };
    const iw = Math.max(40, w - m.l - m.r);
    const ih = h - m.t - m.b;
    const x = d3.scaleLinear().domain(ext(s.x)).nice().range([0, iw]);
    const y = d3.scaleLinear().domain(ext(s.y)).nice().range([ih, 0]);
    const xt = x.ticks(Math.max(2, Math.floor(iw / 80)));
    const svg = d3.create('svg').attr('width', w).attr('height', h).attr('role', 'img')
      .attr('aria-label', s.label);
    const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
    const box = document.createElement('div');
    box.className = 'tek-chart-box';
    const tip = tooltip(box, s);
    g.append('g').attr('transform', `translate(0,${ih})`)
      .call(d3.axisBottom(x).tickValues(xt).tickFormat(axisNumber(xt, s.xCol)))
      .call(styleAxis);
    g.append('g').call(d3.axisLeft(y).ticks(5).tickFormat(axisNumber(yt, s.yCol))).call(styleAxis);
    g.append('text').attr('x', iw).attr('y', ih + 34).attr('text-anchor', 'end')
      .style('fill', 'var(--color-fg)').style('font-size', 'var(--cds-font-size-caption)').text(s.xCol.bare ? '' : s.xCol.title ?? s.xCol.label);
    g.append('text').attr('x', -m.l).attr('y', -14)
      .style('fill', 'var(--color-fg)').style('font-size', 'var(--cds-font-size-caption)').text(s.yCol.bare ? '' : s.yCol.title ?? s.yCol.label);
    const seen = s.color ? pts.map((r) => r[s.color]).sort(ordered) : [];
    const sh = s.color && !s.colorCol.dim && s.colorCol.ramp && shades(s.colorCol.ramp, seen);
    const by = s.color && !sh && colours(s.colorCol, seen);
    const pick = new Map(sh ? [] : seen.map((v) => [cell(v, s.colorCol), by.get(keyOf(v, s.colorCol))]));
    const cats = [...pick.keys()];
    const describe = (r) => (s.tip ? words(s.tip, s, r) : '') || [...(s.tips || []).map((c) => `${c.label}: ${cell(r[c.name], c)}`)].join('\n');
    g.selectAll('circle').data(pts).join('circle').attr('r', 3.5)
      .attr('cx', (r) => x(r[s.x])).attr('cy', (r) => y(r[s.y]))
      .style('fill', (r) => (sh ? sh.of(r[s.color]) : s.color ? pick.get(cell(r[s.color], s.colorCol)) : s.paint || TEN[0]))
      .style('fill-opacity', 0.75)
      .attr('aria-label', describe)
      .on('pointermove pointerdown', (ev, r) => tip.show(ev, s.tip ? told(s, r) : describe(r)))
      .on('pointerleave', (ev) => tip.hide(ev));
    if (s.says) {
      // Beside its point, where it is clear of the others.
      const put = clear();
      const said = pts.map((r) => flatLabel(s, r));
      const wide = measure(el, said);
      pts.forEach((r, i) => {
        const a = x(r[s.x]) + 6, b = y(r[s.y]);
        const at = a + wide[i] <= iw + 8 ? a : a - 12 - wide[i];
        if (said[i] && put(at, b, wide[i])) g.append('text').attr('x', at).attr('y', b).attr('dy', '0.32em').style('pointer-events', 'none').text(said[i]).call(styleText);
      });
    }
    box.prepend(svg.node());
    if (sh) box.appendChild(rampKey(s.colorCol, sh));
    if (cats.length > 1) {
      const legend = document.createElement('div');
      legend.className = 'tek-legend';
      cats.slice(0, 12).forEach((c) => {
        const item = document.createElement('span');
        const sw = document.createElement('i');
        sw.style.background = pick.get(c);
        item.append(sw, c);
        legend.appendChild(item);
      });
      if (cats.length > 12) legend.append(`and ${cats.length - 12} more`);
      box.appendChild(legend);
    }
    el.replaceChildren(box);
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

  SPECS.forEach((s, name) => {
    dash.draw(name, (el) => {
      const d = dash.data(s.source);
      if (!state(el, d)) return;
      const rows = arrange(d.data, s);
      if (s.kind === 'word') {
        // A value in a title: the one all the rows share, else the field's name.
        const all = new Set(rows.map((r) => cell(r[s.col.name], s.col)));
        el.textContent = all.size === 1 ? [...all][0] : all.size ? s.col.label : '';
      } else if (s.kind === 'kpi') kpi(el, s, rows);
      else if (s.kind === 'table') table(el, s, rows);
      else if (s.kind === 'cross') cross(el, s, rows);
      else if (s.kind === 'map') map(el, s, rows);
      else if (s.kind === 'scatter') scatter(el, s, rows);
      else if (s.kind === 'pie') pie(el, s, rows, name);
      else if (s.kind === 'line') lines(el, s, rows, name);
      else bars(el, s, rows, name);
      visible(el);
    });
  });
})();
