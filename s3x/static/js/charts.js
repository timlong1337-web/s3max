/* S3X native SVG charts — no dependencies. */
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const PALETTE = ['#4f8cff', '#3fcf8e', '#ffb454', '#b48cff', '#56b8ff',
    '#ff5d7a', '#ffd166', '#ff9455', '#7ee0d2', '#9aa5ff', '#e08cc9', '#8fce5a'];

  function el(tag, attrs, parent) {
    const node = document.createElementNS(NS, tag);
    for (const k in attrs) node.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(node);
    return node;
  }

  function svg(width, height) {
    return el('svg', { viewBox: `0 0 ${width} ${height}`, width: '100%', preserveAspectRatio: 'xMidYMid meet' });
  }

  function color(i) { return PALETTE[i % PALETTE.length]; }

  /* Donut: data = [{label, value}] */
  function donut(container, data, opts = {}) {
    container.innerHTML = '';
    const total = data.reduce((a, d) => a + d.value, 0);
    const size = 150, r = 58, cx = 75, cy = 75, sw = 22;
    const s = svg(size, size);
    if (total <= 0) {
      el('circle', { cx, cy, r, fill: 'none', stroke: 'var(--surface-3)', 'stroke-width': sw }, s);
    } else {
      let angle = -90;
      data.forEach((d, i) => {
        const frac = d.value / total;
        if (frac <= 0) return;
        const sweep = frac * 360;
        const large = sweep > 180 ? 1 : 0;
        const a0 = angle * Math.PI / 180, a1 = (angle + sweep) * Math.PI / 180;
        const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
        const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
        const path = frac >= 0.999
          ? el('circle', { cx, cy, r, fill: 'none' }, s)
          : el('path', { d: `M ${x0} ${y0} A ${r} ${r} 0 ${large} 1 ${x1} ${y1}`, fill: 'none' }, s);
        path.setAttribute('stroke', d.color || color(i));
        path.setAttribute('stroke-width', sw);
        const tip = `${d.label}: ${d.fmt || d.value}`;
        el('title', {}, path).textContent = tip;
        angle += sweep;
      });
    }
    container.appendChild(s);
    if (opts.center) {
      container.style.position = 'relative';
      const c = document.createElement('div');
      c.style.cssText = 'position:absolute;inset:0;display:grid;place-items:center;text-align:center;pointer-events:none';
      c.innerHTML = opts.center;
      container.appendChild(c);
    }
    if (opts.legend !== false) legend(container, data);
  }

  function legend(container, data) {
    const lg = document.createElement('div');
    lg.className = 'chart-legend';
    data.forEach((d, i) => {
      const li = document.createElement('div');
      li.className = 'li';
      const sw = document.createElement('span');
      sw.className = 'sw';
      sw.style.background = d.color || color(i);
      li.appendChild(sw);
      li.appendChild(document.createTextNode(`${d.label} — ${d.fmt !== undefined ? d.fmt : d.value}`));
      lg.appendChild(li);
    });
    container.appendChild(lg);
  }

  /* Horizontal bars: data = [{label, value, fmt}] */
  function hbars(container, data, opts = {}) {
    container.innerHTML = '';
    if (!data.length) { container.innerHTML = '<div class="empty-min">No data</div>'; return; }
    const max = Math.max(...data.map(d => d.value), 1);
    const rowH = 26, labelW = opts.labelWidth || 150, width = 460;
    const height = data.length * rowH + 4;
    const s = svg(width, height);
    data.forEach((d, i) => {
      const y = i * rowH + 4;
      const t = el('text', { x: labelW - 8, y: y + 12, 'text-anchor': 'end', 'font-size': 10.5, fill: 'var(--text-2)' }, s);
      t.textContent = d.label.length > 24 ? d.label.slice(0, 22) + '…' : d.label;
      el('rect', { x: labelW, y, width: Math.max((width - labelW - 70) * d.value / max, 1.5), height: 15, rx: 3, fill: d.color || color(opts.mono ? 0 : i) }, s);
      const v = el('text', { x: labelW + Math.max((width - labelW - 70) * d.value / max, 1.5) + 6, y: y + 12, 'font-size': 10, fill: 'var(--muted)' }, s);
      v.textContent = d.fmt !== undefined ? d.fmt : d.value;
      el('title', {}, s).textContent = `${d.label}: ${d.fmt || d.value}`;
    });
    container.appendChild(s);
  }

  /* Vertical bars: data = [{label, value}] */
  function bars(container, data, opts = {}) {
    container.innerHTML = '';
    if (!data.length) { container.innerHTML = '<div class="empty-min">No data</div>'; return; }
    const width = 460, height = opts.height || 180, pad = 24, bottom = 28;
    const max = Math.max(...data.map(d => d.value), 1);
    const s = svg(width, height);
    const bw = Math.min(46, (width - pad * 2) / data.length - 8);
    data.forEach((d, i) => {
      const x = pad + i * ((width - pad * 2) / data.length) + 4;
      const h = (height - bottom - 12) * d.value / max;
      el('rect', { x, y: height - bottom - h, width: bw, height: Math.max(h, 1), rx: 3, fill: d.color || color(opts.mono ? 0 : i) }, s);
      const t = el('text', { x: x + bw / 2, y: height - bottom + 13, 'text-anchor': 'middle', 'font-size': 9.5, fill: 'var(--muted)' }, s);
      t.textContent = d.label.length > 9 ? d.label.slice(0, 8) + '…' : d.label;
      const v = el('text', { x: x + bw / 2, y: height - bottom - h - 4, 'text-anchor': 'middle', 'font-size': 9.5, fill: 'var(--text-2)' }, s);
      v.textContent = d.fmt !== undefined ? d.fmt : d.value;
      el('title', {}, s).textContent = `${d.label}: ${d.fmt || d.value}`;
    });
    container.appendChild(s);
  }

  /* Line/sparkline: values = number[] */
  function sparkline(container, values, opts = {}) {
    container.innerHTML = '';
    if (!values.length) { container.innerHTML = '<div class="empty-min">No data</div>'; return; }
    const width = opts.width || 460, height = opts.height || 90, pad = 6;
    const max = Math.max(...values, 1), min = Math.min(...values, 0);
    const s = svg(width, height);
    const pts = values.map((v, i) => {
      const x = pad + i * (width - pad * 2) / Math.max(values.length - 1, 1);
      const y = height - pad - (height - pad * 2) * (v - min) / Math.max(max - min, 1);
      return `${x},${y}`;
    });
    el('polyline', { points: pts.join(' '), fill: 'none', stroke: opts.color || PALETTE[0], 'stroke-width': 2 }, s);
    if (opts.fill !== false) {
      el('polygon', { points: `${pad},${height - pad} ${pts.join(' ')} ${width - pad},${height - pad}`, fill: opts.color || PALETTE[0], opacity: 0.12 }, s);
    }
    container.appendChild(s);
  }

  /* Gauge / score ring: value 0-100 */
  function gauge(container, value, opts = {}) {
    container.innerHTML = '';
    const size = opts.size || 120, r = size / 2 - 12, c = size / 2;
    const s = svg(size, size);
    const circumference = 2 * Math.PI * r;
    el('circle', { cx: c, cy: c, r, fill: 'none', stroke: 'var(--surface-3)', 'stroke-width': 11 }, s);
    const col = value >= 85 ? 'var(--green)' : value >= 60 ? 'var(--yellow)' : 'var(--red)';
    el('circle', {
      cx: c, cy: c, r, fill: 'none', stroke: col, 'stroke-width': 11, 'stroke-linecap': 'round',
      'stroke-dasharray': `${circumference * value / 100} ${circumference}`,
      transform: `rotate(-90 ${c} ${c})`
    }, s);
    container.classList.add('score-ring');
    container.appendChild(s);
    const label = document.createElement('div');
    label.className = 'val';
    label.innerHTML = `${Math.round(value)}<small>${opts.suffix || '/100'}</small>`;
    container.appendChild(label);
  }

  window.Charts = { donut, hbars, bars, sparkline, gauge, legend, color, PALETTE };
})();
