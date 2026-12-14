// Загрузка вопросов: файл/текст -> распознавание -> предпросмотр с правкой -> сохранение
import { api } from '../api.js';
import { refreshBadges } from '../app.js';
import { esc, LETTERS, setBusy, toast, toastError, pl, confirmDialog } from '../ui.js';
import { optionsEditorHTML, alignImages } from './qshared.js';
import { imagesEditorHTML, pickImages, clipboardImages, uploadFiles, hasInline, rich } from '../images.js';

const PAGE = 40;
const ACCEPT = '.xlsx,.xlsm,.csv,.tsv,.docx,.pdf,.txt';

const HELP = `
<details class="help card mt">
  <summary>❓ Как оформить файл, чтобы всё распозналось</summary>
  <div class="grid cols-2">
    <div>
      <h3>Word / PDF / текст</h3>
      <pre class="example">Вопрос: Что такое информационная безопасность?
A) Защита информации от несанкционированного доступа.
B) Увеличение скорости интернета.
C) Создание веб-сайтов.
D) Установка операционной системы.
Правильный ответ: A</pre>
      <p class="small muted mt-sm">Также понимаются: нумерация «1.» / «1)», варианты «а)», «Б.», «1)», ответ «Ответ: B, C» (несколько),
      отметка «*» или «+» перед верным вариантом, «(правильный)» после него, <b>жирный шрифт</b> в Word,
      формат «+/-» и формат <code>&lt;question&gt;…&lt;variant&gt;…</code> (первый вариант — верный).</p>
    </div>
    <div>
      <h3>Excel / CSV</h3>
      <pre class="example">Вопрос | Вариант A | Вариант B | Вариант C | Вариант D | Правильный ответ | Предмет
Что такое…? | Защита… | Скорость… | Сайты… | ОС… | A | Информатика</pre>
      <p class="small muted mt-sm">Первая строка — заголовки (можно без них: тогда первый столбец — вопрос, последний — ответ).
      Ответ — буквой (A, B…), номером (1, 2…) или текстом варианта. Столбцы «Предмет» и «Пояснение» необязательны.
      Если в книге несколько листов, название листа станет предметом.</p>
      <p class="small mt"><b>Шаблоны:</b>
        <a href="/static/samples/sample.xlsx" download>Excel</a> ·
        <a href="/static/samples/sample.csv" download>CSV</a> ·
        <a href="/static/samples/sample.docx" download>Word</a> ·
        <a href="/static/samples/sample.pdf" download>PDF</a></p>
    </div>
  </div>
</details>`;

export async function render({ el, query }) {
  const { subjects } = await api.get('/api/subjects');
  const st = { items: [], filter: 'all', page: 1, source: '', fileSubjects: [], subjectId: query.subject || '' };

  function uploadStep() {
    el.innerHTML = `
      <div class="page-head"><div><h1>Загрузка вопросов</h1><p>Загрузите тест из файла или вставьте текст — система распознает вопросы, варианты и правильные ответы.</p></div></div>
      <div class="seg" id="tabs" style="margin-bottom:14px"><button class="active" data-tab="file">📄 Файл</button><button data-tab="text">📋 Вставить текст</button></div>
      <div id="tabFile">
        <label class="dropzone" id="drop">
          <input type="file" id="file" accept="${ACCEPT}" hidden>
          <div class="big">📥</div>
          <h3>Перетащите файл сюда или нажмите, чтобы выбрать</h3>
          <p class="muted">Максимальный размер — 25 МБ</p>
          <div class="formats"><span class="chip green">Excel .xlsx</span><span class="chip primary">CSV</span><span class="chip violet">Word .docx</span><span class="chip red">PDF</span><span class="chip">TXT</span></div>
        </label>
        <div id="uploadState" class="mt"></div>
      </div>
      <div id="tabText" class="hidden">
        <div class="card">
          <textarea class="textarea" id="pasted" rows="14" placeholder="Вопрос: Что такое информационная безопасность?&#10;A) Защита информации от несанкционированного доступа.&#10;B) Увеличение скорости интернета.&#10;C) Создание веб-сайтов.&#10;D) Установка операционной системы.&#10;Правильный ответ: A"></textarea>
          <div class="row mt" style="justify-content:flex-end"><button class="btn primary" id="parseText">Распознать текст</button></div>
        </div>
      </div>
      ${HELP}`;

    el.querySelector('#tabs').addEventListener('click', (e) => {
      const b = e.target.closest('[data-tab]');
      if (!b) return;
      el.querySelectorAll('#tabs button').forEach((x) => x.classList.toggle('active', x === b));
      el.querySelector('#tabFile').classList.toggle('hidden', b.dataset.tab !== 'file');
      el.querySelector('#tabText').classList.toggle('hidden', b.dataset.tab !== 'text');
    });
    const drop = el.querySelector('#drop');
    const input = el.querySelector('#file');
    input.addEventListener('change', () => input.files[0] && handleFile(input.files[0]));
    ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('drag'); }));
    ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('drag'); }));
    drop.addEventListener('drop', (e) => { const f = e.dataTransfer.files[0]; if (f) handleFile(f); });
    el.querySelector('#parseText').addEventListener('click', async (e) => {
      const text = el.querySelector('#pasted').value;
      if (!text.trim()) return toast('Вставьте текст с вопросами', 'warn');
      setBusy(e.target, true, 'Распознаю…');
      try { showPreview(await api.post('/api/import/parse', { text })); } catch (err) { toastError(err); setBusy(e.target, false); }
    });
  }

  async function handleFile(file) {
    const box = el.querySelector('#uploadState');
    const ext = file.name.split('.').pop().toLowerCase();
    if (!ACCEPT.split(',').includes('.' + ext)) {
      box.innerHTML = `<div class="form-error">Формат «.${esc(ext)}» не поддерживается. Допустимы: Excel (.xlsx), CSV, Word (.docx), PDF, TXT.${ext === 'doc' || ext === 'xls' ? '\nСтарые форматы .doc/.xls пересохраните в .docx/.xlsx.' : ''}</div>`;
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      box.innerHTML = '<div class="form-error">Файл больше 25 МБ. Разделите его на части.</div>';
      return;
    }
    box.innerHTML = `<div class="card row"><div class="spinner sm"></div><span>Распознаю «${esc(file.name)}»…</span></div>`;
    const fd = new FormData();
    fd.append('file', file);
    try {
      const r = await api.upload('/api/import/parse', fd);
      showPreview(r, file.name.replace(/\.[^.]+$/, ''));
    } catch (e) {
      box.innerHTML = `<div class="form-error">⚠️ ${esc(e.message)}</div>`;
      el.querySelector('#file').value = '';
    }
  }

  // ------------------------------------------------------------ предпросмотр
  function problemsOf(it) {
    const p = [];
    const imgs = it.option_images || [];
    if (!it.text.trim() && !(it.images || []).length) p.push('Пустой текст вопроса');
    if (it.options.filter((o, i) => o.trim() || imgs[i]).length < 2) p.push('Нужно минимум два варианта ответа');
    if (!it.correct.length) p.push('Укажите правильный ответ — нажмите на букву нужного варианта');
    return p;
  }

  function status(it) {
    if (it.excluded) return 'excluded';
    if (problemsOf(it).length) return 'bad';
    if (it.duplicate) return 'dup';
    if (it.warnings.length) return 'warn';
    return 'ok';
  }

  function showPreview(r, suggestedName = '') {
    st.items = r.items.map((it, i) => ({ ...it, images: it.images || [], option_images: alignImages(it.option_images, it.options.length), n: i + 1, excluded: !!it.duplicate }));
    st.source = r.source;
    st.fileSubjects = r.file_subjects || [];
    st.format = r.format;
    st.page = 1;
    st.filter = st.items.some((it) => status(it) === 'bad') ? 'bad' : 'all';
    const preselect = st.subjectId && subjects.some((s) => String(s.id) === String(st.subjectId));
    el.innerHTML = `
      <div class="page-head">
        <div><h1>Предпросмотр импорта</h1><p>${esc(r.format)} · ${esc(r.source)} — проверьте распознанные вопросы и исправьте ошибки перед сохранением.</p>${(r.notes || []).map((n) => `<p class="small">🖼️ ${esc(n)}</p>`).join('')}</div>
        <button class="btn" id="restart">← Загрузить другой файл</button>
      </div>
      <div class="grid cols-4" id="sum"></div>
      <div class="card mt">
        <div class="grid cols-2">
          <div class="field"><label>Сохранить в предмет</label>
            <select class="select" id="subj">
              <option value="__new">＋ Новый предмет…</option>
              ${subjects.map((s) => `<option value="${s.id}" ${preselect && String(s.id) === String(st.subjectId) ? 'selected' : ''}>${esc(s.name)} (${s.question_count})</option>`).join('')}
            </select></div>
          <div class="field" id="newSubjBox"><label>Название нового предмета</label><input class="input" id="newSubj" maxlength="120" value="${esc(st.fileSubjects.length === 1 ? st.fileSubjects[0] : suggestedName)}" placeholder="Например: Информатика"></div>
        </div>
        ${st.fileSubjects.length ? `<label class="switch mt"><input type="checkbox" id="useFileSubj" checked><span class="track"></span>Распределить по предметам из файла (${st.fileSubjects.map(esc).join(', ')}) — остальные в выбранный</label>` : ''}
      </div>
      <div class="row between wrap mt" style="margin-bottom:12px">
        <div class="seg" id="ftabs"></div>
        <div class="row wrap"><button class="btn sm" id="inclAll">Включить все</button><button class="btn sm" id="exclDup">Исключить дубликаты</button></div>
      </div>
      <div id="items"></div>
      <div class="pager" id="pager"></div>
      <div class="sticky-actions"><span class="grow muted small" id="saveInfo" style="align-self:center"></span><button class="btn" id="cancel">Отмена</button><button class="btn primary lg" id="save">💾 Сохранить вопросы</button></div>`;
    if (!preselect) el.querySelector('#subj').value = '__new';
    const subjSel = el.querySelector('#subj');
    const toggleNew = () => el.querySelector('#newSubjBox').classList.toggle('hidden', subjSel.value !== '__new');
    subjSel.addEventListener('change', toggleNew);
    toggleNew();
    el.querySelector('#restart').addEventListener('click', uploadStep);
    el.querySelector('#cancel').addEventListener('click', async () => {
      if (await confirmDialog('Отменить импорт? Распознанные вопросы не будут сохранены.', { ok: 'Да, отменить' })) uploadStep();
    });
    el.querySelector('#inclAll').addEventListener('click', () => { st.items.forEach((it) => (it.excluded = false)); drawAll(); });
    el.querySelector('#exclDup').addEventListener('click', () => { st.items.forEach((it) => { if (it.duplicate) it.excluded = true; }); drawAll(); });
    el.querySelector('#ftabs').addEventListener('click', (e) => {
      const b = e.target.closest('[data-f]');
      if (b) { st.filter = b.dataset.f; st.page = 1; drawAll(); }
    });
    el.querySelector('#pager').addEventListener('click', (e) => {
      const b = e.target.closest('[data-page]');
      if (b) { st.page = +b.dataset.page; drawItems(); el.querySelector('#ftabs').scrollIntoView({ behavior: 'smooth' }); }
    });
    bindItems();
    el.querySelector('#save').addEventListener('click', save);
    drawAll();
  }

  function counts() {
    const c = { all: st.items.length, ok: 0, bad: 0, warn: 0, dup: 0, excluded: 0 };
    st.items.forEach((it) => { c[status(it)]++; if (it.duplicate) c.dupAny = (c.dupAny || 0) + 1; });
    return c;
  }

  function filtered() {
    const f = st.filter;
    if (f === 'all') return st.items;
    if (f === 'dup') return st.items.filter((it) => it.duplicate);
    return st.items.filter((it) => status(it) === f);
  }

  function drawAll() {
    const c = counts();
    const toSave = st.items.filter((it) => !it.excluded).length;
    el.querySelector('#sum').innerHTML = `
      <div class="card stat"><span class="label">Распознано вопросов</span><span class="value">${c.all}</span></div>
      <div class="card stat green"><span class="label">Готово к сохранению</span><span class="value">${c.ok + c.warn}</span></div>
      <div class="card stat red"><span class="label">Требуют исправления</span><span class="value">${c.bad}</span><span class="hint">нет ответа или вариантов</span></div>
      <div class="card stat amber"><span class="label">Дубликаты</span><span class="value">${c.dupAny || 0}</span><span class="hint">исключены по умолчанию</span></div>`;
    const tabs = [['all', 'Все', c.all], ['bad', '❗ Требуют исправления', c.bad], ['warn', '⚠️ С предупреждениями', c.warn], ['dup', '♊ Дубликаты', c.dupAny || 0], ['excluded', 'Исключённые', c.excluded]];
    el.querySelector('#ftabs').innerHTML = tabs.map(([k, l, n]) => `<button data-f="${k}" class="${st.filter === k ? 'active' : ''}">${l}<span class="n">${n}</span></button>`).join('');
    el.querySelector('#saveInfo').textContent = `Будет сохранено: ${pl(toSave, 'вопрос', 'вопроса', 'вопросов')}${c.bad ? ` · исправьте ${c.bad}` : ''}`;
    drawItems();
  }

  function itemHTML(it) {
    const s = status(it);
    const problems = [];
    if (!it.excluded) {
      problems.push(...problemsOf(it));
    }
    const warns = it.warnings.filter((w) => !/Не указан правильный|Меньше двух|Пустой текст/.test(w));
    return `<div class="card imp-item ${s}" data-n="${it.n}">
      <div class="row between" style="align-items:flex-start;margin-bottom:10px">
        <div class="row wrap"><b class="muted">№${it.n}</b>
          ${s === 'ok' ? '<span class="chip green">✓ готово</span>' : ''}
          ${s === 'bad' ? '<span class="chip red">нужно исправить</span>' : ''}
          ${it.duplicate ? `<span class="chip amber">♊ ${esc(it.duplicate)}</span>` : ''}
          ${it.subject ? `<span class="chip">📂 ${esc(it.subject)}</span>` : ''}
        </div>
        <label class="switch small"><input type="checkbox" data-incl ${it.excluded ? '' : 'checked'}><span class="track"></span>${it.excluded ? 'исключён' : 'включён'}</label>
      </div>
      <textarea class="textarea ${!it.text.trim() && !it.images.length && !it.excluded ? 'invalid' : ''}" rows="${Math.min(6, Math.max(2, Math.ceil(it.text.length / 90)))}" data-text placeholder="Текст вопроса">${esc(it.text)}</textarea>
      ${hasInline(it.text) ? `<div class="rich-preview">${rich(it.text)}</div>` : ''}
      <div class="mt-sm">${imagesEditorHTML(it.images)}</div>
      <div class="mt-sm" data-opts>${optionsEditorHTML(it.options, it.correct, '', it.option_images)}</div>
      <div class="row mt-sm"><button type="button" class="btn sm ghost" data-addopt>＋ вариант</button>${it.explanation ? `<span class="small muted">💡 ${rich(it.explanation)}</span>` : ''}</div>
      ${problems.length || warns.length ? `<ul class="warn-list">${problems.map((p) => `<li class="bad">❗ ${esc(p)}</li>`).join('')}${warns.map((w) => `<li>⚠️ ${esc(w)}</li>`).join('')}</ul>` : ''}
    </div>`;
  }

  function drawItems() {
    const list = filtered();
    const pages = Math.max(1, Math.ceil(list.length / PAGE));
    st.page = Math.min(st.page, pages);
    const slice = list.slice((st.page - 1) * PAGE, st.page * PAGE);
    el.querySelector('#items').innerHTML = slice.length ? slice.map(itemHTML).join('') : '<div class="card empty"><div class="big">✨</div><p>В этой категории вопросов нет.</p></div>';
    el.querySelector('#pager').innerHTML = pages > 1
      ? Array.from({ length: pages }, (_, i) => `<button class="btn sm ${i + 1 === st.page ? 'primary' : ''}" data-page="${i + 1}">${i + 1}</button>`).join('')
      : '';
  }

  function redrawItem(it) {
    const card = el.querySelector(`[data-n="${it.n}"]`);
    if (card) card.outerHTML = itemHTML(it);
    const c = counts();
    el.querySelector('#saveInfo').textContent = `Будет сохранено: ${pl(st.items.filter((x) => !x.excluded).length, 'вопрос', 'вопроса', 'вопросов')}${c.bad ? ` · исправьте ${c.bad}` : ''}`;
  }

  function bindItems() {
    const box = el.querySelector('#items');
    const itemOf = (node) => st.items[+node.closest('[data-n]').dataset.n - 1];
    box.addEventListener('input', (e) => {
      const it = itemOf(e.target);
      if (e.target.matches('[data-text]')) { it.text = e.target.value; e.target.classList.toggle('invalid', !it.text.trim() && !it.images.length); }
      if (e.target.matches('[data-opt]')) it.options[+e.target.dataset.opt] = e.target.value;
    });
    box.addEventListener('change', (e) => {
      if (e.target.matches('[data-incl]')) {
        const it = itemOf(e.target);
        it.excluded = !e.target.checked;
        drawAll();
      }
      if (e.target.matches('[data-text], [data-opt]')) {
        const it = itemOf(e.target);
        const was = e.target.closest('.imp-item').className;
        const tmp = document.createElement('div');
        tmp.innerHTML = itemHTML(it);
        if (tmp.firstElementChild.className !== was) redrawItem(it);
      }
    });
    box.addEventListener('paste', async (e) => {
      const files = clipboardImages(e);
      if (!files.length || !e.target.closest('[data-n]')) return;
      e.preventDefault();
      const it = itemOf(e.target);
      const ids = await uploadFiles(files);
      if (!ids.length) return;
      if (e.target.matches('[data-opt]')) it.option_images[+e.target.dataset.opt] = ids[0];
      else it.images.push(...ids.filter((id) => !it.images.includes(id)));
      redrawItem(it);
    });
    box.addEventListener('click', async (e) => {
      const t = e.target.closest('[data-toggle], [data-remove], [data-addopt], [data-img-add], [data-img-del], [data-oimg-add], [data-oimg-del]');
      if (!t) return;
      const it = itemOf(t);
      it.option_images = alignImages(it.option_images, it.options.length);
      if (t.dataset.imgAdd !== undefined) {
        const ids = await pickImages({ multiple: true });
        it.images.push(...ids.filter((id) => !it.images.includes(id)));
      } else if (t.dataset.imgDel !== undefined) {
        it.images.splice(+t.dataset.imgDel, 1);
      } else if (t.dataset.oimgAdd !== undefined) {
        const [id] = await pickImages();
        if (!id) return;
        it.option_images[+t.dataset.oimgAdd] = id;
      } else if (t.dataset.oimgDel !== undefined) {
        it.option_images[+t.dataset.oimgDel] = null;
      } else if (t.dataset.toggle !== undefined) {
        const i = +t.dataset.toggle;
        it.correct = it.correct.includes(i) ? it.correct.filter((x) => x !== i) : [...it.correct, i].sort((a, b) => a - b);
      } else if (t.dataset.remove !== undefined) {
        const i = +t.dataset.remove;
        it.options.splice(i, 1);
        it.option_images.splice(i, 1);
        it.correct = it.correct.filter((x) => x !== i).map((x) => (x > i ? x - 1 : x));
      } else {
        if (it.options.length >= 12) return toast('Максимум 12 вариантов', 'warn');
        it.options.push('');
        it.option_images.push(null);
      }
      redrawItem(it);
    });
  }

  async function save(e) {
    const btn = e.currentTarget;
    const included = st.items.filter((it) => !it.excluded);
    if (!included.length) return toast('Нет вопросов для сохранения — все исключены.', 'warn');
    const bad = included.filter((it) => status(it) === 'bad');
    if (bad.length) {
      st.filter = 'bad';
      st.page = 1;
      drawAll();
      el.querySelector('#ftabs').scrollIntoView({ behavior: 'smooth' });
      return toast(`Исправьте ${pl(bad.length, 'вопрос', 'вопроса', 'вопросов')}: укажите правильный ответ или исключите их из импорта.`, 'error', 6000);
    }
    const subjSel = el.querySelector('#subj').value;
    const payload = {
      items: included.map((it) => {
        // удаляем пустые варианты с пересчётом индексов
        const map = [];
        const options = [];
        const optionImages = [];
        it.options.forEach((o, i) => {
          const img = it.option_images[i] || null;
          if (o.trim() || img) { map[i] = options.length; options.push(o.trim()); optionImages.push(img); }
        });
        return {
          text: it.text.trim(), images: it.images, options, option_images: optionImages.some(Boolean) ? optionImages : [],
          correct: it.correct.filter((i) => map[i] !== undefined).map((i) => map[i]), explanation: it.explanation, subject: it.subject,
        };
      }),
      use_file_subjects: !!el.querySelector('#useFileSubj')?.checked,
    };
    if (subjSel === '__new') {
      payload.subject_name = el.querySelector('#newSubj').value.trim();
      if (!payload.subject_name) { el.querySelector('#newSubj').classList.add('invalid'); el.querySelector('#newSubj').focus(); return toast('Введите название предмета', 'warn'); }
    } else payload.subject_id = +subjSel;
    setBusy(btn, true, 'Сохраняю…');
    try {
      const r = await api.post('/api/import/commit', payload);
      refreshBadges();
      el.innerHTML = `<div class="card empty fade-in" style="padding:56px 20px">
        <div class="big">🎉</div><h2>Импорт завершён!</h2>
        <p class="mt-sm">Добавлено: <b>${pl(r.added, 'вопрос', 'вопроса', 'вопросов')}</b>${r.skipped ? ` · пропущено дубликатов: <b>${r.skipped}</b>` : ''}</p>
        <div class="row wrap" style="justify-content:center;margin-top:20px">
          <a class="btn primary" href="#/test?mode=learn&subject=${r.subject_id}">📘 Начать обучение</a>
          <a class="btn" href="#/test?mode=exam&subject=${r.subject_id}">🎓 Пройти экзамен</a>
          <a class="btn" href="#/questions?subject_id=${r.subject_id}">🗂️ К вопросам</a>
          <button class="btn ghost" id="more">📥 Загрузить ещё</button>
        </div></div>`;
      el.querySelector('#more').addEventListener('click', () => render({ el, query: {} }));
    } catch (err) {
      toastError(err);
      setBusy(btn, false);
    }
  }

  uploadStep();
  void LETTERS;
}
