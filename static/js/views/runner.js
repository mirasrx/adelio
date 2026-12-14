// Прохождение теста: «Обучение», «Экзамен», «Работа над ошибками»
import { api } from '../api.js';
import { state, navigate, refreshBadges } from '../app.js';
import { esc, LETTERS, fmtClock, modeChip, confirmDialog, toast, toastError, pl, subjectChip } from '../ui.js';
import { funnyComment } from '../funny.js';
import { editNote, toggleFlag } from './qshared.js';
import { imagesHTML, optionImageHTML, rich } from '../images.js';

export async function render({ el, params }) {
  const id = +params[0];
  let { attempt: att } = await api.get(`/api/attempts/${id}`);
  if (att.status === 'finished') {
    navigate(`#/result/${id}`);
    return;
  }
  if (!att.questions.length) {
    el.innerHTML = '<div class="card empty"><div class="big">🤷</div><h3>В этом тесте не осталось вопросов</h3><p>Возможно, они были удалены из базы.</p><a class="btn primary" href="#/test">К тестированию</a></div>';
    return;
  }

  const exam = att.mode === 'exam';
  const funny = state.user.settings.funny_comments !== false;
  let idx = Math.min(att.current_index || 0, att.questions.length - 1);
  let pending = {};            // qid -> выбранные (для множественного выбора до отправки)
  let busy = false;
  let streak = 0;              // >0 — верных подряд, <0 — ошибок подряд
  let jokes = {};              // qid -> [emoji, text]
  let remaining = att.remaining_sec;
  let deadline = remaining != null ? Date.now() + remaining * 1000 : null;
  let finished = false;

  el.innerHTML = `
    <div class="runner" style="max-width:1100px">
      <div class="runner-head">
        <a class="btn ghost sm" href="#/test" title="Прогресс сохранён — можно продолжить позже">← Выйти</a>
        <div class="title"><h2>${esc(att.title)}</h2><div class="small muted">${modeChip(att.mode)} <span id="hdrInfo"></span></div></div>
        ${exam && deadline ? '<div class="timer" id="timer">⏱ <span>--:--</span></div>' : ''}
        <button class="btn primary" id="finish">Завершить</button>
      </div>
      <div class="progress" style="margin-bottom:18px"><span id="pbar"></span></div>
      <div class="grid runner-grid">
        <div id="qbox"></div>
        <div class="card" id="side">
          <div class="card-head"><h3>Вопросы</h3><span class="small muted" id="sideInfo"></span></div>
          <div class="palette" id="palette"></div>
          <div class="legend">${exam
            ? '<span><i style="background:var(--primary-50);border-color:var(--primary-100)"></i>отвечен</span><span><i></i>без ответа</span><span><i style="background:var(--warning)"></i>отмечен</span>'
            : '<span><i style="background:var(--success-50);border-color:#bbf7d0"></i>верно</span><span><i style="background:var(--danger-50);border-color:#fecaca"></i>ошибка</span><span><i></i>без ответа</span>'}</div>
          <p class="small muted mt">⌨️ Клавиши: <b>1–9</b> или <b>A–H</b> — выбор, <b>Enter</b> — далее, <b>← →</b> — навигация.</p>
        </div>
      </div>
    </div>`;

  const qbox = el.querySelector('#qbox');
  const q = () => att.questions[idx];
  const answeredCount = () => att.questions.filter((x) => x.answer && x.answer.length).length;
  const correctCount = () => att.questions.filter((x) => x.feedback?.is_correct).length;
  const wrongCount = () => att.questions.filter((x) => x.feedback && !x.feedback.is_correct).length;

  function drawHeader() {
    const a = answeredCount(), n = att.questions.length;
    el.querySelector('#pbar').style.width = `${(100 * a) / n}%`;
    el.querySelector('#hdrInfo').textContent = exam
      ? `· отвечено ${a} из ${n} · осталось ${n - a}`
      : `· ✓ ${correctCount()} · ✗ ${wrongCount()} · отвечено ${a} из ${n}`;
    el.querySelector('#sideInfo').textContent = `${a}/${n}`;
    const fin = el.querySelector('#finish');
    fin.classList.toggle('primary', a === n || !exam);
    fin.classList.toggle('grad', a === n);
  }

  function drawPalette() {
    el.querySelector('#palette').innerHTML = att.questions.map((x, i) => {
      const cls = [];
      if (i === idx) cls.push('current');
      if (x.flagged) cls.push('flag');
      if (!exam && x.feedback) cls.push(x.feedback.is_correct ? 'ok' : 'bad');
      else if (x.answer && x.answer.length) cls.push('answered');
      return `<button class="${cls.join(' ')}" data-go="${i}" title="Вопрос ${i + 1}">${i + 1}</button>`;
    }).join('');
  }

  function optionClass(x, o) {
    const chosen = (pending[x.qid] ?? x.answer ?? []);
    const sel = chosen.includes(o.idx);
    if (!exam && x.feedback) {
      const ok = x.feedback.correct.includes(o.idx);
      if (ok) return 'correct';
      if (sel) return 'wrong';
      return 'dim';
    }
    return sel ? 'selected' : '';
  }

  function feedbackHTML(x) {
    const f = x.feedback;
    if (!f) return '';
    const [emoji, joke] = jokes[x.qid] || (f.is_correct ? ['✅', ''] : ['❌', '']);
    const correctLetters = x.options.map((o, i) => (f.correct.includes(o.idx) ? LETTERS[i] : null)).filter(Boolean).join(', ');
    let extra = '';
    if (att.mode === 'mistakes') {
      if (f.removed_from_mistakes) extra = `<div class="small mt-sm"><b>🎉 Вопрос усвоен и убран из работы над ошибками!</b></div>`;
      else if (f.in_mistakes) extra = `<div class="small mt-sm">Верно подряд: <b>${f.streak}/${att.required_streak}</b> · всего ошибок по вопросу: <b>${f.times_wrong}</b></div>`;
    } else if (!f.is_correct && f.times_wrong > 1) {
      extra = `<div class="small mt-sm muted">Ошибок в этом вопросе за всё время: ${f.times_wrong}</div>`;
    }
    return `<div class="feedback ${f.is_correct ? 'ok' : 'bad'}">
      <div class="emoji">${emoji}</div>
      <div class="grow">
        <div class="fb-title">${f.is_correct ? 'Правильно!' : `Неправильно. Верный ответ: ${esc(correctLetters)}`}</div>
        ${joke && funny ? `<div class="joke">${esc(joke)}</div>` : ''}
        ${f.explanation ? `<div class="expl">💡 ${rich(f.explanation)}</div>` : ''}
        ${extra}
      </div></div>`;
  }

  function drawQuestion() {
    const x = q();
    const n = att.questions.length;
    const locked = !exam && !!x.feedback;
    const isLast = idx === n - 1;
    const chosen = pending[x.qid] ?? x.answer ?? [];
    qbox.innerHTML = `
      <div class="card q-main fade-in">
        <div class="q-top">
          <div class="row wrap"><b class="muted">Вопрос ${idx + 1} из ${n}</b>${subjectChip(x.subject_name)}${x.multi ? '<span class="chip violet">несколько ответов</span>' : ''}</div>
          <div class="row" style="gap:0">
            <button class="icon-btn ${x.is_favorite ? 'on' : ''}" data-tool="fav" title="Избранное">${x.is_favorite ? '★' : '☆'}</button>
            <button class="icon-btn ${x.is_bookmarked ? 'on bm' : ''}" data-tool="bm" title="Закладка: сложный вопрос">🔖</button>
            <button class="icon-btn" data-tool="note" title="Заметка">📝${x.note ? '•' : ''}</button>
            ${exam ? `<button class="icon-btn ${x.flagged ? 'on' : ''}" data-tool="flag" title="Отметить, чтобы вернуться позже">🚩</button>` : ''}
          </div>
        </div>
        ${x.text ? `<div class="q-title">${rich(x.text)}</div>` : ''}
        ${imagesHTML(x.images)}
        <div class="hint">${x.multi ? 'Выберите все правильные варианты' : 'Выберите один вариант ответа'}</div>
        ${x.note ? `<div class="q-note">📝 ${esc(x.note)}</div>` : ''}
        <div class="options">
          ${x.options.map((o, i) => {
            const cls = optionClass(x, o);
            const mark = cls === 'correct' ? '✅' : cls === 'wrong' ? '❌' : (x.multi && !locked ? (chosen.includes(o.idx) ? '☑️' : '⬜') : '');
            return `<button class="option ${cls} ${locked ? 'locked' : ''} ${o.image ? 'has-img' : ''}" data-opt="${o.idx}" ${locked ? 'aria-disabled="true"' : ''}>
              <span class="letter">${LETTERS[i]}</span><span class="otext">${optionImageHTML(o.image)}${o.text ? `<span>${rich(o.text, { zoom: false })}</span>` : ''}</span><span class="mark">${mark}</span></button>`;
          }).join('')}
        </div>
        ${x.multi && !locked && !exam ? `<div class="row mt"><button class="btn primary" id="submitMulti" ${(pending[x.qid] || []).length ? '' : 'disabled'}>Ответить</button></div>` : ''}
        ${exam && chosen.length ? '<div class="mt-sm"><button class="btn ghost sm" id="clearAns">✕ Сбросить ответ</button></div>' : ''}
        <div id="fb">${feedbackHTML(x)}</div>
        <div class="runner-nav">
          <button class="btn" id="prev" ${idx === 0 ? 'disabled' : ''}>← Назад</button>
          <div class="row">
            ${!exam && locked && att.mode === 'learn' ? '<button class="btn ghost" id="retry">↺ Ответить заново</button>' : ''}
            ${exam && !chosen.length && !isLast ? '<button class="btn ghost" id="skip">Пропустить</button>' : ''}
            ${isLast ? '<button class="btn grad" id="finish2">🏁 Завершить тест</button>' : `<button class="btn ${locked || (exam && chosen.length) ? 'primary' : ''}" id="next">Далее →</button>`}
          </div>
        </div>
      </div>`;
    drawPalette();
    drawHeader();
  }

  function go(i) {
    if (i < 0 || i >= att.questions.length || i === idx) return;
    idx = i;
    drawQuestion();
    api.post(`/api/attempts/${id}/progress`, { current_index: idx }).catch(() => {});
    if (window.innerWidth < 900) qbox.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function submit(chosen) {
    const x = q();
    if (busy) return;
    busy = true;
    const prevAnswer = x.answer;
    x.answer = chosen;
    if (exam) drawQuestion();
    try {
      const r = await api.post(`/api/attempts/${id}/answer`, { qid: x.qid, chosen });
      if (!exam && r.feedback) {
        x.feedback = r.feedback;
        streak = r.feedback.is_correct ? Math.max(1, streak + 1) : Math.min(-1, streak - 1);
        jokes[x.qid] = funnyComment(r.feedback.is_correct, streak);
        delete pending[x.qid];
        drawQuestion();
        if (r.feedback.removed_from_mistakes) refreshBadges();
      }
    } catch (e) {
      x.answer = prevAnswer;
      drawQuestion();
      toastError(e);
      if (e.status === 409) { finished = true; navigate(`#/result/${id}`); }
    } finally {
      busy = false;
    }
  }

  function choose(optIdx) {
    const x = q();
    if (!exam && x.feedback) return;
    if (x.multi) {
      const cur = new Set(pending[x.qid] ?? x.answer ?? []);
      cur.has(optIdx) ? cur.delete(optIdx) : cur.add(optIdx);
      const list = [...cur].sort((a, b) => a - b);
      if (exam) { delete pending[x.qid]; submit(list); }
      else { pending[x.qid] = list; drawQuestion(); }
    } else {
      submit([optIdx]);
    }
  }

  async function finish(auto = false) {
    if (finished) return;
    if (!auto) {
      const left = att.questions.length - answeredCount();
      const msg = left
        ? `Без ответа ${pl(left, 'вопрос', 'вопроса', 'вопросов')}. Они будут засчитаны как неотвеченные.\n\nЗавершить тест?`
        : 'Завершить тест и посмотреть результат?';
      if (!(await confirmDialog(msg, { ok: 'Завершить', title: 'Завершение теста' }))) return;
    }
    finished = true;
    try {
      await api.post(`/api/attempts/${id}/finish`);
      refreshBadges();
      navigate(`#/result/${id}`);
    } catch (e) {
      finished = false;
      toastError(e);
    }
  }

  // ---- события
  qbox.addEventListener('click', async (e) => {
    const t = e.target.closest('button');
    if (!t || t.disabled || t.classList.contains('locked')) return;
    const x = q();
    if (t.dataset.opt !== undefined) return choose(+t.dataset.opt);
    switch (t.id) {
      case 'prev': return go(idx - 1);
      case 'next': return go(idx + 1);
      case 'skip': return go(idx + 1);
      case 'finish2': return finish();
      case 'submitMulti': return submit(pending[x.qid] || []);
      case 'clearAns': delete pending[x.qid]; return submit([]);
      case 'retry':
        delete x.feedback;
        x.answer = null;
        delete jokes[x.qid];
        return drawQuestion();
      default: break;
    }
    const tool = t.dataset.tool;
    if (tool === 'fav') { await toggleFlag(x, 'is_favorite'); drawQuestion(); }
    if (tool === 'bm') { await toggleFlag(x, 'is_bookmarked'); drawQuestion(); }
    if (tool === 'note') { if ((await editNote(x)) !== null) drawQuestion(); }
    if (tool === 'flag') {
      x.flagged = !x.flagged;
      drawQuestion();
      api.post(`/api/attempts/${id}/progress`, { flag: { qid: x.qid, value: x.flagged } }).catch(toastError);
    }
  });
  el.querySelector('#palette').addEventListener('click', (e) => {
    const b = e.target.closest('[data-go]');
    if (b) go(+b.dataset.go);
  });
  el.querySelector('#finish').addEventListener('click', () => finish());

  const onKey = (e) => {
    if (document.querySelector('.modal-wrap') || e.target.closest?.('input, textarea, select')) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const x = q();
    const k = e.key;
    let n = -1;
    if (/^[1-9]$/.test(k)) n = +k - 1;
    else if (/^[a-hA-H]$/.test(k)) n = LETTERS.indexOf(k.toUpperCase());
    else if ('абвгдежАБВГДЕЖ'.includes(k) && k.length === 1) n = 'абвгдеж'.indexOf(k.toLowerCase());
    if (n >= 0 && n < x.options.length) { e.preventDefault(); return choose(x.options[n].idx); }
    if (k === 'ArrowRight') { e.preventDefault(); go(idx + 1); }
    if (k === 'ArrowLeft') { e.preventDefault(); go(idx - 1); }
    if (k === 'Enter') {
      e.preventDefault();
      if (x.multi && !exam && !x.feedback && (pending[x.qid] || []).length) return submit(pending[x.qid]);
      if (idx === att.questions.length - 1) return finish();
      if (exam || x.feedback) go(idx + 1);
    }
  };
  document.addEventListener('keydown', onKey);

  // ---- таймер и синхронизация времени
  function tickTimer() {
    if (!deadline) return;
    remaining = Math.max(0, Math.round((deadline - Date.now()) / 1000));
    const t = el.querySelector('#timer');
    if (t) {
      t.querySelector('span').textContent = fmtClock(remaining);
      t.classList.toggle('warn', remaining <= 300 && remaining > 60);
      t.classList.toggle('danger', remaining <= 60);
    }
    if (remaining <= 0 && !finished) {
      toast('⏰ Время вышло! Тест завершён автоматически.', 'warn', 5000);
      finish(true);
    }
  }
  const timerInt = deadline ? setInterval(tickTimer, 500) : null;
  tickTimer();
  const pingInt = setInterval(async () => {
    if (finished) return;
    try {
      const r = await api.post(`/api/attempts/${id}/progress`, {});
      if (r.status === 'finished' && !finished) { finished = true; navigate(`#/result/${id}`); return; }
      if (r.remaining_sec != null) deadline = Date.now() + r.remaining_sec * 1000;
    } catch { /* сеть: попробуем позже */ }
  }, 10000);
  const onVisible = () => { if (!document.hidden && !finished) api.post(`/api/attempts/${id}/progress`, {}).catch(() => {}); };
  document.addEventListener('visibilitychange', onVisible);

  drawQuestion();

  return () => {
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('visibilitychange', onVisible);
    clearInterval(pingInt);
    if (timerInt) clearInterval(timerInt);
  };
}
