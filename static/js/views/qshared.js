// Общие компоненты для вопросов: редактор, заметки, избранное
import { api } from '../api.js';
import { esc, LETTERS, modal, promptDialog, toast, toastError } from '../ui.js';
import { clipboardImages, hasInline, imagesEditorHTML, imgUrl, pickImages, rich, uploadFiles } from '../images.js';

/** Рендер редактора вариантов. optionImages — id картинок по вариантам (или null). */
export function optionsEditorHTML(options, correct, prefix = '', optionImages = []) {
  return options.map((o, i) => {
    const img = optionImages[i];
    return `
    <div class="opt-edit" data-opt-row="${i}">
      <button type="button" class="opt-letter ${correct.includes(i) ? 'on' : ''}" data-${prefix}toggle="${i}" title="Отметить как правильный">${LETTERS[i] || i + 1}</button>
      <div class="grow opt-wrap"><input class="input" data-${prefix}opt="${i}" value="${esc(o)}" placeholder="${img ? 'Подпись к рисунку (необязательно)' : `Вариант ответа ${LETTERS[i] || i + 1}`}">${hasInline(o) ? `<div class="rich-preview sm">${rich(o, { zoom: false })}</div>` : ''}</div>
      ${img
        ? `<span class="opt-thumb"><img src="${imgUrl(img)}" alt="" data-zoom="${+img}"><button type="button" class="img-del" data-${prefix}oimg-del="${i}" title="Убрать картинку">✕</button></span>`
        : `<button type="button" class="icon-btn" data-${prefix}oimg-add="${i}" title="Добавить картинку к варианту">🖼️</button>`}
      <button type="button" class="icon-btn" data-${prefix}remove="${i}" title="Удалить вариант" ${options.length <= 2 ? 'disabled' : ''}>✕</button>
    </div>`;
  }).join('');
}

/** Выравнивает массив картинок вариантов по длине вариантов. */
export function alignImages(optionImages, n) {
  const out = (optionImages || []).slice(0, n);
  while (out.length < n) out.push(null);
  return out;
}

export async function questionEditor({ question = null, subjects = [], subjectId = null } = {}) {
  const st = {
    options: question ? [...question.options] : ['', '', '', ''],
    correct: question ? [...question.correct] : [],
    images: question ? [...(question.images || [])] : [],
  };
  st.optionImages = alignImages(question?.option_images, st.options.length);
  const sid = question?.subject_id || subjectId || subjects[0]?.id || '';
  let addedAny = false;
  const res = await modal({
    title: question ? 'Редактирование вопроса' : 'Новый вопрос',
    wide: true,
    body: `<div class="stack">
      <div class="field"><label>Предмет</label>
        <div class="row">
          <select class="select grow" data-subject>
            ${subjects.map((s) => `<option value="${s.id}" ${+s.id === +sid ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}
            <option value="__new">＋ Новый предмет…</option>
          </select>
          <input class="input grow hidden" data-newsubj placeholder="Название нового предмета">
        </div>
      </div>
      <div class="field"><label>Текст вопроса</label><textarea class="textarea" rows="3" data-text placeholder="Например: Что такое информационная безопасность?">${esc(question?.text || '')}</textarea>
        <div class="rich-preview${hasInline(question?.text) ? '' : ' hidden'}" data-text-preview>${rich(question?.text || '')}</div></div>
      <div class="field"><label>Изображения к вопросу <span class="muted" style="font-weight:400">— кнопкой или вставкой скриншота (Ctrl+V)</span></label>
        <div data-imgs></div>
      </div>
      <div class="field"><label>Варианты ответа <span class="muted" style="font-weight:400">— нажмите на букву, чтобы отметить правильный (можно несколько); 🖼️ — картинка вместо или вместе с текстом</span></label>
        <div data-opts></div>
        <div><button type="button" class="btn sm ghost mt-sm" data-add>＋ Добавить вариант</button></div>
      </div>
      <div class="field"><label>Пояснение к ответу (необязательно)</label><textarea class="textarea" rows="2" data-expl placeholder="Почему этот ответ правильный">${esc(question?.explanation || '')}</textarea></div>
      <div class="form-error hidden" data-err></div>
    </div>`,
    foot: `<button class="btn" data-close>Отмена</button>${question ? '' : '<button class="btn" data-ok-more>Сохранить и добавить ещё</button>'}<button class="btn primary" data-ok>Сохранить</button>`,
    onMount: (m, close) => {
      const optsBox = m.querySelector('[data-opts]');
      const sel = m.querySelector('[data-subject]');
      const newSubj = m.querySelector('[data-newsubj]');
      if (!subjects.length) { sel.value = '__new'; newSubj.classList.remove('hidden'); }
      sel.addEventListener('change', () => newSubj.classList.toggle('hidden', sel.value !== '__new'));
      const imgsBox = m.querySelector('[data-imgs]');
      const sync = () => { st.options = [...optsBox.querySelectorAll('[data-opt]')].map((i) => i.value); };
      const drawImgs = () => {
        imgsBox.innerHTML = imagesEditorHTML(st.images);
        imgsBox.querySelector('[data-img-add]').addEventListener('click', async () => {
          const ids = await pickImages({ multiple: true });
          st.images.push(...ids.filter((id) => !st.images.includes(id)));
          drawImgs();
        });
        imgsBox.querySelectorAll('[data-img-del]').forEach((b) => b.addEventListener('click', () => {
          st.images.splice(+b.dataset.imgDel, 1);
          drawImgs();
        }));
      };
      const draw = () => {
        st.optionImages = alignImages(st.optionImages, st.options.length);
        optsBox.innerHTML = optionsEditorHTML(st.options, st.correct, '', st.optionImages);
        optsBox.querySelectorAll('[data-toggle]').forEach((b) => b.addEventListener('click', () => {
          sync();
          const i = +b.dataset.toggle;
          st.correct = st.correct.includes(i) ? st.correct.filter((x) => x !== i) : [...st.correct, i].sort();
          draw();
        }));
        optsBox.querySelectorAll('[data-remove]').forEach((b) => b.addEventListener('click', () => {
          sync();
          const i = +b.dataset.remove;
          st.options.splice(i, 1);
          st.optionImages.splice(i, 1);
          st.correct = st.correct.filter((x) => x !== i).map((x) => (x > i ? x - 1 : x));
          draw();
        }));
        optsBox.querySelectorAll('[data-oimg-add]').forEach((b) => b.addEventListener('click', async () => {
          sync();
          const [id] = await pickImages();
          if (id) { st.optionImages[+b.dataset.oimgAdd] = id; draw(); }
        }));
        optsBox.querySelectorAll('[data-oimg-del]').forEach((b) => b.addEventListener('click', () => {
          sync();
          st.optionImages[+b.dataset.oimgDel] = null;
          draw();
        }));
      };
      draw();
      drawImgs();
      const textArea = m.querySelector('[data-text]');
      const textPreview = m.querySelector('[data-text-preview]');
      textArea.addEventListener('input', () => {
        textPreview.classList.toggle('hidden', !hasInline(textArea.value));
        textPreview.innerHTML = rich(textArea.value);
      });
      // Ctrl+V скриншота: в поле варианта — картинка варианта, иначе — картинка вопроса
      m.addEventListener('paste', async (e) => {
        const files = clipboardImages(e);
        if (!files.length) return;
        e.preventDefault();
        const optInput = e.target.closest?.('[data-opt]');
        sync();
        const ids = await uploadFiles(files);
        if (!ids.length) return;
        if (optInput) { st.optionImages[+optInput.dataset.opt] = ids[0]; draw(); }
        else { st.images.push(...ids.filter((id) => !st.images.includes(id))); drawImgs(); }
        toast('Изображение добавлено', 'success', 1500);
      });
      m.querySelector('[data-add]').addEventListener('click', () => {
        sync();
        if (st.options.length >= 12) return toast('Максимум 12 вариантов', 'warn');
        st.options.push('');
        draw();
        optsBox.querySelector(`[data-opt="${st.options.length - 1}"]`).focus();
      });
      const save = async (more) => {
        sync();
        const err = m.querySelector('[data-err]');
        err.classList.add('hidden');
        // убираем пустые варианты (без текста и без картинки), пересчитывая индексы правильных
        const map = [];
        const options = [];
        const optionImages = [];
        st.options.forEach((o, i) => {
          if (o.trim() || st.optionImages[i]) { map[i] = options.length; options.push(o.trim()); optionImages.push(st.optionImages[i] || null); }
        });
        const correct = st.correct.filter((i) => map[i] !== undefined).map((i) => map[i]);
        const payload = {
          text: m.querySelector('[data-text]').value.trim(),
          images: st.images,
          options, correct,
          option_images: optionImages.some(Boolean) ? optionImages : [],
          explanation: m.querySelector('[data-expl]').value.trim(),
        };
        if (sel.value === '__new') payload.subject_name = newSubj.value.trim();
        else payload.subject_id = +sel.value;
        let problem = '';
        if (!payload.text && !payload.images.length) problem = 'Введите текст вопроса или добавьте изображение.';
        else if (options.length < 2) problem = 'Нужно минимум два варианта ответа.';
        else if (!correct.length) problem = 'Отметьте правильный ответ (нажмите на букву варианта).';
        else if (sel.value === '__new' && !payload.subject_name) problem = 'Введите название нового предмета.';
        if (problem) { err.textContent = problem; err.classList.remove('hidden'); return; }
        try {
          if (question) await api.patch(`/api/questions/${question.id}`, payload);
          else await api.post('/api/questions', payload);
          if (more) {
            toast('Вопрос добавлен ✓', 'success', 2000);
            m.querySelector('[data-text]').value = '';
            m.querySelector('[data-expl]').value = '';
            st.options = ['', '', '', ''];
            st.optionImages = [];
            st.images = [];
            drawImgs();
            st.correct = [];
            if (sel.value === '__new') {
              const { subjects: fresh } = await api.get('/api/subjects');
              subjects.splice(0, subjects.length, ...fresh);
              const created = fresh.find((s) => s.name === payload.subject_name);
              sel.innerHTML = fresh.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join('') + '<option value="__new">＋ Новый предмет…</option>';
              if (created) sel.value = created.id;
              newSubj.classList.add('hidden');
            }
            addedAny = true;
            draw();
            m.querySelector('[data-text]').focus();
          } else {
            close(true);
          }
        } catch (e) {
          err.textContent = e.message;
          err.classList.remove('hidden');
        }
      };
      m.querySelector('[data-ok]').addEventListener('click', () => save(false));
      m.querySelector('[data-ok-more]')?.addEventListener('click', () => save(true));
    },
  });
  return res || addedAny;
}

export async function editNote(q) {
  const value = await promptDialog('Заметка к вопросу', {
    value: q.note || '', multiline: true, label: (q.text || '🖼️ Вопрос-рисунок').slice(0, 160) + ((q.text || '').length > 160 ? '…' : ''),
    placeholder: 'Ваши мысли, подсказки, ссылки…',
  });
  if (value === null) return null;
  try {
    await api.patch(`/api/questions/${q.qid || q.id}`, { note: value });
    q.note = value;
    toast(value ? 'Заметка сохранена' : 'Заметка удалена', 'success', 2000);
    return value;
  } catch (e) { toastError(e); return null; }
}

export async function toggleFlag(q, field) {
  const next = !q[field];
  try {
    await api.patch(`/api/questions/${q.qid || q.id}`, { [field]: next });
    q[field] = next;
    toast(field === 'is_favorite' ? (next ? '⭐ Добавлено в избранное' : 'Убрано из избранного') : (next ? '🔖 Закладка добавлена' : 'Закладка снята'), 'success', 1600);
    return next;
  } catch (e) { toastError(e); return q[field]; }
}
