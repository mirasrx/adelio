// Предметы и дисциплины
import { api } from '../api.js';
import { esc, fmtPct, modal, confirmDialog, toast, toastError, PALETTE, pl } from '../ui.js';
import { state as app } from '../app.js';

export async function subjectDialog(subject = null) {
  let color = subject?.color || PALETTE[Math.floor(Math.random() * PALETTE.length)];
  return modal({
    title: subject ? 'Редактировать предмет' : 'Новый предмет',
    body: `<div class="stack">
      <div class="field"><label>Название</label><input class="input" data-name maxlength="120" value="${esc(subject?.name || '')}" placeholder="Например: Информационная безопасность"></div>
      <div class="field"><label>Описание (необязательно)</label><textarea class="textarea" data-desc rows="2" maxlength="500" placeholder="Экзамен, преподаватель, дата…">${esc(subject?.description || '')}</textarea></div>
      <div class="field"><label>Цвет</label><div class="color-dots">${PALETTE.map((c) => `<button type="button" data-color="${c}" style="background:${c}" class="${c === color ? 'on' : ''}" aria-label="${c}"></button>`).join('')}</div></div>
      <div class="form-error hidden" data-err></div>
    </div>`,
    foot: '<button class="btn" data-close>Отмена</button><button class="btn primary" data-ok>Сохранить</button>',
    onMount: (m, close) => {
      m.querySelectorAll('[data-color]').forEach((b) => b.addEventListener('click', () => {
        color = b.dataset.color;
        m.querySelectorAll('[data-color]').forEach((x) => x.classList.toggle('on', x === b));
      }));
      const save = async () => {
        const payload = { name: m.querySelector('[data-name]').value.trim(), description: m.querySelector('[data-desc]').value.trim(), color };
        const err = m.querySelector('[data-err]');
        try {
          if (subject) await api.put(`/api/subjects/${subject.id}`, payload);
          else payload.id = (await api.post('/api/subjects', payload)).id;
          close(payload);
        } catch (e) {
          err.textContent = e.message;
          err.classList.remove('hidden');
        }
      };
      m.querySelector('[data-ok]').addEventListener('click', save);
      m.querySelector('[data-name]').addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
    },
  });
}

export async function render({ el }) {
  const { subjects } = await api.get('/api/subjects');
  const admin = !!app.user.can_edit;
  el.innerHTML = `
    <div class="page-head">
      <div><h1>Предметы</h1><p>Организуйте вопросы по дисциплинам и следите за прогрессом по каждой.</p></div>
      ${admin ? '<button class="btn primary" id="addSubj">＋ Новый предмет</button>' : ''}
    </div>
    ${subjects.length ? `<div class="grid cols-3">
      ${subjects.map((s) => `
        <div class="card subject-card" style="--c:${esc(s.color)}">
          <div class="row between" style="align-items:flex-start">
            <div class="grow"><div class="title">${esc(s.name)}</div>${s.description ? `<p class="muted small mt-sm">${esc(s.description)}</p>` : ''}</div>
            ${admin ? `<div class="row" style="gap:0">
              <button class="icon-btn" data-edit="${s.id}" title="Редактировать">✏️</button>
              <button class="icon-btn" data-del="${s.id}" title="Удалить">🗑️</button>
            </div>` : ''}
          </div>
          <div class="meta"><span>🗂️ ${pl(s.question_count, 'вопрос', 'вопроса', 'вопросов')}</span><span>🎯 точность ${fmtPct(s.accuracy)}</span>${s.mistakes_count ? `<span style="color:var(--danger)">❌ ${s.mistakes_count} с ошибками</span>` : ''}</div>
          <div><div class="row between small"><span class="muted">Освоено ${s.mastered_count} из ${s.question_count}</span><b>${fmtPct(s.progress)}</b></div>
            <div class="progress mt-sm"><span style="width:${s.progress}%;background:${esc(s.color)}"></span></div></div>
          <div class="row wrap">
            <a class="btn sm" href="#/questions?subject_id=${s.id}">🗂️ Вопросы</a>
            <a class="btn sm" href="#/test?mode=learn&subject=${s.id}">📘 Учить</a>
            <a class="btn sm" href="#/test?mode=exam&subject=${s.id}">🎓 Экзамен</a>
            ${admin ? `<a class="btn sm ghost" href="#/import?subject=${s.id}">📥</a>` : ''}
          </div>
        </div>`).join('')}
    </div>` : `<div class="card empty"><div class="big">📚</div><h3>Предметов пока нет</h3>${admin ? `<p>Создайте предмет вручную или загрузите файл с вопросами — предмет создастся автоматически.</p>
      <div class="row" style="justify-content:center"><button class="btn primary" id="addSubj2">＋ Создать предмет</button><a class="btn" href="#/import">📥 Загрузить файл</a></div>` : '<p>Администратор ещё не загрузил тесты.</p>'}</div>`}`;

  const add = async () => { if (await subjectDialog()) { toast('Предмет создан', 'success'); render({ el }); } };
  el.querySelector('#addSubj')?.addEventListener('click', add);
  el.querySelector('#addSubj2')?.addEventListener('click', add);
  el.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', async () => {
    const s = subjects.find((x) => x.id === +b.dataset.edit);
    if (await subjectDialog(s)) { toast('Сохранено', 'success'); render({ el }); }
  }));
  el.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
    const s = subjects.find((x) => x.id === +b.dataset.del);
    const ok = await confirmDialog(
      `Удалить предмет «${s.name}»?\n\nВместе с ним будут удалены ${pl(s.question_count, 'вопрос', 'вопроса', 'вопросов')} и их статистика. Рекомендуем сначала сделать резервную копию (Настройки → Бэкап).`,
      { danger: true, ok: 'Удалить навсегда', title: 'Удаление предмета' },
    );
    if (!ok) return;
    try { await api.del(`/api/subjects/${s.id}`); toast('Предмет удалён', 'success'); render({ el }); } catch (e) { toastError(e); }
  }));
}
