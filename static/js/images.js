// Изображения в вопросах и вариантах: показ, увеличение, загрузка, вставка из буфера обмена
import { api } from './api.js';
import { esc, toast, toastError } from './ui.js';

export const imgUrl = (id) => `/api/images/${+id}`;
const ACCEPT = 'image/png,image/jpeg,image/gif,image/webp,image/bmp';

const INLINE_RE = /\[\[img:(\d+)\]\]/g;
export const hasInline = (s) => /\[\[img:\d+\]\]/.test(s || '');

/** Текст с формулами внутри: экранирует HTML и превращает [[img:ID]] в картинку в строке.
 *  zoom=false — внутри кнопок вариантов (клик должен выбирать ответ, а не увеличивать). */
export function rich(s, { zoom = true } = {}) {
  return esc(s || '').replace(INLINE_RE, (_, id) =>
    `<img class="inl-img" src="${imgUrl(id)}" alt="формула" loading="lazy"${zoom ? ` data-zoom="${+id}"` : ''}>`);
}

/** Короткий текст без картинок (для таблиц и подписей). */
export function plain(s, max = 0) {
  const t = (s || '').replace(INLINE_RE, '[формула]').trim();
  return max && t.length > max ? `${t.slice(0, max)}…` : t;
}

/** Картинки вопроса (клик — увеличить). */
export function imagesHTML(ids, cls = '') {
  if (!ids || !ids.length) return '';
  return `<div class="q-images ${cls}">${ids.map((id) => `
    <button type="button" class="q-img" data-zoom="${+id}" title="Нажмите, чтобы увеличить">
      <img src="${imgUrl(id)}" alt="Рисунок к вопросу" loading="lazy">
    </button>`).join('')}</div>`;
}

/** Картинка варианта ответа. Лупа отдельно, чтобы клик по варианту оставался выбором ответа. */
export function optionImageHTML(id) {
  if (!id) return '';
  return `<span class="opt-img"><img src="${imgUrl(id)}" alt="Рисунок варианта" loading="lazy">
    <span class="opt-zoom" data-zoom="${+id}" role="button" tabindex="-1" title="Увеличить">🔍</span></span>`;
}

/** Просмотр картинки во весь экран. */
export function openLightbox(id) {
  const box = document.createElement('div');
  box.className = 'lightbox';
  box.innerHTML = `<img src="${imgUrl(id)}" alt="Изображение"><button class="lightbox-close" title="Закрыть (Esc)">✕</button>`;
  const close = () => { box.remove(); document.removeEventListener('keydown', onKey, true); };
  const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(); } };
  box.addEventListener('click', close);
  document.addEventListener('keydown', onKey, true);
  document.body.appendChild(box);
}

let zoomBound = false;
/** Один делегированный обработчик для всех [data-zoom] на странице. */
export function initZoom() {
  if (zoomBound) return;
  zoomBound = true;
  document.addEventListener('click', (e) => {
    const z = e.target.closest('[data-zoom]');
    if (!z) return;
    e.preventDefault();
    e.stopPropagation();
    openLightbox(z.dataset.zoom);
  }, true);
}

export async function uploadImage(file) {
  const fd = new FormData();
  fd.append('file', file, file.name || 'image.png');
  const res = await api.upload('/api/images', fd);
  return res.id;
}

/** Открывает выбор файла и загружает картинки. Возвращает массив id. */
export function pickImages({ multiple = false } = {}) {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = ACCEPT;
    input.multiple = multiple;
    input.addEventListener('change', async () => {
      const ids = await uploadFiles([...input.files]);
      resolve(ids);
    });
    input.click();
  });
}

export async function uploadFiles(files) {
  const ids = [];
  for (const f of files) {
    if (!f.type.startsWith('image/')) { toast(`«${f.name}» — это не изображение`, 'warn'); continue; }
    if (f.size > 10 * 1024 * 1024) { toast(`«${f.name}» больше 10 МБ`, 'warn'); continue; }
    try { ids.push(await uploadImage(f)); } catch (e) { toastError(e); }
  }
  return ids;
}

/** Картинки из события вставки (Ctrl+V скриншота). */
export function clipboardImages(e) {
  return [...(e.clipboardData?.items || [])]
    .filter((it) => it.kind === 'file' && it.type.startsWith('image/'))
    .map((it) => it.getAsFile())
    .filter(Boolean);
}

/** Редактор картинок вопроса: миниатюры с удалением + кнопка «Добавить». */
export function imagesEditorHTML(ids, prefix = '') {
  return `<div class="img-edit">
    ${(ids || []).map((id, i) => `<span class="img-thumb">
      <img src="${imgUrl(id)}" alt="" data-zoom="${+id}">
      <button type="button" class="img-del" data-${prefix}img-del="${i}" title="Убрать изображение">✕</button>
    </span>`).join('')}
    <button type="button" class="img-add" data-${prefix}img-add title="Добавить изображение (или вставьте скриншот через Ctrl+V)">🖼️ <span>Добавить<br>картинку</span></button>
  </div>`;
}
