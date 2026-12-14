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

  function tooltip(box) {
    const t = document.createElement('div');
    t.className = 'tek-tip';
    t.hidden = true;
    box.appendChild(t);
    return {
      show(ev, text) {
        const r = box.getBoundingClientRect();
        t.textContent = text;
        t.hidden = false;
        t.style.left = Math.min(ev.clientX - r.left + 12, r.width - 160) + 'px';
        t.style.top = (ev.clientY - r.top + 12) + 'px';
      },
      hide() { t.hidden = true; },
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
        .on('pointermove', (ev, p) => tip.show(ev, `${fmt(p.x, s.xType)}: ${fmt(p.y, 'number')}`))
        .on('pointerleave', () => tip.hide());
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
        .on('pointermove', (ev, r) => tip.show(ev, `${fmt(r[cat], 'text')}: ${fmt(r[val], 'number')}`))
        .attr('aria-label', (r) => `${fmt(r[cat], 'text')}: ${fmt(r[val], 'number')}`)
        .on('pointerleave', () => tip.hide());
    }
    box.prepend(svg.node());
    el.replaceChildren(box);
  }

  SPECS.forEach((s, name) => {
    dash.draw(name, (el) => {
      const d = dash.data(s.source);
      if (!state(el, d)) return;
      if (s.kind === 'kpi') kpi(el, s, d.data);
      else if (s.kind === 'table') table(el, s, d.data);
      else chart(el, s, d.data);
    });
  });
})();
