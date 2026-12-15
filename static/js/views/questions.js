// Банк вопросов: поиск, фильтры, редактирование, массовые действия
import { api, qs } from '../api.js';
import { refreshBadges, state as app } from '../app.js';
import { esc, LETTERS, debounce, confirmDialog, modal, toast, toastError, pl, subjectChip } from '../ui.js';
import { questionEditor, editNote, toggleFlag } from './qshared.js';
import { imagesHTML, optionImageHTML, rich } from '../images.js';

const FILTERS = [
  ['', 'Все вопросы'], ['favorites', '⭐ Избранные'], ['bookmarks', '🔖 Закладки'], ['mistakes', '❌ В работе над ошибками'],
  ['hard', '⚠️ Были ошибки'], ['notes', '📝 С заметками'], ['unanswered', '🆕 Ещё без ответов'],
];

export async function render({ el, query }) {
  const st = {
    q: query.q || '', subject_id: query.subject_id || '', filter: query.filter || '', sort: query.sort || 'new',
    page: 1, per_page: 20, selected: new Set(), items: [], total: 0,
  };
  let { subjects } = await api.get('/api/subjects');
  const admin = !!app.user.can_edit;  // общие тесты меняют администратор и редакторы

  el.innerHTML = `
    <div class="page-head">
      <div><h1>Банк вопросов</h1><p>${admin ? 'Все вопросы сайта: поиск, редактирование, избранное, заметки.' : 'Все тесты сайта. Избранное, закладки и заметки — личные, их видите только вы.'}</p></div>
      ${admin ? '<div class="row wrap"><a class="btn" href="#/import">📥 Загрузить файл</a><button class="btn primary" id="addQ">＋ Добавить вопрос</button></div>' : ''}
    </div>
    <div class="toolbar">
      <label class="input-icon"><input class="input" id="search" placeholder="Поиск по тексту вопроса, вариантам, заметкам…" value="${esc(st.q)}"></label>
      <select class="select" id="fSubject"><option value="">Все предметы</option>${subjects.map((s) => `<option value="${s.id}" ${String(s.id) === st.subject_id ? 'selected' : ''}>${esc(s.name)} (${s.question_count})</option>`).join('')}</select>
      <select class="select" id="fFilter">${FILTERS.map(([v, l]) => `<option value="${v}" ${v === st.filter ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <select class="select" id="fSort">
        <option value="new">Сначала новые</option><option value="old">Сначала старые</option>
        <option value="wrong">Больше ошибок</option><option value="alpha">По алфавиту</option>
      </select>
    </div>
    <div id="bulk"></div>
    <div class="row between small muted" style="margin-bottom:10px"><label class="row" style="gap:8px;cursor:pointer"><input type="checkbox" class="checkbox" id="selAll"> Выбрать все на странице</label><span id="count"></span></div>
    <div id="list"></div>
    <div class="pager" id="pager"></div>`;
  el.querySelector('#fSort').value = st.sort;

  const list = el.querySelector('#list');

  async function load() {
    list.innerHTML = '<div class="loader"><div class="spinner"></div></div>';
    try {
      const r = await api.get('/api/questions' + qs({ q: st.q, subject_id: st.subject_id, filter: st.filter, sort: st.sort, page: st.page, per_page: st.per_page }));
      st.items = r.items;
      st.total = r.total;
      draw();
    } catch (e) {
      list.innerHTML = `<div class="card empty"><p>${esc(e.message)}</p></div>`;
    }
  }

  function draw() {
    el.querySelector('#count').textContent = `Найдено: ${pl(st.total, 'вопрос', 'вопроса', 'вопросов')}`;
    if (!st.items.length) {
      list.innerHTML = `<div class="card empty"><div class="big">🔎</div><h3>${st.q || st.filter || st.subject_id ? 'Ничего не найдено' : 'Вопросов пока нет'}</h3>
        <p>${st.q || st.filter || st.subject_id ? 'Попробуйте изменить условия поиска.' : (admin ? 'Загрузите файл с тестами или добавьте вопрос вручную.' : 'Администратор ещё не загрузил тесты.')}</p></div>`;
    } else {
      list.innerHTML = st.items.map((q) => `
        <div class="card q-card" data-id="${q.id}">
          <input type="checkbox" class="checkbox" data-sel="${q.id}" ${st.selected.has(q.id) ? 'checked' : ''} style="margin-top:3px">
          <div class="q-body">
            ${q.text ? `<div class="q-text">${rich(q.text)}</div>` : ''}
            ${imagesHTML(q.images, 'sm')}
            <ul class="q-opts">${q.options.map((o, i) => `<li class="${q.correct.includes(i) ? 'ok' : ''}"><span class="l">${LETTERS[i]}</span><span>${optionImageHTML((q.option_images || [])[i])}${rich(o)}${q.correct.includes(i) ? ' ✓' : ''}</span></li>`).join('')}</ul>
            ${q.explanation ? `<p class="small muted mt-sm">💡 ${rich(q.explanation)}</p>` : ''}
            ${q.note ? `<div class="q-note">📝 ${esc(q.note)}</div>` : ''}
            <div class="q-meta">
              ${subjectChip(q.subject_name, q.subject_color)}
              ${q.stats.times_answered ? `<span class="chip">ответов: ${q.stats.times_answered}</span>` : '<span class="chip">ещё не отвечали</span>'}
              ${q.stats.times_wrong ? `<span class="chip red">ошибок: ${q.stats.times_wrong}</span>` : ''}
              ${q.stats.in_mistakes ? '<span class="chip amber">в работе над ошибками</span>' : ''}
              ${q.correct.length > 1 ? '<span class="chip violet">несколько ответов</span>' : ''}
            </div>
          </div>
          <div class="q-actions">
            <button class="icon-btn ${q.is_favorite ? 'on' : ''}" data-act="fav" title="Избранное">${q.is_favorite ? '★' : '☆'}</button>
            <button class="icon-btn ${q.is_bookmarked ? 'on bm' : ''}" data-act="bm" title="Закладка (сложный вопрос)">🔖</button>
            <button class="icon-btn" data-act="note" title="Заметка">📝</button>
            ${admin ? `<button class="icon-btn" data-act="edit" title="Редактировать">✏️</button>
            <button class="icon-btn" data-act="del" title="Удалить">🗑️</button>` : ''}
          </div>
        </div>`).join('');
    }
    drawBulk();
    drawPager();
  }

  function drawBulk() {
    const box = el.querySelector('#bulk');
    if (!st.selected.size) { box.innerHTML = ''; return; }
    box.innerHTML = `<div class="bulkbar"><b>Выбрано: ${st.selected.size}</b><span class="grow"></span>
      <button class="btn sm" data-bulk="test">✍️ Тест по выбранным</button>
      <button class="btn sm" data-bulk="favorite">⭐ В избранное</button>
      ${admin ? '<button class="btn sm" data-bulk="move">📂 Переместить</button>' : ''}
      <button class="btn sm" data-bulk="reset_stats">♻️ Сбросить статистику</button>
      ${admin ? '<button class="btn sm" data-bulk="delete">🗑️ Удалить</button>' : ''}
      <button class="btn sm" data-bulk="clear">✕</button></div>`;
  }

  function drawPager() {
    const pages = Math.ceil(st.total / st.per_page);
    const box = el.querySelector('#pager');
    if (pages <= 1) { box.innerHTML = ''; return; }
    const btn = (p, label = p) => `<button class="btn sm ${p === st.page ? 'primary' : ''}" data-page="${p}" ${p < 1 || p > pages ? 'disabled' : ''}>${label}</button>`;
    let html = btn(st.page - 1, '←');
    const set = new Set([1, pages, st.page - 1, st.page, st.page + 1].filter((p) => p >= 1 && p <= pages));
    let prev = 0;
    [...set].sort((a, b) => a - b).forEach((p) => { if (p - prev > 1) html += '<span class="muted">…</span>'; html += btn(p); prev = p; });
    box.innerHTML = html + btn(st.page + 1, '→');
  }

  // события
  el.querySelector('#search').addEventListener('input', debounce((e) => { st.q = e.target.value.trim(); st.page = 1; load(); }, 300));
  el.querySelector('#fSubject').addEventListener('change', (e) => { st.subject_id = e.target.value; st.page = 1; load(); });
  el.querySelector('#fFilter').addEventListener('change', (e) => { st.filter = e.target.value; st.page = 1; load(); });
  el.querySelector('#fSort').addEventListener('change', (e) => { st.sort = e.target.value; st.page = 1; load(); });
  el.querySelector('#pager').addEventListener('click', (e) => {
    const b = e.target.closest('[data-page]');
    if (b && !b.disabled) { st.page = +b.dataset.page; load(); window.scrollTo({ top: 0, behavior: 'smooth' }); }
  });
  el.querySelector('#selAll').addEventListener('change', (e) => {
    st.items.forEach((q) => (e.target.checked ? st.selected.add(q.id) : st.selected.delete(q.id)));
    draw();
  });
  el.querySelector('#addQ')?.addEventListener('click', async () => {
    const r = await questionEditor({ subjects, subjectId: st.subject_id });
    if (r) { toast('Вопрос добавлен', 'success'); subjects = (await api.get('/api/subjects')).subjects; load(); }
  });

  list.addEventListener('change', (e) => {
    const c = e.target.closest('[data-sel]');
    if (!c) return;
    const id = +c.dataset.sel;
    c.checked ? st.selected.add(id) : st.selected.delete(id);
    drawBulk();
  });
  list.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const id = +b.closest('[data-id]').dataset.id;
    const q = st.items.find((x) => x.id === id);
    const act = b.dataset.act;
    if (act === 'fav') { await toggleFlag(q, 'is_favorite'); draw(); }
    if (act === 'bm') { await toggleFlag(q, 'is_bookmarked'); draw(); }
    if (act === 'note') { if ((await editNote(q)) !== null) draw(); }
    if (act === 'edit') { if (await questionEditor({ question: q, subjects })) { toast('Сохранено', 'success'); load(); } }
    if (act === 'del') {
      if (!(await confirmDialog('Удалить этот вопрос? Его статистика тоже будет удалена.', { danger: true, ok: 'Удалить' }))) return;
      try { await api.del(`/api/questions/${id}`); st.selected.delete(id); toast('Вопрос удалён', 'success'); load(); refreshBadges(); } catch (err) { toastError(err); }
    }
  });

  el.querySelector('#bulk').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-bulk]');
    if (!b) return;
    const action = b.dataset.bulk;
    const ids = [...st.selected];
    if (action === 'clear') { st.selected.clear(); return draw(); }
    if (action === 'test') {
      const r = await api.post('/api/attempts', { mode: 'learn', question_ids: ids, title: `Обучение · выбранные вопросы (${ids.length})` }).catch(toastError);
      if (r) location.hash = `#/run/${r.id}`;
      return;
    }
    const payload = { action, ids };
    if (action === 'delete' && !(await confirmDialog(`Удалить ${pl(ids.length, 'вопрос', 'вопроса', 'вопросов')}? Действие необратимо.`, { danger: true, ok: 'Удалить' }))) return;
    if (action === 'reset_stats' && !(await confirmDialog('Сбросить статистику ответов для выбранных вопросов? Они также будут убраны из работы над ошибками.', { ok: 'Сбросить' }))) return;
    if (action === 'move') {
      const sid = await modal({
        title: 'Переместить в предмет',
        body: `<select class="select" data-s>${subjects.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select>`,
        foot: '<button class="btn" data-close>Отмена</button><button class="btn primary" data-ok>Переместить</button>',
        onMount: (m, close) => m.querySelector('[data-ok]').addEventListener('click', () => close(m.querySelector('[data-s]').value)),
      });
      if (!sid) return;
      payload.subject_id = +sid;
    }
    try {
      const r = await api.post('/api/questions/bulk', payload);
      toast(`Готово: ${r.affected}`, 'success');
      if (action === 'delete' || action === 'move') st.selected.clear();
      if (action !== 'favorite') subjects = (await api.get('/api/subjects')).subjects;
      load();
      refreshBadges();
    } catch (err) { toastError(err); }
  });

  await load();
  if (query.new) el.querySelector('#addQ')?.click();
}
