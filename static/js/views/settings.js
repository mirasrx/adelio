// Настройки профиля, параметры тестов, резервное копирование
import { api } from '../api.js';
import { state, refreshBadges } from '../app.js';
import { esc, setBusy, toast, toastError, pl, modal, confirmDialog, fmtDate } from '../ui.js';

export async function render({ el }) {
  const u = state.user;
  const s = u.settings;
  const { subjects } = await api.get('/api/subjects');
  el.innerHTML = `
    <div class="page-head"><div><h1>Настройки</h1><p>Профиль, параметры тестирования и резервное копирование базы вопросов.</p></div></div>
    ${u.is_admin ? `<div class="card stack" id="adminCard" style="margin-bottom:18px">
      <h3>👥 Пользователи сайта</h3>
      <p class="small muted">Все зарегистрированные видят общие тесты и проходят их; результаты, ошибки, избранное и заметки у каждого свои. Загружать и править тесты можете вы и <b>редакторы</b> — назначьте роль в списке ниже. Управлять пользователями можете только вы.</p>
      <label class="switch"><input type="checkbox" id="invReq"><span class="track"></span>Регистрация только по коду приглашения</label>
      <p class="small muted" id="invOff">Сейчас регистрация открыта: любой, кто знает адрес сайта, может создать аккаунт и проходить тесты. Включите код, если на сайт начнут заходить посторонние.</p>
      <div id="invOn" class="stack hidden">
      <div class="row wrap" style="align-items:flex-end;gap:10px">
        <div class="field" style="margin:0"><label>Код приглашения</label>
          <div class="row" style="gap:6px"><input class="input" id="invCode" readonly style="font-family:monospace;font-size:18px;letter-spacing:.12em;max-width:190px;text-align:center">
          <button class="btn" id="invCopy" title="Скопировать">📋</button></div></div>
        <button class="btn" id="invNew">🔄 Новый код</button>
      </div>
      <p class="small muted">Отправьте код тому, кого хотите пригласить: он вводит его при регистрации. Новый код отменяет старый, а уже созданные аккаунты продолжают работать.</p>
      </div>
      <div id="usersBox"><div class="loader"><div class="spinner"></div></div></div>
    </div>` : ''}
    <div class="grid cols-2">
      <div class="card stack">
        <h3>👤 Профиль</h3>
        <div class="field"><label>Имя</label><input class="input" id="name" value="${esc(u.name)}" maxlength="80"></div>
        <div class="field"><label>E-mail</label><input class="input" value="${esc(u.email)}" disabled></div>
        <h3 class="mt">⚙️ Параметры тестирования по умолчанию</h3>
        <div class="grid cols-2">
          <div class="field"><label>Вопросов в экзамене</label><input class="input" type="number" min="1" max="1000" id="exam_count" value="${s.exam_count}"></div>
          <div class="field"><label>Время экзамена (мин)</label><input class="input" type="number" min="1" max="600" id="exam_minutes" value="${s.exam_minutes}"></div>
        </div>
        <div class="field"><label>Убирать вопрос из «Работы над ошибками» после N верных ответов подряд</label>
          <input class="input" type="number" min="1" max="10" id="mistakes_required_streak" value="${s.mistakes_required_streak}" style="max-width:120px"></div>
        <label class="switch"><input type="checkbox" id="shuffle_options" ${s.shuffle_options ? 'checked' : ''}><span class="track"></span>Перемешивать варианты ответов в экзамене</label>
        <label class="switch"><input type="checkbox" id="funny_comments" ${s.funny_comments !== false ? 'checked' : ''}><span class="track"></span>Смешные комментарии во время тестов 😜</label>
        <div><button class="btn primary" id="saveProfile">Сохранить</button></div>
      </div>
      <div class="stack lg">
        <div class="card stack">
          <h3>💾 Резервное копирование</h3>
          <p class="small muted">Полная копия (JSON) включает предметы, вопросы, избранное, закладки, заметки и статистику — из неё можно восстановить всё. Таблицы Excel/CSV удобны для редактирования и повторного импорта.</p>
          <div class="field"><label>Что экспортировать</label>
            <select class="select" id="expSubj"><option value="">Все предметы</option>${subjects.map((x) => `<option value="${x.id}">${esc(x.name)} (${x.question_count})</option>`).join('')}</select></div>
          <div class="row wrap">
            <button class="btn primary" data-exp="json">⬇️ Полная копия (JSON)</button>
            <button class="btn" data-exp="xlsx">⬇️ Excel</button>
            <button class="btn" data-exp="csv">⬇️ CSV</button>
          </div>
          ${u.is_admin ? `<hr style="border:none;border-top:1px solid var(--border);width:100%">
          <div class="field"><label>Восстановить из резервной копии (.json)</label>
            <input type="file" id="restoreFile" accept=".json,application/json" class="input"></div>
          <p class="small muted">Восстановление добавляет недостающие вопросы — существующие не перезаписываются и не дублируются.</p>
          <div><button class="btn" id="restore">♻️ Восстановить</button></div>
          <div id="restoreRes"></div>` : ''}
        </div>
        <div class="card stack">
          <h3>🔒 Смена пароля</h3>
          <div class="field"><label>Текущий пароль</label><input class="input" type="password" id="pwCur" autocomplete="current-password"></div>
          <div class="field"><label>Новый пароль</label><input class="input" type="password" id="pwNew" autocomplete="new-password" placeholder="не менее 6 символов"></div>
          <div><button class="btn" id="savePw">Изменить пароль</button></div>
        </div>
        ${u.is_admin ? '<div class="card small muted">🛡️ Данные хранятся в базе SQLite на сервере; сервер автоматически делает снимки базы каждые 6 часов (последние 10 копий в папке <code>data/backups</code>).</div>' : ''}
      </div>
    </div>`;

  const $ = (q) => el.querySelector(q);
  $('#saveProfile').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    setBusy(btn, true);
    try {
      const r = await api.put('/api/auth/profile', {
        name: $('#name').value.trim(),
        settings: {
          exam_count: +$('#exam_count').value,
          exam_minutes: +$('#exam_minutes').value,
          mistakes_required_streak: +$('#mistakes_required_streak').value,
          shuffle_options: $('#shuffle_options').checked,
          funny_comments: $('#funny_comments').checked,
        },
      });
      state.user = r.user;
      document.querySelector('.sidebar-user .who b').firstChild.textContent = r.user.name;
      toast('Настройки сохранены', 'success');
    } catch (err) { toastError(err); }
    setBusy(btn, false);
  });
  el.querySelectorAll('[data-exp]').forEach((b) => b.addEventListener('click', () => {
    const sid = $('#expSubj').value;
    const a = document.createElement('a');
    a.href = `/api/backup/export?format=${b.dataset.exp}${sid ? `&subject_id=${sid}` : ''}`;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }));
  $('#restore')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const f = $('#restoreFile').files[0];
    if (!f) return toast('Выберите файл резервной копии', 'warn');
    const fd = new FormData();
    fd.append('file', f);
    setBusy(btn, true, 'Восстанавливаю…');
    try {
      const r = await api.upload('/api/backup/restore', fd);
      $('#restoreRes').innerHTML = `<div class="chip green" style="white-space:normal">✓ Добавлено: ${pl(r.added, 'вопрос', 'вопроса', 'вопросов')}; уже было: ${r.skipped}${r.invalid ? `; с ошибками: ${r.invalid}` : ''}</div>`;
      refreshBadges();
    } catch (err) {
      $('#restoreRes').innerHTML = `<div class="form-error">${esc(err.message)}</div>`;
    }
    setBusy(btn, false);
  });
  if (u.is_admin) initAdmin(el);
  $('#savePw').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    setBusy(btn, true);
    try {
      await api.put('/api/auth/password', { current: $('#pwCur').value, new: $('#pwNew').value });
      $('#pwCur').value = '';
      $('#pwNew').value = '';
      toast('Пароль изменён. Другие сессии завершены.', 'success');
    } catch (err) { toastError(err); }
    setBusy(btn, false);
  });
}

// ---------------------------------------------------------------- администрирование
async function initAdmin(el) {
  const $ = (q) => el.querySelector(q);
  const box = $('#usersBox');

  async function load() {
    let r;
    try { r = await api.get('/api/auth/admin'); } catch (err) { box.innerHTML = `<div class="form-error">${esc(err.message)}</div>`; return; }
    $('#invCode').value = r.invite_code;
    $('#invReq').checked = r.invite_required;
    showInvite(r.invite_required);
    const students = r.users.filter((x) => x.role !== 'admin');
    box.innerHTML = students.length ? `<div class="table-wrap"><table class="table">
      <thead><tr><th>Имя</th><th>E-mail</th><th>Роль</th><th>Зарегистрирован</th><th>Тестов</th><th>Активность</th><th></th></tr></thead>
      <tbody>${students.map((x) => `<tr data-uid="${x.id}">
        <td><b>${esc(x.name)}</b></td><td>${esc(x.email)}</td>
        <td><select class="select" data-role style="min-width:130px;padding:6px 30px 6px 10px"><option value="student" ${x.role === 'student' ? 'selected' : ''}>Ученик</option><option value="editor" ${x.role === 'editor' ? 'selected' : ''}>✏️ Редактор</option></select></td>
        <td class="small">${fmtDate(x.created_at)}</td>
        <td>${x.tests}</td><td class="small">${x.last_active ? fmtDate(x.last_active) : '—'}</td>
        <td style="white-space:nowrap"><button class="icon-btn" data-pw title="Задать новый пароль">🔑</button><button class="icon-btn" data-rm title="Удалить пользователя">🗑️</button></td>
      </tr>`).join('')}</tbody></table></div>`
      : '<p class="small muted">Пока никто, кроме вас, не зарегистрировался.</p>';
  }

  function showInvite(on) {
    $('#invOn').classList.toggle('hidden', !on);
    $('#invOff').classList.toggle('hidden', on);
  }
  $('#invReq').addEventListener('change', async (e) => {
    const on = e.target.checked;
    try {
      await api.put('/api/auth/admin/invite-required', { value: on });
      showInvite(on);
      toast(on ? 'Теперь новые пользователи регистрируются только по коду' : 'Регистрация открыта для всех', 'success');
    } catch (err) { e.target.checked = !on; toastError(err); }
  });
  $('#invCopy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('#invCode').value); toast('Код скопирован', 'success'); }
    catch { $('#invCode').select(); document.execCommand('copy'); toast('Код скопирован', 'success'); }
  });
  $('#invNew').addEventListener('click', async () => {
    if (!(await confirmDialog('Создать новый код приглашения? Старый перестанет действовать (уже зарегистрированные пользователи не затронуты).', { ok: 'Создать' }))) return;
    try { $('#invCode').value = (await api.post('/api/auth/admin/invite')).invite_code; toast('Новый код создан', 'success'); } catch (err) { toastError(err); }
  });
  box.addEventListener('change', async (e) => {
    const sel = e.target.closest('[data-role]');
    if (!sel) return;
    const row = sel.closest('[data-uid]');
    const name = row.querySelector('b').textContent;
    try {
      await api.put(`/api/auth/admin/users/${row.dataset.uid}/role`, { role: sel.value });
      toast(sel.value === 'editor' ? `${name} теперь редактор: может загружать и править тесты` : `${name} теперь ученик`, 'success');
    } catch (err) { toastError(err); load(); }
  });
  box.addEventListener('click', async (e) => {
    const row = e.target.closest('[data-uid]');
    if (!row) return;
    const id = row.dataset.uid;
    const name = row.querySelector('b').textContent;
    if (e.target.closest('[data-pw]')) {
      const pw = await modal({
        title: `Новый пароль: ${name}`,
        body: '<div class="stack"><p class="small muted">Если пользователь забыл пароль — задайте новый и сообщите ему. Он сможет сменить его в настройках.</p><input class="input" data-pw type="text" minlength="6" placeholder="не менее 6 символов" autocomplete="off"></div>',
        foot: '<button class="btn" data-close>Отмена</button><button class="btn primary" data-ok>Сохранить</button>',
        onMount: (m, close) => m.querySelector('[data-ok]').addEventListener('click', () => close(m.querySelector('[data-pw]').value)),
      });
      if (!pw) return;
      try { await api.put(`/api/auth/admin/users/${id}/password`, { password: pw }); toast('Пароль изменён', 'success'); } catch (err) { toastError(err); }
    }
    if (e.target.closest('[data-rm]')) {
      if (!(await confirmDialog(`Удалить пользователя «${name}»? Его результаты и статистика будут удалены. Тесты сайта не пострадают.`, { danger: true, ok: 'Удалить' }))) return;
      try { await api.del(`/api/auth/admin/users/${id}`); toast('Пользователь удалён', 'success'); load(); } catch (err) { toastError(err); }
    }
  });
  load();
}
