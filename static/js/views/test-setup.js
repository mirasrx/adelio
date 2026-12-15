// Настройка и запуск теста
import { api } from '../api.js';
import { state, navigate } from '../app.js';
import { esc, fmtDate, modeChip, pl, setBusy, toastError, confirmDialog } from '../ui.js';

const MODES = {
  learn: {
    emoji: '📘', title: 'Обучение', desc: 'Спокойная тренировка с мгновенной проверкой.',
    points: ['Вопросы по одному', 'Сразу видно правильный ответ', 'Можно ответить заново'],
  },
  exam: {
    emoji: '🎓', title: 'Экзамен', desc: 'Как на настоящем экзамене.',
    points: ['Случайный порядок, перемешанные ответы', 'Таймер и навигация по вопросам', 'Результат — только в конце'],
  },
  mistakes: {
    emoji: '🔁', title: 'Работа над ошибками', desc: 'Только вопросы, где вы ошибались.',
    points: ['Повторение до запоминания', 'Счётчик ошибок по вопросу', 'Вопрос уходит после N верных ответов подряд'],
  },
};

const SOURCES = [
  ['all', 'Все вопросы'], ['unanswered', '🆕 Ещё без ответов'], ['hard', '⚠️ Где были ошибки'],
  ['favorites', '⭐ Избранные'], ['bookmarks', '🔖 С закладками'],
];

export async function render({ el, query }) {
  const [{ subjects }, unfinished] = await Promise.all([api.get('/api/subjects'), api.get('/api/attempts?status=in_progress&limit=10')]);
  const s = state.user.settings;
  const st = {
    mode: MODES[query.mode] ? query.mode : 'learn',
    subjects: new Set(query.subject ? [+query.subject] : []),
    source: 'all',
    count: query.mode === 'exam' ? s.exam_count : 0,
    minutes: s.exam_minutes,
    shuffleOptions: s.shuffle_options,
    shuffleQuestions: false,
  };
  const total = subjects.reduce((a, x) => a + x.question_count, 0);
  const mistakesTotal = subjects.reduce((a, x) => a + x.mistakes_count, 0);

  if (!total) {
    el.innerHTML = `<div class="page-head"><div><h1>Тестирование</h1></div></div>
      <div class="card empty"><div class="big">📭</div><h3>В базе пока нет вопросов</h3>${state.user.can_edit ? `<p>Сначала загрузите тесты или добавьте вопросы вручную.</p>
      <div class="row" style="justify-content:center"><a class="btn primary" href="#/import">📥 Загрузить вопросы</a><a class="btn" href="#/questions?new=1">✏️ Добавить вручную</a></div>` : '<p>Администратор сайта ещё не загрузил тесты.</p>'}</div>`;
    return;
  }

  el.innerHTML = `
    <div class="page-head"><div><h1>Тестирование</h1><p>Выберите режим, предметы и параметры — и вперёд!</p></div></div>
    ${unfinished.items.length ? `<div class="card" style="margin-bottom:18px;border-color:var(--primary-100);background:var(--primary-50)">
      <div class="card-head"><h3>⏸️ У вас есть незавершённые тесты</h3></div>
      ${unfinished.items.map((a) => `<div class="list-item"><div class="grow"><b>${esc(a.title)}</b><div class="small muted">${modeChip(a.mode)} · ${a.answered}/${a.total} · ${fmtDate(a.started_at)}</div></div>
        <a class="btn primary sm" href="#/run/${a.id}">Продолжить</a><button class="icon-btn" data-del="${a.id}" title="Удалить">🗑️</button></div>`).join('')}
    </div>` : ''}
    <div class="grid cols-3" id="modes">
      ${Object.entries(MODES).map(([k, m]) => `<div class="card mode-card" data-mode="${k}" tabindex="0" role="button">
        <div class="row between"><span class="emoji">${m.emoji}</span>${k === 'mistakes' ? `<span class="chip ${mistakesTotal ? 'red' : 'green'}">${mistakesTotal ? pl(mistakesTotal, 'вопрос', 'вопроса', 'вопросов') : 'ошибок нет'}</span>` : ''}</div>
        <h3>${m.title}</h3><p class="muted small">${m.desc}</p>
        <ul>${m.points.map((p) => `<li>${p}</li>`).join('')}</ul>
      </div>`).join('')}
    </div>
    <div class="grid main-side mt">
      <div class="card stack lg">
        <div class="field"><label>Предметы <span class="muted" style="font-weight:400">— ничего не выбрано = все предметы</span></label>
          <div class="row wrap" id="subjChips">
            ${subjects.map((x) => `<button type="button" class="chip toggle" data-sid="${x.id}"><span class="dot" style="background:${esc(x.color)}"></span>${esc(x.name)} <span style="opacity:.7">${st.mode === 'mistakes' ? x.mistakes_count : x.question_count}</span></button>`).join('')}
          </div></div>
        <div class="field" id="sourceBox"><label>Какие вопросы</label>
          <select class="select" id="source">${SOURCES.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></div>
        <div class="field"><label>Количество вопросов</label>
          <div class="row wrap"><input class="input" type="number" min="0" max="5000" id="count" style="width:120px" placeholder="все">
          <div class="quick">${[10, 20, 30, 50, 100].map((n) => `<button type="button" class="btn sm" data-count="${n}">${n}</button>`).join('')}<button type="button" class="btn sm" data-count="0">Все</button></div></div>
          <span class="small muted" id="countHint"></span></div>
        <div class="field" id="timeBox"><label>Время на экзамен (минут)</label>
          <div class="row wrap"><input class="input" type="number" min="0" max="600" id="minutes" style="width:120px">
          <div class="quick">${[10, 20, 30, 45, 60, 90].map((n) => `<button type="button" class="btn sm" data-min="${n}">${n}</button>`).join('')}<button type="button" class="btn sm" data-min="0">Без лимита</button></div></div></div>
        <div class="stack" style="gap:10px">
          <label class="switch"><input type="checkbox" id="shO"><span class="track"></span>Перемешивать варианты ответов</label>
          <label class="switch" id="shQBox"><input type="checkbox" id="shQ"><span class="track"></span>Перемешивать порядок вопросов</label>
        </div>
      </div>
      <div class="card stack" style="align-self:start">
        <h3 id="sumTitle"></h3>
        <div class="stack small" id="summary" style="gap:8px"></div>
        <button class="btn grad lg block" id="start">🚀 Начать</button>
        <p class="small muted" id="startHint"></p>
      </div>
    </div>`;

  const $ = (q) => el.querySelector(q);

  function avail() {
    const list = st.subjects.size ? subjects.filter((x) => st.subjects.has(x.id)) : subjects;
    return list.reduce((a, x) => a + (st.mode === 'mistakes' ? x.mistakes_count : x.question_count), 0);
  }

  function draw() {
    el.querySelectorAll('[data-mode]').forEach((c) => c.classList.toggle('on', c.dataset.mode === st.mode));
    el.querySelectorAll('[data-sid]').forEach((c) => {
      c.classList.toggle('on', st.subjects.has(+c.dataset.sid));
      const x = subjects.find((y) => y.id === +c.dataset.sid);
      c.lastElementChild.textContent = st.mode === 'mistakes' ? x.mistakes_count : x.question_count;
    });
    $('#sourceBox').classList.toggle('hidden', st.mode === 'mistakes');
    $('#timeBox').classList.toggle('hidden', st.mode !== 'exam');
    $('#shQBox').classList.toggle('hidden', st.mode === 'exam');
    $('#source').value = st.source;
    $('#count').value = st.count || '';
    $('#minutes').value = st.minutes;
    $('#shO').checked = st.shuffleOptions;
    $('#shQ').checked = st.mode === 'exam' ? true : st.shuffleQuestions;
    el.querySelectorAll('[data-count]').forEach((b) => b.classList.toggle('primary', +b.dataset.count === (st.count || 0)));
    el.querySelectorAll('[data-min]').forEach((b) => b.classList.toggle('primary', +b.dataset.min === st.minutes));
    const a = avail();
    const n = st.count ? Math.min(st.count, a) : a;
    $('#countHint').textContent = `Доступно ${pl(a, 'вопрос', 'вопроса', 'вопросов')}${st.source !== 'all' && st.mode !== 'mistakes' ? ' (до применения фильтра)' : ''}`;
    $('#sumTitle').textContent = `${MODES[st.mode].emoji} ${MODES[st.mode].title}`;
    const names = st.subjects.size ? subjects.filter((x) => st.subjects.has(x.id)).map((x) => x.name).join(', ') : 'Все предметы';
    $('#summary').innerHTML = `
      <div class="row between"><span class="muted">Предметы</span><b style="text-align:right">${esc(names)}</b></div>
      <div class="row between"><span class="muted">Вопросов</span><b>${n || '—'}</b></div>
      ${st.mode === 'exam' ? `<div class="row between"><span class="muted">Время</span><b>${st.minutes ? st.minutes + ' мин' : 'без ограничения'}</b></div>` : ''}
      ${st.mode === 'mistakes' ? `<div class="row between"><span class="muted">Убирать после</span><b>${s.mistakes_required_streak} верных подряд</b></div>` : ''}
      <div class="row between"><span class="muted">Порядок</span><b>${st.mode === 'exam' || st.shuffleQuestions ? 'случайный' : 'по порядку'}</b></div>
      <div class="row between"><span class="muted">Варианты</span><b>${st.shuffleOptions ? 'перемешаны' : 'как в базе'}</b></div>`;
    $('#start').disabled = !a;
    $('#startHint').textContent = !a ? (st.mode === 'mistakes' ? 'Ошибок нет — работать не над чем. 🎉' : 'В выбранных предметах нет вопросов.') : '';
  }

  $('#modes').addEventListener('click', (e) => {
    const c = e.target.closest('[data-mode]');
    if (!c) return;
    st.mode = c.dataset.mode;
    if (st.mode === 'exam' && !st.count) st.count = s.exam_count;
    if (st.mode !== 'exam' && st.count === s.exam_count) st.count = 0;
    if (st.mode === 'mistakes') st.shuffleQuestions = true;
    draw();
  });
  $('#modes').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.closest('[data-mode]')?.click(); });
  $('#subjChips').addEventListener('click', (e) => {
    const c = e.target.closest('[data-sid]');
    if (!c) return;
    const id = +c.dataset.sid;
    st.subjects.has(id) ? st.subjects.delete(id) : st.subjects.add(id);
    draw();
  });
  $('#source').addEventListener('change', (e) => { st.source = e.target.value; draw(); });
  $('#count').addEventListener('input', (e) => { st.count = Math.max(0, +e.target.value || 0); draw(); e.target.focus(); });
  $('#minutes').addEventListener('input', (e) => { st.minutes = Math.max(0, Math.min(600, +e.target.value || 0)); draw(); e.target.focus(); });
  el.querySelectorAll('[data-count]').forEach((b) => b.addEventListener('click', () => { st.count = +b.dataset.count; draw(); }));
  el.querySelectorAll('[data-min]').forEach((b) => b.addEventListener('click', () => { st.minutes = +b.dataset.min; draw(); }));
  $('#shO').addEventListener('change', (e) => { st.shuffleOptions = e.target.checked; draw(); });
  $('#shQ').addEventListener('change', (e) => { st.shuffleQuestions = e.target.checked; draw(); });
  el.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
    if (!(await confirmDialog('Удалить незавершённый тест?', { danger: true, ok: 'Удалить' }))) return;
    try { await api.del(`/api/attempts/${b.dataset.del}`); render({ el, query }); } catch (e) { toastError(e); }
  }));
  $('#start').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    setBusy(btn, true, 'Готовлю тест…');
    try {
      const r = await api.post('/api/attempts', {
        mode: st.mode,
        subject_ids: [...st.subjects],
        source: st.source,
        count: st.count,
        time_limit_min: st.minutes,
        shuffle_options: st.shuffleOptions,
        shuffle_questions: st.shuffleQuestions,
      });
      navigate(`#/run/${r.id}`);
    } catch (err) {
      toastError(err);
      setBusy(btn, false);
    }
  });
  draw();
}
