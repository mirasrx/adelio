// Результат теста и подробный разбор
import { api } from '../api.js';
import { state, navigate } from '../app.js';
import { esc, LETTERS, fmtDate, fmtDuration, fmtPct, modeChip, ring, setBusy, toastError, subjectChip } from '../ui.js';
import { resultComment } from '../funny.js';
import { toggleFlag } from './qshared.js';
import { imagesHTML, optionImageHTML, rich } from '../images.js';

const GRADE_COLORS = { 5: ['var(--success-50)', 'var(--success)'], 4: ['var(--primary-50)', 'var(--primary)'], 3: ['var(--warning-50)', 'var(--warning)'], 2: ['var(--danger-50)', 'var(--danger)'] };
const STATUS = { correct: ['green', '✓ Правильно'], wrong: ['red', '✗ Неправильно'], skipped: ['', '— Без ответа'] };

export async function render({ el, params }) {
  const id = +params[0];
  const { result: r, review } = await api.get(`/api/attempts/${id}/result`);
  const g = r.grade || { mark: 2, label: '—' };
  const [bg, fg] = GRADE_COLORS[g.mark];
  const [emoji, joke] = resultComment(r.score ?? 0);
  const wrongTotal = r.wrong_count + r.skipped_count;
  let filter = wrongTotal ? 'problems' : 'all';

  el.innerHTML = `
    <div class="print-only" style="margin-bottom:12px"><h2>Adelio — результат тестирования</h2><p>${esc(state.user.name)} · ${fmtDate(r.finished_at)}</p></div>
    <div class="page-head no-print">
      <div><h1>Результат теста</h1><p>${esc(r.title)}</p></div>
      <div class="row wrap"><a class="btn" href="#/history">← Все результаты</a><button class="btn" id="pdf">📄 Экспорт в PDF</button></div>
    </div>
    <div class="card pad-lg">
      <div class="result-top">
        ${ring(r.score, { label: fmtPct(r.score), sub: 'правильных' })}
        <div class="stack">
          <div class="row wrap"><span class="grade-badge" style="background:${bg};color:${fg}">Оценка: ${g.mark} · ${esc(g.label)}</span>${modeChip(r.mode)}</div>
          ${state.user.settings.funny_comments !== false ? `<p style="font-size:17px"><span style="font-size:22px">${emoji}</span> ${esc(joke)}</p>` : ''}
          <p class="muted small">${esc(r.title)} · завершён ${fmtDate(r.finished_at)}</p>
          <div class="row wrap no-print">
            ${wrongTotal ? '<button class="btn grad" data-retry="learn">🔁 Повторить ошибки (обучение)</button><button class="btn" data-retry="exam">🎓 Ошибки как экзамен</button>' : ''}
            <button class="btn" id="again">↺ Пройти заново</button>
          </div>
        </div>
      </div>
    </div>
    <div class="grid cols-5 mt">
      <div class="card stat"><span class="label">Всего вопросов</span><span class="value">${r.total}</span></div>
      <div class="card stat green"><span class="label">Правильных</span><span class="value" style="color:var(--success)">${r.correct_count}</span></div>
      <div class="card stat red"><span class="label">Неправильных</span><span class="value" style="color:var(--danger)">${r.wrong_count}</span></div>
      <div class="card stat"><span class="label">Без ответа</span><span class="value">${r.skipped_count}</span></div>
      <div class="card stat violet"><span class="label">Время прохождения</span><span class="value" style="font-size:22px">${fmtDuration(r.elapsed_sec)}</span>${r.time_limit_sec ? `<span class="hint">лимит ${fmtDuration(r.time_limit_sec)}</span>` : ''}</div>
    </div>
    <div class="row between wrap mt" style="margin-bottom:12px">
      <h2>Подробный разбор</h2>
      <div class="seg no-print" id="rf">
        <button data-f="all">Все <span class="n">${review.length}</span></button>
        <button data-f="problems">Ошибки и пропуски <span class="n">${wrongTotal}</span></button>
        <button data-f="correct">Правильные <span class="n">${r.correct_count}</span></button>
      </div>
    </div>
    <div id="review"></div>`;

  function drawReview() {
    el.querySelectorAll('#rf button').forEach((b) => b.classList.toggle('active', b.dataset.f === filter));
    const list = review.filter((x) => filter === 'all' || (filter === 'correct' ? x.status === 'correct' : x.status !== 'correct'));
    el.querySelector('#review').innerHTML = list.length ? list.map((x) => {
      const [chip, label] = STATUS[x.status];
      const oimgs = x.option_images || [];
      const optLabel = (i) => `${LETTERS[i]}) ${x.options[i] || (oimgs[i] ? '[рисунок]' : '')}`.trim();
      const chosenTxt = x.chosen.length ? x.chosen.map(optLabel).join('; ') : 'нет ответа';
      const correctTxt = x.correct.map(optLabel).join('; ');
      return `<div class="card review-item ${x.status}" data-q="${x.qid}">
        <div class="row between" style="align-items:flex-start">
          <div class="row wrap"><b class="muted">№${x.n}</b><span class="chip ${chip}">${label}</span>${subjectChip(x.subject_name)}</div>
          <div class="row no-print" style="gap:0">
            <button class="icon-btn ${x.is_favorite ? 'on' : ''}" data-act="fav" title="Избранное">${x.is_favorite ? '★' : '☆'}</button>
            <button class="icon-btn ${x.is_bookmarked ? 'on bm' : ''}" data-act="bm" title="Закладка">🔖</button>
          </div>
        </div>
        ${x.text ? `<div class="q-text mt-sm" style="font-weight:600;white-space:pre-wrap">${rich(x.text)}</div>` : ''}
        ${imagesHTML(x.images, 'sm')}
        <ul class="q-opts">${x.options.map((o, i) => {
          const ok = x.correct.includes(i), ch = x.chosen.includes(i);
          return `<li class="${ok ? 'ok' : ch ? 'bad' : ''}"><span class="l">${LETTERS[i]}</span><span class="grow">${optionImageHTML(oimgs[i])}${rich(o)}</span>${ok ? '<span>✓ верный</span>' : ''}${ch ? `<span>${ok ? ' · ваш ответ' : '✗ ваш ответ'}</span>` : ''}</li>`;
        }).join('')}</ul>
        <div class="small mt-sm"><span class="muted">Ваш ответ:</span> ${rich(chosenTxt)}<br><span class="muted">Правильный ответ:</span> <b>${rich(correctTxt)}</b></div>
        ${x.explanation ? `<p class="small muted mt-sm">💡 ${rich(x.explanation)}</p>` : ''}
      </div>`;
    }).join('') : '<div class="card empty"><div class="big">🎉</div><p>Здесь пусто — ни одной ошибки!</p></div>';
  }

  el.querySelector('#rf').addEventListener('click', (e) => {
    const b = e.target.closest('[data-f]');
    if (b) { filter = b.dataset.f; drawReview(); }
  });
  el.querySelector('#review').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const x = review.find((y) => y.qid === +b.closest('[data-q]').dataset.q);
    await toggleFlag(x, b.dataset.act === 'fav' ? 'is_favorite' : 'is_bookmarked');
    drawReview();
  });
  el.querySelector('#pdf').addEventListener('click', () => {
    const prev = filter;
    filter = 'all';
    drawReview();
    const title = document.title;
    document.title = `Adelio — ${r.title} — ${fmtPct(r.score)}`;
    setTimeout(() => {
      window.print();
      document.title = title;
      filter = prev;
      drawReview();
    }, 50);
  });
  el.querySelectorAll('[data-retry]').forEach((b) => b.addEventListener('click', async () => {
    setBusy(b, true, 'Создаю тест…');
    try {
      const n = await api.post(`/api/attempts/${id}/retry`, { mode: b.dataset.retry, only_wrong: true });
      navigate(`#/run/${n.id}`);
    } catch (e) { toastError(e); setBusy(b, false); }
  }));
  el.querySelector('#again').addEventListener('click', async (e) => {
    const b = e.currentTarget;
    setBusy(b, true, 'Создаю тест…');
    try {
      const n = await api.post(`/api/attempts/${id}/retry`, { mode: r.mode === 'mistakes' ? 'learn' : r.mode, only_wrong: false });
      navigate(`#/run/${n.id}`);
    } catch (err) { toastError(err); setBusy(b, false); }
  });
  drawReview();
}
