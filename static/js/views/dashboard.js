// Главная панель (личный кабинет)
import { api } from '../api.js';
import { state, navigate } from '../app.js';
import { esc, fmtDate, fmtDuration, fmtPct, modeChip, pl, ring, scorePill, confirmDialog, toastError } from '../ui.js';

function greeting() {
  const h = new Date().getHours();
  if (h < 5) return 'Доброй ночи';
  if (h < 12) return 'Доброе утро';
  if (h < 18) return 'Добрый день';
  return 'Добрый вечер';
}

export async function render({ el }) {
  const data = await api.get('/api/stats/overview');
  const t = data.totals;
  const todayRaw = new Date().toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' });
  const today = todayRaw.charAt(0).toUpperCase() + todayRaw.slice(1);

  if (!t.questions && !state.user.can_edit) {
    el.innerHTML = `
      <div class="card hero pad-lg">
        <h1>${greeting()}, ${esc(state.user.name)}! 👋</h1>
        <p>Тестов пока нет — администратор сайта ещё не загрузил вопросы. Загляните чуть позже.</p>
      </div>`;
    return;
  }
  if (!t.questions) {
    el.innerHTML = `
      <div class="card hero pad-lg">
        <h1>${greeting()}, ${esc(state.user.name)}! 👋</h1>
        <p>Давайте начнём подготовку. Для этого нужна база вопросов.</p>
      </div>
      <div class="grid cols-3 mt">
        <div class="card stack"><div class="stat"><div class="ico-bubble">1</div></div><h3>Загрузите вопросы</h3>
          <p class="muted small">Excel, CSV, Word или PDF — система сама распознает вопросы, варианты и правильные ответы.</p>
          <a class="btn primary" href="#/import">📥 Загрузить файл</a></div>
        <div class="card stack"><div class="stat violet"><div class="ico-bubble">2</div></div><h3>Или добавьте вручную</h3>
          <p class="muted small">Создайте предмет и добавьте вопросы прямо в интерфейсе.</p>
          <a class="btn" href="#/questions?new=1">✏️ Добавить вопрос</a></div>
        <div class="card stack"><div class="stat green"><div class="ico-bubble">3</div></div><h3>Тренируйтесь</h3>
          <p class="muted small">Обучение, экзамен с таймером и работа над ошибками — со статистикой прогресса.</p>
          <a class="btn" href="#/settings">💾 Восстановить из бэкапа</a></div>
      </div>`;
    return;
  }

  el.innerHTML = `
    <div class="card hero pad-lg">
      <div class="row between wrap" style="gap:18px;position:relative;z-index:1">
        <div>
          <p style="margin:0 0 4px;opacity:.75">${esc(today)}</p>
          <h1>${greeting()}, ${esc(state.user.name)}! 👋</h1>
          <p>${t.mistakes ? `У вас ${pl(t.mistakes, 'вопрос', 'вопроса', 'вопросов')} в работе над ошибками. Самое время их добить!` : 'Ошибок нет — отличный момент проверить себя на экзамене.'}</p>
        </div>
        <div class="row wrap">
          <a class="btn white lg" href="#/test?mode=exam">🎓 Начать экзамен</a>
          <a class="btn ghost-white lg" href="#/test?mode=learn">📘 Обучение</a>
          ${t.mistakes ? '<a class="btn ghost-white lg" href="#/test?mode=mistakes">🔁 Ошибки</a>' : ''}
        </div>
      </div>
    </div>

    <div class="grid cols-5 mt">
      <a class="card stat" href="#/questions"><span class="label"><span class="ico-bubble">🗂️</span>Вопросов в базе</span><span class="value">${t.questions}</span><span class="hint">${pl(data.subjects.length, 'предмет', 'предмета', 'предметов')}</span></a>
      <a class="card stat violet" href="#/history"><span class="label"><span class="ico-bubble">🧾</span>Пройдено тестов</span><span class="value">${t.tests}</span><span class="hint">${fmtDuration(t.time_spent_sec)} в тестах</span></a>
      <a class="card stat green" href="#/analytics"><span class="label"><span class="ico-bubble">🎯</span>Средний результат</span><span class="value">${fmtPct(t.avg_score)}</span><span class="hint">точность ответов: ${fmtPct(t.accuracy)}</span></a>
      <a class="card stat red" href="#/test?mode=mistakes"><span class="label"><span class="ico-bubble">❌</span>Вопросы с ошибками</span><span class="value">${t.mistakes}</span><span class="hint">в работе над ошибками</span></a>
      <div class="card stat amber"><span class="label"><span class="ico-bubble">🔥</span>Серия дней</span><span class="value">${t.streak_days}</span><span class="hint">${t.streak_days ? 'не прерывайте серию!' : 'начните сегодня'}</span></div>
    </div>

    <div class="grid main-side mt">
      <div class="stack lg">
        ${data.unfinished.length ? `
        <div class="card">
          <div class="card-head"><h3>⏸️ Незавершённые тесты</h3></div>
          ${data.unfinished.map((a) => `
            <div class="list-item">
              <div class="grow"><b>${esc(a.title)}</b><div class="muted small">${modeChip(a.mode)} · отвечено ${a.answered} из ${a.total} · начат ${fmtDate(a.started_at)}</div>
                <div class="progress thin mt-sm"><span style="width:${a.total ? (100 * a.answered) / a.total : 0}%"></span></div></div>
              <a class="btn primary sm" href="#/run/${a.id}">Продолжить</a>
              <button class="icon-btn" data-del="${a.id}" title="Удалить">🗑️</button>
            </div>`).join('')}
        </div>` : ''}
        <div class="card">
          <div class="card-head"><h3>🕑 Последние результаты</h3><a href="#/history" class="small">Все результаты →</a></div>
          ${data.recent.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Тест</th><th>Дата</th><th>Ответы</th><th>Время</th><th>Результат</th></tr></thead><tbody>
            ${data.recent.map((a) => `<tr class="click" data-href="#/result/${a.id}">
              <td><b>${esc(a.title)}</b><div class="small">${modeChip(a.mode)}</div></td>
              <td class="nowrap muted">${fmtDate(a.finished_at)}</td>
              <td class="nowrap">${a.correct_count}/${a.total}</td>
              <td class="nowrap muted">${fmtDuration(a.elapsed_sec)}</td>
              <td>${scorePill(a.score)}</td></tr>`).join('')}
          </tbody></table></div>` : '<div class="empty"><div class="big">📝</div><p>Вы ещё не прошли ни одного теста.</p><a class="btn primary" href="#/test">Пройти первый тест</a></div>'}
        </div>
      </div>
      <div class="card" style="text-align:center">
        <div class="card-head"><h3>📊 Прогресс подготовки</h3></div>
        <div style="display:grid;place-items:center">${ring(t.progress, { label: fmtPct(t.progress), sub: 'освоено' })}</div>
        <div class="stack mt" style="text-align:left;gap:10px">
          <div class="row between small"><span class="muted">Освоено (последний ответ верный)</span><b>${t.mastered} / ${t.questions}</b></div>
          <div class="row between small"><span class="muted">Охват (хотя бы раз отвечено)</span><b>${fmtPct(t.coverage)}</b></div>
          <div class="progress"><span style="width:${t.coverage}%"></span></div>
          <div class="row between small"><span class="muted">Всего ответов</span><b>${t.answers_total}</b></div>
          <div class="row between small"><span class="muted">Избранное / закладки</span><b>${t.favorites} / ${t.bookmarks}</b></div>
        </div>
      </div>
    </div>

    <div class="card mt">
      <div class="card-head"><h3>📚 Предметы</h3><a href="#/subjects" class="small">Управление предметами →</a></div>
      <div class="grid cols-3">
        ${data.subjects.map((s) => `
          <div class="card subject-card" style="--c:${esc(s.color)};box-shadow:none">
            <div class="row between"><span class="title">${esc(s.name)}</span>${s.mistakes_count ? `<span class="chip red">${s.mistakes_count} ош.</span>` : ''}</div>
            <div class="meta"><span>🗂️ ${s.question_count} вопр.</span><span>🎯 ${fmtPct(s.accuracy)}</span></div>
            <div><div class="row between small"><span class="muted">Освоено</span><b>${fmtPct(s.progress)}</b></div><div class="progress mt-sm"><span style="width:${s.progress}%;background:${esc(s.color)}"></span></div></div>
            <div class="row"><a class="btn sm" href="#/test?mode=learn&subject=${s.id}">📘 Учить</a><a class="btn sm" href="#/test?mode=exam&subject=${s.id}">🎓 Экзамен</a></div>
          </div>`).join('')}
      </div>
    </div>`;

  el.querySelectorAll('tr[data-href]').forEach((tr) => tr.addEventListener('click', () => navigate(tr.dataset.href)));
  el.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
    if (!(await confirmDialog('Удалить незавершённый тест? Ответы в нём будут потеряны.', { danger: true, ok: 'Удалить' }))) return;
    try { await api.del(`/api/attempts/${b.dataset.del}`); render({ el }); } catch (e) { toastError(e); }
  }));
}
