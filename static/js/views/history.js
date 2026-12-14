// История тестирования
import { api } from '../api.js';
import { navigate } from '../app.js';
import { esc, fmtDate, fmtDuration, modeChip, scorePill, confirmDialog, toast, toastError } from '../ui.js';

export async function render({ el }) {
  const { items } = await api.get('/api/attempts?limit=500');
  let mode = '';
  el.innerHTML = `
    <div class="page-head"><div><h1>Результаты</h1><p>История всех пройденных и незавершённых тестов.</p></div>
      <a class="btn primary" href="#/test">✍️ Новый тест</a></div>
    <div class="seg" id="mf" style="margin-bottom:14px">
      <button data-m="" class="active">Все</button><button data-m="learn">📘 Обучение</button><button data-m="exam">🎓 Экзамен</button><button data-m="mistakes">🔁 Ошибки</button><button data-m="in_progress">⏸️ Незавершённые</button>
    </div>
    <div class="card" id="tbl"></div>`;

  function draw() {
    const list = items.filter((a) => !mode || (mode === 'in_progress' ? a.status === 'in_progress' : a.mode === mode));
    el.querySelector('#tbl').innerHTML = list.length ? `<div class="table-wrap"><table class="table">
      <thead><tr><th>Тест</th><th>Дата</th><th>Правильно</th><th>Ошибки</th><th>Время</th><th>Результат</th><th></th></tr></thead>
      <tbody>${list.map((a) => `<tr class="click" data-href="${a.status === 'finished' ? `#/result/${a.id}` : `#/run/${a.id}`}">
        <td><b>${esc(a.title)}</b><div class="small">${modeChip(a.mode)}${a.status === 'in_progress' ? ' <span class="chip amber">не завершён</span>' : ''}</div></td>
        <td class="nowrap muted">${fmtDate(a.finished_at || a.started_at)}</td>
        <td class="nowrap">${a.status === 'finished' ? `${a.correct_count} / ${a.total}` : `отвечено ${a.answered} / ${a.total}`}</td>
        <td class="nowrap">${a.status === 'finished' ? `${a.wrong_count}${a.skipped_count ? ` <span class="muted small">+${a.skipped_count} пропущ.</span>` : ''}` : '—'}</td>
        <td class="nowrap muted">${fmtDuration(a.elapsed_sec)}</td>
        <td>${a.status === 'finished' ? scorePill(a.score) : '<span class="btn sm primary">Продолжить</span>'}</td>
        <td><button class="icon-btn" data-del="${a.id}" title="Удалить из истории">🗑️</button></td>
      </tr>`).join('')}</tbody></table></div>`
      : '<div class="empty"><div class="big">🧾</div><h3>Пока пусто</h3><p>Пройдите тест — и результат появится здесь.</p><a class="btn primary" href="#/test">Начать</a></div>';
  }

  el.querySelector('#mf').addEventListener('click', (e) => {
    const b = e.target.closest('[data-m]');
    if (!b) return;
    mode = b.dataset.m;
    el.querySelectorAll('#mf button').forEach((x) => x.classList.toggle('active', x === b));
    draw();
  });
  el.querySelector('#tbl').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-del]');
    if (del) {
      e.stopPropagation();
      if (!(await confirmDialog('Удалить этот тест из истории? Его ответы исчезнут из графиков аналитики (история ошибок по вопросам сохранится).', { danger: true, ok: 'Удалить' }))) return;
      try {
        await api.del(`/api/attempts/${del.dataset.del}`);
        items.splice(items.findIndex((a) => a.id === +del.dataset.del), 1);
        toast('Удалено', 'success');
        draw();
      } catch (err) { toastError(err); }
      return;
    }
    const tr = e.target.closest('tr[data-href]');
    if (tr) navigate(tr.dataset.href);
  });
  draw();
}
