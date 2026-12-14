// Статистика и аналитика
import { api } from '../api.js';
import { esc, fmtDuration, fmtPct, pl, MODE } from '../ui.js';
import { lineChart, barChart, donut, hbars } from '../charts.js';
import { plain } from '../images.js';

const shortDate = (iso) => new Date(iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });

export async function render({ el, query }) {
  const days = +query.days || 30;
  const d = await api.get(`/api/stats/analytics?days=${days}`);
  const t = d.totals;
  const labels = d.daily.map((x) => shortDate(x.date));
  const hasActivity = d.daily.some((x) => x.answers || x.tests);

  const qTable = (rows, empty) => rows.length ? `<div class="table-wrap"><table class="table">
    <thead><tr><th>Вопрос</th><th>Ответов</th><th>Ошибок</th><th>% ошибок</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td><div style="max-width:520px">${r.text ? esc(plain(r.text, 140)) : '🖼️ Вопрос-рисунок'}</div>
      <div class="small muted">${esc(r.subject_name)}${r.in_mistakes ? ' · <span style="color:var(--danger)">в работе над ошибками</span>' : ''}</div></td>
      <td>${r.times_answered}</td><td><b style="color:var(--danger)">${r.times_wrong}</b></td><td>${fmtPct(r.error_rate)}</td></tr>`).join('')}</tbody></table></div>`
    : `<div class="empty" style="padding:24px"><p>${empty}</p></div>`;

  el.innerHTML = `
    <div class="page-head">
      <div><h1>Аналитика</h1><p>Динамика подготовки, слабые места и самые сложные вопросы.</p></div>
      <div class="seg" id="period">${[7, 30, 90, 365].map((n) => `<button data-d="${n}" class="${n === days ? 'active' : ''}">${n === 365 ? 'Год' : `${n} дней`}</button>`).join('')}</div>
    </div>
    <div class="grid cols-5">
      <div class="card stat"><span class="label">Пройдено тестов</span><span class="value">${t.tests}</span><span class="hint">${fmtDuration(t.time_spent_sec)} всего</span></div>
      <div class="card stat green"><span class="label">Средний результат</span><span class="value">${fmtPct(t.avg_score)}</span></div>
      <div class="card stat violet"><span class="label">Точность ответов</span><span class="value">${fmtPct(t.accuracy)}</span><span class="hint">${pl(t.answers_total, 'ответ', 'ответа', 'ответов')}</span></div>
      <div class="card stat red"><span class="label">В работе над ошибками</span><span class="value">${t.mistakes}</span></div>
      <div class="card stat amber"><span class="label">Освоено вопросов</span><span class="value">${fmtPct(t.progress)}</span><span class="hint">${t.mastered} из ${t.questions}</span></div>
    </div>

    ${!hasActivity && !t.tests ? '<div class="card empty mt"><div class="big">📈</div><h3>Данных пока мало</h3><p>Пройдите несколько тестов — здесь появятся графики вашего прогресса.</p><a class="btn primary" href="#/test">Начать тест</a></div>' : ''}

    <div class="grid charts mt">
      <div class="card"><div class="card-head"><h3>🎯 Процент правильных ответов по дням</h3></div>
        ${lineChart({ labels, tipLabels: d.daily.map((x) => x.date), series: [{ name: 'Точность', color: '#4f46e5', values: d.daily.map((x) => x.accuracy) }, { name: 'Средний балл тестов', color: '#a78bfa', values: d.daily.map((x) => x.avg_score) }], maxY: 100, fmtY: (v) => `${Math.round(v)}%`, area: true })}
      </div>
      <div class="card"><div class="card-head"><h3>📊 Активность по дням</h3></div>
        ${barChart({ labels, tipLabels: d.daily.map((x) => x.date), series: [{ name: 'Ответов на вопросы', color: '#818cf8', values: d.daily.map((x) => x.answers) }] })}
        <p class="small muted">Тестов за период: <b>${d.daily.reduce((a, x) => a + x.tests, 0)}</b> · ответов: <b>${d.daily.reduce((a, x) => a + x.answers, 0)}</b></p>
      </div>
      <div class="card"><div class="card-head"><h3>🚀 Общая динамика подготовки</h3><span class="small muted">освоено разных вопросов (накопительно)</span></div>
        ${lineChart({ labels, tipLabels: d.daily.map((x) => x.date), series: [{ name: 'Освоено', color: '#7c3aed', values: d.daily.map((x) => x.learned_total) }], area: true })}
      </div>
      <div class="card"><div class="card-head"><h3>🧩 Состояние базы вопросов</h3></div>
        ${donut([
          { label: 'Освоено (последний ответ верный)', value: t.mastered, color: '#16a34a' },
          { label: 'В работе над ошибками', value: t.mistakes, color: '#dc2626' },
          { label: 'Отвечали, но не освоено', value: Math.max(0, t.answered - t.mastered - t.mistakes), color: '#f59e0b' },
          { label: 'Ещё без ответов', value: Math.max(0, t.questions - t.answered), color: '#cbd5e1' },
        ], { center: String(t.questions), sub: 'вопросов' })}
      </div>
      <div class="card"><div class="card-head"><h3>📚 Процент правильных ответов по предметам</h3></div>
        ${hbars(d.subjects.map((s) => ({ name: `${s.name} (${s.answers})`, value: s.accuracy, color: s.color })))}
      </div>
      <div class="card"><div class="card-head"><h3>🧾 Последние результаты тестов</h3></div>
        ${d.scores.length ? barChart({
          labels: d.scores.map((s) => shortDate(s.date)),
          tipLabels: d.scores.map((s) => `${s.title}`),
          series: [{ name: 'Результат', color: '#4f46e5', values: d.scores.map((s) => s.score), fmt: (v) => `${v}%` }],
          maxY: 100, fmtY: (v) => `${Math.round(v)}%`,
        }) : '<p class="muted small">Пока нет завершённых тестов.</p>'}
        <div class="row wrap mt-sm small">${d.modes.map((m) => `<span class="chip">${MODE[m.mode]?.icon || ''} ${esc(MODE[m.mode]?.label || m.mode)}: ${m.tests} · ср. ${fmtPct(m.avg_score)}</span>`).join('')}</div>
      </div>
    </div>

    <div class="card mt"><div class="card-head"><h3>🔥 Самые сложные вопросы</h3><span class="small muted">наибольший процент ошибок (минимум 2 ответа)</span></div>
      ${qTable(d.hardest, 'Пока недостаточно данных — нужно хотя бы по 2 ответа на вопрос.')}</div>
    <div class="card mt"><div class="card-head"><h3>❌ Вопросы с наибольшим количеством ошибок</h3><a class="btn sm" href="#/test?mode=mistakes">🔁 Работа над ошибками</a></div>
      ${qTable(d.most_wrong, 'Ошибок пока нет. Так держать! 🎉')}</div>`;

  el.querySelector('#period').addEventListener('click', (e) => {
    const b = e.target.closest('[data-d]');
    if (b) location.hash = `#/analytics?days=${b.dataset.d}`;
  });
}
