// Adelio — точка входа SPA: авторизация, каркас, маршрутизация
import { api, setUnauthorizedHandler } from './api.js';
import { $, esc, loader, toast, toastError, setBusy } from './ui.js';
import * as dashboard from './views/dashboard.js';
import * as subjects from './views/subjects.js';
import * as questions from './views/questions.js';
import * as importer from './views/import.js';
import * as testSetup from './views/test-setup.js';
import * as runner from './views/runner.js';
import * as result from './views/result.js';
import * as history from './views/history.js';
import * as analytics from './views/analytics.js';
import * as settings from './views/settings.js';
import { initZoom } from './images.js';

initZoom();

export const state = { user: null, mistakes: 0 };

const ROUTES = {
  '': dashboard,
  subjects,
  questions,
  import: importer,
  test: testSetup,
  run: runner,
  result,
  history,
  analytics,
  settings,
};

const NAV = [
  { label: 'Обзор' },
  { href: '#/', key: '', icon: '🏠', text: 'Главная' },
  { href: '#/subjects', key: 'subjects', icon: '📚', text: 'Предметы' },
  { href: '#/questions', key: 'questions', icon: '🗂️', text: 'Банк вопросов' },
  { href: '#/import', key: 'import', icon: '📥', text: 'Загрузка вопросов', admin: true },
  { label: 'Подготовка' },
  { href: '#/test', key: 'test', icon: '✍️', text: 'Тестирование' },
  { href: '#/test?mode=mistakes', key: 'mistakes', icon: '🔁', text: 'Работа над ошибками', badge: true },
  { href: '#/history', key: 'history', icon: '🧾', text: 'Результаты' },
  { href: '#/analytics', key: 'analytics', icon: '📈', text: 'Аналитика' },
  { label: 'Аккаунт' },
  { href: '#/settings', key: 'settings', icon: '⚙️', text: 'Настройки и бэкап' },
];

let cleanup = null;

export function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, query = ''] = raw.split('?');
  const parts = path.split('/').filter(Boolean);
  return { name: parts[0] || '', params: parts.slice(1), query: Object.fromEntries(new URLSearchParams(query)) };
}

export async function refreshBadges() {
  try {
    const r = await api.get('/api/questions?filter=mistakes&per_page=1');
    state.mistakes = r.total;
    const b = document.querySelector('[data-badge]');
    if (b) {
      b.textContent = r.total;
      b.classList.toggle('hidden', !r.total);
    }
  } catch { /* не критично */ }
}

function layout() {
  const u = state.user;
  const initials = (u.name || '?').trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
  $('#root').innerHTML = `
    <div class="app">
      <aside class="sidebar" id="sidebar">
        <div class="brand"><div class="brand-logo">✓</div><div>Adelio<small>подготовка к экзаменам</small></div></div>
        <nav class="nav" id="nav">
          ${NAV.filter((n) => !n.admin || u.can_edit).map((n) => n.label
            ? `<div class="nav-label">${esc(n.label)}</div>`
            : `<a href="${n.href}" data-key="${n.key}"><span class="ico">${n.icon}</span>${esc(n.text)}${n.badge ? '<span class="count hidden" data-badge></span>' : ''}</a>`).join('')}
        </nav>
        <div class="sidebar-user">
          <div class="avatar">${esc(initials)}</div>
          <div class="who"><b>${esc(u.name)}${u.is_admin ? ' <span class="chip" style="font-size:10px;padding:1px 6px">админ</span>' : (u.can_edit ? ' <span class="chip" style="font-size:10px;padding:1px 6px">редактор</span>' : '')}</b><span>${esc(u.email)}</span></div>
          <button class="icon-btn" id="logout" title="Выйти" aria-label="Выйти">⎋</button>
        </div>
      </aside>
      <div class="backdrop" id="backdrop"></div>
      <div class="main">
        <div class="topbar">
          <button class="icon-btn" id="burger" aria-label="Меню">☰</button>
          <div class="brand" style="padding:0;font-size:16px"><div class="brand-logo" style="width:28px;height:28px;font-size:14px">✓</div>Adelio</div>
        </div>
        <main class="content" id="view"></main>
      </div>
    </div>`;
  $('#burger').addEventListener('click', () => document.body.classList.toggle('nav-open'));
  $('#backdrop').addEventListener('click', () => document.body.classList.remove('nav-open'));
  $('#logout').addEventListener('click', async () => {
    try { await api.post('/api/auth/logout'); } catch { /* всё равно выходим */ }
    state.user = null;
    location.hash = '#/';
    renderAuth();
  });
  refreshBadges();
}

async function route() {
  if (!state.user) return;
  if (!$('#view')) layout();
  document.body.classList.remove('nav-open');
  if (typeof cleanup === 'function') { try { cleanup(); } catch { /* */ } }
  cleanup = null;
  const { name, params, query } = parseHash();
  const view = (name === 'import' && !state.user.can_edit) ? null : (ROUTES[name] || dashboard);
  if (!view) { location.hash = '#/questions'; return; }
  const navKey = name === 'test' && query.mode === 'mistakes' ? 'mistakes' : (name === 'run' ? 'test' : name === 'result' ? 'history' : name);
  document.querySelectorAll('#nav a').forEach((a) => a.classList.toggle('active', a.dataset.key === (ROUTES[name] ? navKey : '')));
  const el = $('#view');
  el.innerHTML = loader();
  window.scrollTo(0, 0);
  try {
    const res = await view.render({ el, params, query });
    if (typeof res === 'function') cleanup = res;
    el.classList.remove('fade-in');
    void el.offsetWidth;
    el.classList.add('fade-in');
  } catch (e) {
    if (e?.status === 401) return;
    el.innerHTML = `<div class="card empty"><div class="big">😵</div><h3>Не удалось загрузить страницу</h3><p>${esc(e.message || e)}</p>
      <button class="btn primary" onclick="location.reload()">Обновить</button></div>`;
  }
}

// ---------------------------------------------------------------- авторизация
async function renderAuth(mode = 'login') {
  let inviteRequired = false;
  let firstUser = false;
  if (mode === 'register') {
    try {
      const info = await api.get('/api/auth/signup-info');
      inviteRequired = info.invite_required;
      firstUser = info.first;
    } catch { /* без подсказок */ }
  }
  if (typeof cleanup === 'function') { try { cleanup(); } catch { /* */ } cleanup = null; }
  $('#root').innerHTML = `
  <div class="auth">
    <section class="auth-brand">
      <div class="brand" style="padding:0;color:#fff"><div class="brand-logo" style="background:rgba(255,255,255,.18)">✓</div><div>Adelio<small style="color:rgba(255,255,255,.75)">подготовка к экзаменам</small></div></div>
      <div style="position:relative;z-index:1">
        <h1>Готовьтесь к экзаменам умнее, а не дольше</h1>
        <p class="lead">Загрузите свои тесты из Excel, Word, PDF или CSV — и тренируйтесь в режимах обучения, экзамена и работы над ошибками.</p>
        <div class="auth-feats">
          <div><span>📥</span>Автоматическое распознавание вопросов и ответов</div>
          <div><span>🎓</span>Режим экзамена с таймером и перемешиванием</div>
          <div><span>🔁</span>Работа над ошибками до полного запоминания</div>
          <div><span>📈</span>Аналитика прогресса и слабых мест</div>
        </div>
      </div>
      <p style="opacity:.7;font-size:13px;position:relative;z-index:1">Результаты, ошибки и заметки у каждого свои.</p>
    </section>
    <section class="auth-form">
      <div class="box">
        <h2>${mode === 'login' ? 'Вход в аккаунт' : 'Создание аккаунта'}</h2>
        <p class="muted mt-sm">${mode === 'login' ? 'Рады видеть вас снова 👋' : 'Это займёт меньше минуты'}</p>
        <form class="stack mt" id="authForm" novalidate>
          ${mode === 'register' ? '<div class="field"><label for="name">Имя</label><input class="input" id="name" autocomplete="name" required maxlength="80" placeholder="Как к вам обращаться"></div>' : ''}
          <div class="field"><label for="email">E-mail</label><input class="input" id="email" type="email" autocomplete="email" required placeholder="you@example.com"></div>
          <div class="field"><label for="password">Пароль</label><input class="input" id="password" type="password" autocomplete="${mode === 'login' ? 'current-password' : 'new-password'}" required minlength="6" placeholder="${mode === 'login' ? '••••••' : 'Не менее 6 символов'}"></div>
          ${mode === 'register' && inviteRequired ? '<div class="field"><label for="invite">Код приглашения</label><input class="input" id="invite" autocomplete="off" required maxlength="20" placeholder="Например: K7QM-4XPA" style="text-transform:uppercase;letter-spacing:.08em"><span class="small muted">Код выдаёт администратор сайта</span></div>' : ''}
          ${mode === 'register' && firstUser ? '<p class="small muted">Вы первый пользователь — станете администратором: будете загружать тесты и приглашать учеников.</p>' : ''}
          <div class="form-error hidden" id="authErr"></div>
          <button class="btn primary lg block" type="submit">${mode === 'login' ? 'Войти' : 'Зарегистрироваться'}</button>
        </form>
        <p class="muted small mt" style="text-align:center">
          ${mode === 'login' ? 'Нет аккаунта? <a href="#" id="switchAuth">Зарегистрируйтесь</a>' : 'Уже есть аккаунт? <a href="#" id="switchAuth">Войдите</a>'}
        </p>
      </div>
    </section>
  </div>`;
  $('#switchAuth').addEventListener('click', (e) => { e.preventDefault(); renderAuth(mode === 'login' ? 'register' : 'login'); });
  $('#authForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
    const err = $('#authErr');
    err.classList.add('hidden');
    const data = { email: $('#email').value.trim(), password: $('#password').value };
    if (mode === 'register') data.name = $('#name').value.trim();
    if (mode === 'register' && $('#invite')) data.invite = $('#invite').value.trim();
    setBusy(btn, true);
    try {
      const r = await api.post(`/api/auth/${mode}`, data, { silent401: true });
      state.user = r.user;
      layout();
      route();
      toast(mode === 'login' ? `С возвращением, ${r.user.name}!` : `Добро пожаловать в Adelio, ${r.user.name}! 🎉`, 'success');
    } catch (ex) {
      err.textContent = ex.message;
      err.classList.remove('hidden');
      setBusy(btn, false);
    }
  });
}

export function sessionExpired() {
  if (!state.user) return;
  state.user = null;
  toast('Сессия завершена. Войдите снова.', 'warn');
  renderAuth();
}

async function boot() {
  setUnauthorizedHandler(sessionExpired);
  try {
    const r = await api.get('/api/auth/me');
    state.user = r.user;
  } catch (e) {
    $('#root').innerHTML = `<div class="loader"><div class="card empty"><div class="big">🔌</div><h3>Сервер недоступен</h3><p>${esc(e.message)}</p><button class="btn primary" onclick="location.reload()">Повторить</button></div></div>`;
    return;
  }
  if (!state.user) return renderAuth();
  layout();
  route();
}

window.addEventListener('hashchange', route);
window.addEventListener('unhandledrejection', (e) => {
  if (e.reason?.status === 401) return;
  if (e.reason?.message) toastError(e.reason);
});
boot();
