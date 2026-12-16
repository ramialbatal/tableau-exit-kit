// Tableau Exit Kit: one drawing for every migrated chart.
// Each chart is an element with data-draw and a data-chart spec written by
// the builder: {source, kind, x, y, xType, yType, label}. What the data
// decides is drawn here; every word known at build time is in the HTML.
(function () {
  const SPECS = new Map();
  document.querySelectorAll('[data-chart]').forEach((el) => {
    SPECS.set(el.dataset.draw, JSON.parse(el.dataset.chart));
  });

  const num = d3.format(',.2~f');
  const big = d3.format('.3~s');
  const fmt = (v, type) => {
    if (v === null || v === undefined || v === '') return 'Null';
    if (type === 'number') return Math.abs(v) >= 1e6 ? big(v) : num(v);
    if (type === 'date' && v instanceof Date) return d3.utcFormat('%Y-%m-%d')(v);
    return String(v);
  };
  const parseDate = (v) => (typeof v === 'string' ? (d3.isoParse(v.length === 10 ? v + 'T00:00:00Z' : v)) : v);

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
  function tooltip(box) {
    const t = document.createElement('div');
    t.className = 'tek-tip';
    t.hidden = true;
    box.appendChild(t);
    let shownBy = null;
    box.addEventListener('pointerdown', (ev) => { if (ev !== shownBy) t.hidden = true; });
    return {
      show(ev, text) {
        const r = box.getBoundingClientRect();
        shownBy = ev;
        t.textContent = text;
        t.hidden = false;
        t.style.left = Math.max(0, Math.min(ev.clientX - r.left + 12, r.width - 160)) + 'px';
        t.style.top = (ev.clientY - r.top + 12) + 'px';
      },
      hide(ev) { if (!ev || ev.pointerType !== 'touch') t.hidden = true; },
    };
  }

  function kpi(el, s, rows) {
    el.textContent = rows.length ? fmt(rows[0][s.y], s.yType) : '—';
  }

  function table(el, s, rows) {
    el.replaceChildren(...rows.map((r) => {
      const tr = document.createElement('tr');
      s.columns.forEach((c) => {
        const td = document.createElement('td');
        td.textContent = fmt(r[c.name], c.type);
        if (c.type === 'number') td.className = 'tek-num';
        tr.appendChild(td);
      });
      return tr;
    }));
  }

  function chart(el, s, rows) {
    const w = Math.max(el.clientWidth || 600, 240);
    const h = 260;
    const horizontal = s.kind === 'hbar';
    const cat = horizontal ? s.y : s.x;
    const val = horizontal ? s.x : s.y;
    const valType = horizontal ? s.xType : s.yType;
    const full = rows.map((r) => fmt(r[cat], s.kind === 'line' ? s.xType : 'text'));
    const vals = rows.map((r) => r[val]).filter((v) => typeof v === 'number');
    const lo = Math.min(0, d3.min(vals) ?? 0);
    const hi = Math.max(0, d3.max(vals) ?? 0) || 1;
    const valTicks = d3.scaleLinear().domain([lo, hi]).nice().ticks(5).map((v) => fmt(v, valType));
    const tickW = d3.max(measure(el, valTicks)) || 20;
    const lastTick = measure(el, [valTicks[valTicks.length - 1] || ''])[0];
    let labels = full;
    let rotate = false;
    let m;
    if (horizontal) {
      // Category names on the left: as wide as the longest, up to 40% of the chart.
      const room = w * 0.4;
      labels = full.map((t) => fit(el, t, room));
      m = { t: 8, r: 12 + lastTick / 2, b: 28, l: 12 + (d3.max(measure(el, labels)) || 20) };
    } else {
      m = { t: 8, r: 16, b: 28, l: 12 + tickW };
      if (s.kind !== 'line') {
        // Category names under the bars: turned when they do not fit side by side.
        const each = (w - m.l - m.r) / Math.max(1, full.length);
        const widest = d3.max(measure(el, full)) || 0;
        if (widest > each * 0.9) {
          rotate = true;
          labels = full.map((t) => fit(el, t, 120));
          m.b = 16 + Math.min(120, d3.max(measure(el, labels)) || 0) * 0.7;
        }
      } else {
        m.r = 16 + 30;            // half the last date or year on the axis
      }
    }
    const iw = Math.max(40, w - m.l - m.r);
    const ih = h - m.t - m.b;

    const svg = d3.create('svg').attr('width', w).attr('height', h).attr('role', 'img')
      .attr('aria-label', s.label);
    const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
    const box = document.createElement('div');
    box.className = 'tek-chart-box';
    const tip = tooltip(box);
    const color = dash.colors[0];

    if (s.kind === 'line') {
      const pts = rows.filter((r) => r[s.x] !== null && r[s.x] !== undefined && typeof r[s.y] === 'number')
        .map((r) => ({ x: s.xType === 'date' ? parseDate(r[s.x]) : +r[s.x], y: r[s.y] }))
        .sort((a, b) => a.x - b.x);
      const x = (s.xType === 'date' ? d3.scaleUtc() : d3.scaleLinear())
        .domain(d3.extent(pts, (p) => p.x)).range([0, iw]);
      const y = d3.scaleLinear().domain([lo, hi]).nice().range([ih, 0]);
      const xAxis = s.xType === 'date' ? d3.axisBottom(x).ticks(Math.max(2, Math.floor(iw / 90)))
        : d3.axisBottom(x).ticks(Math.max(2, Math.floor(iw / 70))).tickFormat(d3.format('d'));
      g.append('g').attr('transform', `translate(0,${ih})`).call(xAxis).call(styleAxis);
      g.append('g').call(d3.axisLeft(y).ticks(5).tickFormat((v) => fmt(v, 'number'))).call(styleAxis);
      g.append('path').datum(pts).attr('fill', 'none').style('stroke', color).attr('stroke-width', 2)
        .attr('d', d3.line().x((p) => x(p.x)).y((p) => y(p.y)));
      g.selectAll('circle').data(pts).join('circle').attr('r', 3).attr('cx', (p) => x(p.x))
        .attr('cy', (p) => y(p.y)).style('fill', color)
        .on('pointermove pointerdown', (ev, p) => tip.show(ev, `${fmt(p.x, s.xType)}: ${fmt(p.y, 'number')}`))
        .on('pointerleave', (ev) => tip.hide(ev));
    } else {
      const band = d3.scaleBand().domain(d3.range(rows.length)).padding(0.2);
      const named = (axis) => axis.tickFormat((i) => labels[i]);
      const lin = d3.scaleLinear().domain([lo, hi]).nice();
      if (horizontal) {
        band.range([0, ih]);
        lin.range([0, iw]);
        g.append('g').call(named(d3.axisLeft(band))).call(styleAxis);
        g.append('g').attr('transform', `translate(0,${ih})`)
          .call(d3.axisBottom(lin).ticks(Math.max(2, Math.floor(iw / 80))).tickFormat((v) => fmt(v, 'number')))
          .call(styleAxis);
      } else {
        band.range([0, iw]);
        lin.range([ih, 0]);
        const xa = g.append('g').attr('transform', `translate(0,${ih})`).call(named(d3.axisBottom(band))).call(styleAxis);
        if (rotate) {
          xa.selectAll('text').attr('text-anchor', 'end').attr('dx', '-0.5em').attr('dy', '0.3em')
            .attr('transform', 'rotate(-40)');
        }
        g.append('g').call(d3.axisLeft(lin).ticks(5).tickFormat((v) => fmt(v, 'number'))).call(styleAxis);
      }
      g.selectAll('rect').data(rows).join('rect')
        .style('fill', color)
        .attr(horizontal ? 'y' : 'x', (r, i) => band(i))
        .attr(horizontal ? 'height' : 'width', band.bandwidth())
        .attr(horizontal ? 'x' : 'y', (r) => (horizontal ? lin(Math.min(0, r[val] ?? 0)) : lin(Math.max(0, r[val] ?? 0))))
        .attr(horizontal ? 'width' : 'height', (r) => Math.abs(lin(r[val] ?? 0) - lin(0)))
        .on('pointermove pointerdown', (ev, r) => tip.show(ev, `${fmt(r[cat], 'text')}: ${fmt(r[val], 'number')}`))
        .attr('aria-label', (r) => `${fmt(r[cat], 'text')}: ${fmt(r[val], 'number')}`)
        .on('pointerleave', (ev) => tip.hide(ev));
    }
    box.prepend(svg.node());
    el.replaceChildren(box);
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
    const tip = tooltip(box);
    const describe = (m) => [m.name, ...s.tips.map((c) => `${c.label}: ${fmt(m.r[c.name], c.type)}`)]
      .filter(Boolean).join(' · ');

    // Colour: shades of one colour for a number (a second for negatives),
    // the series colours for a category; the same colour without one.
    const colVals = s.color ? marks.map((m) => m.r[s.color]) : [];
    let paint = () => dash.colors[0];
    let shade = () => 0.85;
    let legend = null;
    if (s.color && s.colorType === 'number') {
      const nums = colVals.filter((v) => typeof v === 'number');
      const lo = d3.min(nums) ?? 0, hi = d3.max(nums) ?? 0;
      const top = Math.max(Math.abs(lo), Math.abs(hi)) || 1;
      const neg = lo < 0;
      paint = (m) => ((m.r[s.color] ?? 0) < 0 ? dash.colors[1] : dash.colors[0]);
      shade = (m) => (typeof m.r[s.color] === 'number' ? 0.15 + 0.85 * Math.abs(m.r[s.color]) / (neg ? top : (hi || 1)) : 0.08);
      legend = { kind: 'range', lo, hi, label: s.colorLabel };
    } else if (s.color) {
      const cats = [...new Set(colVals.map((v) => fmt(v, 'text')))];
      const pick = new Map(cats.map((c, i) => [c, dash.colors[i % dash.colors.length]]));
      paint = (m) => pick.get(fmt(m.r[s.color], 'text'));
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
        .on('pointermove pointerdown', (ev, m) => tip.show(ev, describe(m))).on('pointerleave', (ev) => tip.hide(ev));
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
      .on('pointermove pointerdown', (ev, m) => tip.show(ev, describe(m))).on('pointerleave', (ev) => tip.hide(ev));
    // Labels where an outline has room for one.
    if (s.text) {
      const room = marks.filter((m) => pos(m) && (filled && m.shape ? path.area(m.shape) > 900 : !filled));
      svg.append('g').selectAll('text').data(room).join('text')
        .attr('x', (m) => pos(m)[0])
        .attr('y', (m) => pos(m)[1] - (filled ? 0 : 10))
        .attr('text-anchor', 'middle').attr('dy', '0.35em').style('pointer-events', 'none')
        .style('font-size', 'var(--cds-font-size-caption)').style('fill', 'var(--color-fg)')
        .text((m) => fmt(m.r[s.text], s.textType));
    }
    box.prepend(svg.node());

    if (legend) {
      const lg = document.createElement('div');
      lg.className = 'tek-legend';
      if (legend.kind === 'range') {
        const span = document.createElement('span');
        span.textContent = `${legend.label}: ${fmt(legend.lo, 'number')} to ${fmt(legend.hi, 'number')}, `
          + (legend.lo < 0 ? 'darker is further from 0, the second colour below 0' : 'darker is more');
        lg.appendChild(span);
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
    const yTicks = d3.scaleLinear().domain(ext(s.y)).nice().ticks(5).map((v) => fmt(v, 'number'));
    const m = { t: 8, r: 16, b: 40, l: 16 + (d3.max(measure(el, yTicks)) || 20) };
    const iw = Math.max(40, w - m.l - m.r);
    const ih = h - m.t - m.b;
    const x = d3.scaleLinear().domain(ext(s.x)).nice().range([0, iw]);
    const y = d3.scaleLinear().domain(ext(s.y)).nice().range([ih, 0]);
    const svg = d3.create('svg').attr('width', w).attr('height', h).attr('role', 'img')
      .attr('aria-label', s.label);
    const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
    const box = document.createElement('div');
    box.className = 'tek-chart-box';
    const tip = tooltip(box);
    g.append('g').attr('transform', `translate(0,${ih})`)
      .call(d3.axisBottom(x).ticks(Math.max(2, Math.floor(iw / 80))).tickFormat((v) => fmt(v, 'number')))
      .call(styleAxis);
    g.append('g').call(d3.axisLeft(y).ticks(5).tickFormat((v) => fmt(v, 'number'))).call(styleAxis);
    g.append('text').attr('x', iw).attr('y', ih + 34).attr('text-anchor', 'end')
      .style('fill', 'var(--color-fg)').style('font-size', 'var(--cds-font-size-caption)').text(s.xLabel);
    g.append('text').attr('x', 4).attr('y', 0).attr('dy', '0.8em')
      .style('fill', 'var(--color-fg)').style('font-size', 'var(--cds-font-size-caption)').text(s.yLabel);
    const cats = s.color ? [...new Set(pts.map((r) => fmt(r[s.color], 'text')))] : [];
    const pick = new Map(cats.map((c, i) => [c, dash.colors[i % dash.colors.length]]));
    const describe = (r) => [...(s.tips || []).map((c) => `${c.label}: ${fmt(r[c.name], c.type)}`)].join('\n');
    g.selectAll('circle').data(pts).join('circle').attr('r', 3.5)
      .attr('cx', (r) => x(r[s.x])).attr('cy', (r) => y(r[s.y]))
      .style('fill', (r) => (s.color ? pick.get(fmt(r[s.color], 'text')) : dash.colors[0]))
      .style('fill-opacity', 0.75)
      .attr('aria-label', describe)
      .on('pointermove pointerdown', (ev, r) => tip.show(ev, describe(r)))
      .on('pointerleave', (ev) => tip.hide(ev));
    box.prepend(svg.node());
    if (cats.length > 1) {
      const legend = document.createElement('div');
      legend.className = 'tek-legend';
      legend.textContent = cats.slice(0, 12).map((c) => `● ${c}`).join('   ') + (cats.length > 12 ? '   …' : '');
      box.appendChild(legend);
    }
    el.replaceChildren(box);
  }

  SPECS.forEach((s, name) => {
    dash.draw(name, (el) => {
      const d = dash.data(s.source);
      if (!state(el, d)) return;
      if (s.kind === 'kpi') kpi(el, s, d.data);
      else if (s.kind === 'table') table(el, s, d.data);
      else if (s.kind === 'map') map(el, s, d.data);
      else if (s.kind === 'scatter') scatter(el, s, d.data);
      else chart(el, s, d.data);
    });
  });
})();
