// Обёртка над fetch для REST API Adelio
export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }

async function request(method, url, data, { form = false, silent401 = false } = {}) {
  const opts = { method, headers: { 'X-Requested-With': 'ExamPrep' }, credentials: 'same-origin' };
  if (form) {
    opts.body = data;
  } else if (data !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(data);
  }
  let resp;
  try {
    resp = await fetch(url, opts);
  } catch (e) {
    throw new ApiError('Нет связи с сервером. Проверьте подключение и попробуйте ещё раз.', 0);
  }
  let payload = null;
  const ct = resp.headers.get('Content-Type') || '';
  if (ct.includes('application/json')) {
    try { payload = await resp.json(); } catch { payload = null; }
  }
  if (!resp.ok) {
    if (resp.status === 401 && !silent401) onUnauthorized();
    throw new ApiError((payload && payload.error) || `Ошибка сервера (${resp.status})`, resp.status);
  }
  return payload;
}

export const api = {
  get: (url, o) => request('GET', url, undefined, o),
  post: (url, data, o) => request('POST', url, data ?? {}, o),
  put: (url, data) => request('PUT', url, data ?? {}),
  patch: (url, data) => request('PATCH', url, data ?? {}),
  del: (url) => request('DELETE', url),
  upload: (url, formData) => request('POST', url, formData, { form: true }),
};

export function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') p.set(k, v);
  }
  const s = p.toString();
  return s ? `?${s}` : '';
}
