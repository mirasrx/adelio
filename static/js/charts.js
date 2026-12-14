// Лёгкие SVG-графики без внешних библиотек
import { esc } from './ui.js';

const W = 520, H = 230, PAD = { l: 44, r: 16, t: 14, b: 30 };

// Максимум оси, кратный 4 «красивым» целым шагам (все наши не-процентные графики — счётчики)
function niceMax(v) {
  if (v <= 0) return 4;
  const raw = v / 4;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  let step = 10 * p;
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= raw) { step = m * p; break; }
  return Math.max(1, step) * 4;
}

function axes(maxY, labels, fmtY, ticks = 4) {
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  let s = '';
  for (let i = 0; i <= ticks; i++) {
    const y = PAD.t + ih - (ih * i) / ticks;
    const v = (maxY * i) / ticks;
    s += `<line class="grid-line" x1="${PAD.l}" x2="${W - PAD.r}" y1="${y}" y2="${y}"/>`;
    s += `<text x="${PAD.l - 8}" y="${y + 4}" text-anchor="end">${esc(fmtY(v))}</text>`;
  }
  const step = Math.max(1, Math.ceil(labels.length / 6));
  labels.forEach((lab, i) => {
    if (i % step) return;
    const x = PAD.l + (labels.length === 1 ? iw / 2 : (iw * i) / (labels.length - 1));
    s += `<text x="${x}" y="${H - 8}" text-anchor="middle">${esc(lab)}</text>`;
  });
  return s;
}

/** series: [{name, color, values: [number|null], fmt?}] */
export function lineChart({ labels, series, maxY, fmtY = (v) => Math.round(v), area = false, tipLabels }) {
  const all = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
  const max = maxY ?? niceMax(Math.max(1, ...all));
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  const X = (i) => PAD.l + (labels.length === 1 ? iw / 2 : (iw * i) / (labels.length - 1));
  const Y = (v) => PAD.t + ih - (ih * v) / max;
  let body = axes(max, labels, fmtY);
  series.forEach((s, si) => {
    const gid = `lg${si}${Math.random().toString(36).slice(2, 6)}`;
    let segs = [], cur = [];
    s.values.forEach((v, i) => {
      if (v === null || v === undefined) { if (cur.length) segs.push(cur); cur = []; } else cur.push([X(i), Y(v)]);
    });
    if (cur.length) segs.push(cur);
    if (area) {
      body += `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.color}" stop-opacity=".25"/><stop offset="1" stop-color="${s.color}" stop-opacity="0"/></linearGradient></defs>`;
      segs.forEach((seg) => {
        if (seg.length < 2) return;
        body += `<path d="M${seg[0][0]},${PAD.t + ih} L${seg.map((p) => p.join(',')).join(' L')} L${seg[seg.length - 1][0]},${PAD.t + ih} Z" fill="url(#${gid})"/>`;
      });
    }
    segs.forEach((seg) => {
      if (seg.length > 1) body += `<path d="M${seg.map((p) => p.join(',')).join(' L')}" fill="none" stroke="${s.color}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
    });
    s.values.forEach((v, i) => {
      if (v === null || v === undefined) return;
      const tip = `${(tipLabels || labels)[i]} · ${s.name}: ${(s.fmt || fmtY)(v)}`;
      body += `<circle class="dotp" data-tip="${esc(tip)}" cx="${X(i)}" cy="${Y(v)}" r="${s.values.length > 40 ? 2.5 : 4}" fill="#fff" stroke="${s.color}" stroke-width="2"/>`;
    });
  });
  return wrap(body, series);
}

export function barChart({ labels, series, fmtY = (v) => Math.round(v), stacked = false, tipLabels, maxY }) {
  const sums = labels.map((_, i) => (stacked ? series.reduce((a, s) => a + (s.values[i] || 0), 0) : Math.max(...series.map((s) => s.values[i] || 0))));
  const max = maxY ?? niceMax(Math.max(1, ...sums));
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  const slot = iw / labels.length;
  const bw = Math.max(2, Math.min(36, slot * 0.65));
  let body = '';
  const ticks = 4;
  for (let i = 0; i <= ticks; i++) {
    const y = PAD.t + ih - (ih * i) / ticks;
    body += `<line class="grid-line" x1="${PAD.l}" x2="${W - PAD.r}" y1="${y}" y2="${y}"/><text x="${PAD.l - 8}" y="${y + 4}" text-anchor="end">${esc(fmtY((max * i) / ticks))}</text>`;
  }
  const step = Math.max(1, Math.ceil(labels.length / 6));
  labels.forEach((lab, i) => {
    const cx = PAD.l + slot * i + slot / 2;
    let base = PAD.t + ih;
    const n = series.length;
    series.forEach((s, si) => {
      const v = s.values[i] || 0;
      if (!v) return;
      const h = (ih * v) / max;
      const w = stacked ? bw : bw / n;
      const x = stacked ? cx - bw / 2 : cx - bw / 2 + w * si;
      const y = stacked ? base - h : PAD.t + ih - h;
      if (stacked) base -= h;
      const tip = `${(tipLabels || labels)[i]} · ${s.name}: ${(s.fmt || fmtY)(v)}`;
      body += `<rect class="bar" data-tip="${esc(tip)}" x="${x}" y="${y}" width="${Math.max(1, w - (stacked ? 0 : 2))}" height="${h}" rx="${Math.min(5, w / 3)}" fill="${s.color}"/>`;
    });
    if (i % step === 0) body += `<text x="${cx}" y="${H - 8}" text-anchor="middle">${esc(lab)}</text>`;
  });
  return wrap(body, series);
}

function wrap(body, series) {
  const legend = series.length > 1
    ? `<div class="chart-legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>`
    : '';
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">${body}</svg>${legend}`;
}

/** parts: [{label, value, color}] */
export function donut(parts, { size = 180, stroke = 26, center = '', sub = '' } = {}) {
  const total = parts.reduce((a, p) => a + p.value, 0);
  const r = (size - stroke) / 2, c = 2 * Math.PI * r;
  let offset = 0, arcs = '';
  if (!total) {
    arcs = `<circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="#eef0f6" stroke-width="${stroke}"/>`;
  } else {
    parts.forEach((p) => {
      if (!p.value) return;
      const len = (c * p.value) / total;
      arcs += `<circle data-tip="${esc(`${p.label}: ${p.value}`)}" cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${p.color}" stroke-width="${stroke}" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}" transform="rotate(-90 ${size / 2} ${size / 2})"/>`;
      offset += len;
    });
  }
  return `<div class="row" style="gap:22px;flex-wrap:wrap;justify-content:center">
    <div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}" style="transform:none">${arcs}</svg>
      <div class="center"><div><b style="font-size:26px">${esc(center)}</b><span>${esc(sub)}</span></div></div></div>
    <div class="stack" style="gap:8px">${parts.map((p) => `<div class="row small"><i style="width:10px;height:10px;border-radius:3px;background:${p.color};display:inline-block"></i><span class="grow">${esc(p.label)}</span><b>${p.value}</b><span class="muted">${total ? Math.round((100 * p.value) / total) : 0}%</span></div>`).join('')}</div>
  </div>`;
}

/** rows: [{name, value (0-100) | null, color, extra}] */
export function hbars(rows) {
  if (!rows.length) return '<p class="muted small">Нет данных</p>';
  return rows.map((r) => `<div class="hbar">
    <span class="name" title="${esc(r.name)}">${esc(r.name)}</span>
    <span class="track"><span style="width:${r.value ?? 0}%;background:${r.color || 'var(--primary)'}"></span></span>
    <span class="val">${r.value === null || r.value === undefined ? '—' : Math.round(r.value) + '%'}</span>
  </div>`).join('');
}

// Всплывающие подсказки для элементов с data-tip
let tipEl;
document.addEventListener('mouseover', (e) => {
  const t = e.target.closest?.('[data-tip]');
  if (!t) { tipEl?.remove(); tipEl = null; return; }
  if (!tipEl) { tipEl = document.createElement('div'); tipEl.className = 'tip'; document.body.appendChild(tipEl); }
  tipEl.textContent = t.getAttribute('data-tip');
});
document.addEventListener('mousemove', (e) => {
  if (!tipEl) return;
  const x = Math.min(e.clientX + 12, window.innerWidth - tipEl.offsetWidth - 8);
  tipEl.style.left = `${x}px`;
  tipEl.style.top = `${e.clientY + 14}px`;
});
