// Общие UI-утилиты: экранирование, тосты, модальные окна, форматирование
export const LETTERS = 'ABCDEFGHIJKL';
export const PALETTE = ['#4f46e5', '#7c3aed', '#2563eb', '#0891b2', '#059669', '#d97706', '#db2777', '#475569'];

export function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export function plural(n, one, few, many) {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}
export const pl = (n, one, few, many) => `${n} ${plural(n, one, few, many)}`;

export function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h} ч ${m} мин`;
  if (m) return s ? `${m} мин ${s} с` : `${m} мин`;
  return `${s} с`;
}
export function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = String(m).padStart(2, '0'), ss = String(s).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
export function fmtDate(iso, withTime = true) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const opts = { day: 'numeric', month: 'short', year: d.getFullYear() !== new Date().getFullYear() ? 'numeric' : undefined };
  if (withTime) Object.assign(opts, { hour: '2-digit', minute: '2-digit' });
  return d.toLocaleString('ru-RU', opts);
}
export function fmtPct(v, digits = 0) {
  return v === null || v === undefined ? '—' : `${Number(v).toFixed(digits).replace('.', ',')}%`;
}
export function gradeOf(score) {
  if (score === null || score === undefined) return null;
  if (score >= 90) return { mark: 5, label: 'Отлично' };
  if (score >= 75) return { mark: 4, label: 'Хорошо' };
  if (score >= 60) return { mark: 3, label: 'Удовлетворительно' };
  return { mark: 2, label: 'Неудовлетворительно' };
}
export function scorePill(score) {
  if (score === null || score === undefined) return '<span class="score-pill" style="background:var(--surface-2);color:var(--muted)">—</span>';
  return `<span class="score-pill score-${gradeOf(score).mark}">${fmtPct(score)}</span>`;
}
export const MODE = {
  learn: { label: 'Обучение', icon: '📘', chip: 'primary' },
  exam: { label: 'Экзамен', icon: '🎓', chip: 'violet' },
  mistakes: { label: 'Работа над ошибками', icon: '🔁', chip: 'red' },
};
export function modeChip(mode) {
  const m = MODE[mode] || { label: mode, icon: '', chip: '' };
  return `<span class="chip ${m.chip}">${m.icon} ${esc(m.label)}</span>`;
}
export function subjectChip(name, color) {
  if (!name) return '';
  return `<span class="chip"><span class="dot" style="background:${esc(color || '#4f46e5')}"></span>${esc(name)}</span>`;
}

export function ring(pct, { size = 168, stroke = 14, color = 'url(#ringGrad)', label = '', sub = '' } = {}) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(100, pct || 0));
  const id = 'rg' + Math.random().toString(36).slice(2, 8);
  const stroke2 = color === 'url(#ringGrad)' ? `url(#${id})` : color;
  return `<div class="ring ${size < 150 ? 'sm' : ''}" style="width:${size}px;height:${size}px">
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4f46e5"/><stop offset="1" stop-color="#7c3aed"/></linearGradient></defs>
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="#eef0f6" stroke-width="${stroke}"/>
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${stroke2}" stroke-width="${stroke}"
        stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - v / 100)}" style="transition:stroke-dashoffset .8s ease"/>
    </svg>
    <div class="center"><div><b>${esc(label)}</b><span>${esc(sub)}</span></div></div>
  </div>`;
}

// ---------------------------------------------------------------- toasts
export function toast(message, type = 'info', ms = 3800) {
  const box = document.getElementById('toasts');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .3s, transform .3s';
    el.style.opacity = '0';
    el.style.transform = 'translateX(30px)';
    setTimeout(() => el.remove(), 300);
  }, ms);
}
export function toastError(e) {
  toast(e?.message || String(e), 'error', 6000);
}

// ---------------------------------------------------------------- modal
export function modal({ title, body, foot = '', wide = false, onMount }) {
  return new Promise((resolve) => {
    const wrap = document.createElement('div');
    wrap.className = 'modal-wrap';
    wrap.innerHTML = `<div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">
      <div class="modal-head"><h2>${esc(title)}</h2><button class="icon-btn" data-close aria-label="Закрыть">✕</button></div>
      <div class="modal-body">${body}</div>
      ${foot ? `<div class="modal-foot">${foot}</div>` : ''}
    </div>`;
    const close = (value) => {
      document.removeEventListener('keydown', onKey);
      wrap.remove();
      resolve(value);
    };
    const onKey = (e) => { if (e.key === 'Escape') close(null); };
    document.addEventListener('keydown', onKey);
    wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) close(null); });
    wrap.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => close(null)));
    document.body.appendChild(wrap);
    const first = wrap.querySelector('input, textarea, select');
    if (first) setTimeout(() => first.focus(), 30);
    onMount?.(wrap.querySelector('.modal'), close);
  });
}

export function confirmDialog(text, { title = 'Подтверждение', ok = 'Подтвердить', danger = false } = {}) {
  return modal({
    title,
    body: `<p style="white-space:pre-wrap">${esc(text)}</p>`,
    foot: `<button class="btn" data-close>Отмена</button><button class="btn ${danger ? 'danger solid' : 'primary'}" data-ok>${esc(ok)}</button>`,
    onMount: (m, close) => {
      const b = m.querySelector('[data-ok]');
      b.addEventListener('click', () => close(true));
      setTimeout(() => b.focus(), 30);
    },
  }).then((v) => v === true);
}

export function promptDialog(title, { value = '', label = '', multiline = false, ok = 'Сохранить', placeholder = '' } = {}) {
  const input = multiline
    ? `<textarea class="textarea" rows="6" data-val placeholder="${esc(placeholder)}">${esc(value)}</textarea>`
    : `<input class="input" data-val value="${esc(value)}" placeholder="${esc(placeholder)}">`;
  return modal({
    title,
    body: `<div class="field">${label ? `<label>${esc(label)}</label>` : ''}${input}</div>`,
    foot: `<button class="btn" data-close>Отмена</button><button class="btn primary" data-ok>${esc(ok)}</button>`,
    onMount: (m, close) => {
      const f = m.querySelector('[data-val]');
      m.querySelector('[data-ok]').addEventListener('click', () => close(f.value));
      if (!multiline) f.addEventListener('keydown', (e) => { if (e.key === 'Enter') close(f.value); });
    },
  });
}

export function setBusy(btn, busy, text) {
  if (!btn) return;
  if (busy) {
    btn.dataset.html = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner sm"></span> ${esc(text || 'Подождите…')}`;
  } else {
    btn.disabled = false;
    if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
}

export function loader() {
  return '<div class="loader"><div class="spinner"></div></div>';
}

export function debounce(fn, ms = 300) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

export function shuffle(arr) {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}
