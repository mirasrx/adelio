"""Изображения в вопросах и вариантах ответов.

Хранятся в SQLite (таблица images) — поэтому попадают во все снимки БД и резервные копии.
Доступ — только владельцу.
"""
import base64
import hashlib
import io
import re
from datetime import datetime, timedelta

from flask import Blueprint, Response, g, jsonify, request

from .auth import ApiError, editor_required, login_required
from .db import connect, get_db, jloads, now_iso

bp = Blueprint("images", __name__, url_prefix="/api/images")

MAX_UPLOAD = 10 * 1024 * 1024
MAX_SIDE = 1600
MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}


class ImageError(Exception):
    pass


HD_MARK = b'data-examprep-hd="1"'
HD_RE = re.compile(rb'^<svg [^>]*data-examprep-hd="1"[^>]*><image [^>]*href="data:image/png;base64,([A-Za-z0-9+/=]+)"')


def _hd_svg(png, width, height):
    """Чёткая картинка для экранов с масштабированием: PNG в 2× разрешении внутри SVG с «экранным» размером.

    Браузер показывает её в естественном размере (как в Word), но с удвоенной детализацией.
    """
    b64 = base64.b64encode(png).decode("ascii")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" data-examprep-hd="1" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}"><image width="{width}" height="{height}" '
            f'href="data:image/png;base64,{b64}"/></svg>').encode("ascii")


def _from_hd_svg(data):
    """Проверяет SVG, созданный нами (например, из резервной копии), и пересобирает его заново."""
    from PIL import Image
    m = HD_RE.match(data)
    if not m:
        raise ImageError("Формат SVG не поддерживается.")
    png = base64.b64decode(m.group(1))
    img = Image.open(io.BytesIO(png))
    if img.format != "PNG":
        raise ImageError("Повреждённое изображение.")
    w = int(re.search(rb'width="(\d+)"', data).group(1))
    h = int(re.search(rb'height="(\d+)"', data).group(1))
    return _hd_svg(png, w, h), "image/svg+xml", w, h


def _metafile(data):
    from .metafile import render_metafile
    res = render_metafile(data)
    if not res:
        return None
    img, scale = res
    bbox = img.getbbox()
    if bbox:  # убираем пустые поля вокруг формулы, оставляя небольшой отступ
        pad = round(2 * scale)
        img = img.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                        min(img.width, bbox[2] + pad), min(img.height, bbox[3] + pad)))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    w, h = max(1, round(img.width / scale)), max(1, round(img.height / scale))
    return _hd_svg(out.getvalue(), w, h), "image/svg+xml", w, h


def normalize_image(data):
    """Проверяет и приводит изображение к формату, который показывают браузеры.

    WMF/EMF (формулы и схемы из Word) -> чёткая растровая копия через GDI+; BMP/TIFF -> PNG;
    большие картинки уменьшаются до 1600 px по длинной стороне.
    Возвращает (bytes, mime, width, height).
    """
    if not data:
        raise ImageError("Пустой файл изображения.")
    if len(data) > MAX_UPLOAD:
        raise ImageError("Изображение больше 10 МБ.")
    if data[:4] == b"<svg" and HD_MARK in data[:400]:
        try:
            return _from_hd_svg(data)
        except ImageError:
            raise
        except Exception:
            raise ImageError("Повреждённое изображение.")
    if data[:4] in (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"\x02\x00\x09\x00") or data[40:44] == b" EMF":
        try:
            res = _metafile(data)
        except Exception:
            res = None
        if res:
            return res
    try:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = 60_000_000
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        img.load()  # запасной вариант для WMF/EMF, если GDI+ недоступен
    except Exception:
        raise ImageError("Не удалось прочитать изображение (поддерживаются PNG, JPG, GIF, WEBP, BMP).")

    animated = getattr(img, "is_animated", False)
    if fmt in MIME and max(img.size) <= MAX_SIDE and (fmt != "JPEG" or not img.getexif().get(0x0112)):
        return data, MIME[fmt], img.width, img.height
    if animated:  # анимированный GIF/WEBP оставляем как есть
        if fmt in MIME:
            return data, MIME[fmt], img.width, img.height
        raise ImageError("Анимированные изображения этого формата не поддерживаются.")

    if fmt == "JPEG":
        img = ImageOps.exif_transpose(img)
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
        mime = "image/jpeg"
    else:
        if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            img = img.convert("RGBA")
        img.save(out, "PNG", optimize=True)
        mime = "image/png"
    return out.getvalue(), mime, img.width, img.height


HIGHLIGHTS = {  # цвета выделения Word: канал, который у цвета «пустой», и два «полных»
    "yellow": (2, (0, 1)),   # FFFF00
    "green": (0, (1,)),      # 00FF00 (brightGreen)
    "cyan": (0, (1, 2)),     # 00FFFF (turquoise)
}


def strip_highlight(data):
    """Убирает впечатанную в картинку подсветку Word (жёлтый/зелёный/бирюзовый фон формулы).

    Word сохраняет картинку формулы вместе с выделением — в тесте это подсказывало бы правильный ответ.
    Цветной фон превращается в белый, сглаженные края — в соответствующие оттенки серого.
    Возвращает новые байты PNG или исходные, если подсветки нет.
    """
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if (img.format or "").upper() not in ("PNG", "JPEG", "GIF", "BMP") or getattr(img, "is_animated", False):
            return data
        if img.width * img.height > 4_000_000:
            return data
        rgba = img.convert("RGBA")
        px = rgba.load()
        w, h = rgba.size
        total = w * h
        for empty, full in HIGHLIGHTS.values():
            hits = 0
            for y in range(0, h, max(1, h // 60)):
                for x in range(0, w, max(1, w // 60)):
                    p = px[x, y]
                    if p[3] > 200 and p[empty] < 80 and all(p[c] > 220 for c in full):
                        hits += 1
            samples = len(range(0, h, max(1, h // 60))) * len(range(0, w, max(1, w // 60)))
            if hits / max(samples, 1) < 0.3:  # подсветка — это фон, она занимает большую часть картинки
                continue
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    p = (r, g, b)
                    v = min(p[c] for c in full)
                    if v - p[empty] > 40:  # «цветной» пиксель подсветки или сглаженный край
                        px[x, y] = (v, v, v, a)
            out = io.BytesIO()
            rgba.save(out, "PNG", optimize=True)
            return out.getvalue()
        return data
    except Exception:
        return data


def store_image(db, uid, data):
    """Сохраняет изображение пользователя (без дублей). Возвращает id."""
    blob, mime, w, h = normalize_image(data)
    sha = hashlib.sha1(blob).hexdigest()
    row = db.execute("SELECT id FROM images WHERE user_id = ? AND sha1 = ?", (uid, sha)).fetchone()
    if row:
        return row["id"]
    cur = db.execute(
        "INSERT INTO images(user_id, sha1, mime, width, height, size, data, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (uid, sha, mime, w, h, len(blob), blob, now_iso()),
    )
    return cur.lastrowid


def owned_image_ids(db, uid, ids):
    ids = {int(i) for i in ids if i is not None}
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    return {r[0] for r in db.execute(f"SELECT id FROM images WHERE user_id = ? AND id IN ({marks})", [uid] + list(ids))}


def referenced_ids(db, uid=None):
    from .qutil import inline_ids
    sql = "SELECT images, option_images, text, options, explanation FROM questions" + (" WHERE user_id = ?" if uid else "")
    ref = set()
    for r in db.execute(sql, (uid,) if uid else ()):
        ref.update(i for i in jloads(r["images"], []) if i)
        ref.update(i for i in jloads(r["option_images"], []) if i)
        ref.update(inline_ids(r["text"], r["explanation"], *jloads(r["options"], [])))
    return ref


def cleanup_orphans(db_path, older_than_days=2):
    """Удаляет изображения, которые не используются ни в одном вопросе (например, отменённый импорт)."""
    db = connect(db_path)
    try:
        ref = referenced_ids(db)
        border = (datetime.now() - timedelta(days=older_than_days)).isoformat(timespec="seconds")
        old = [r[0] for r in db.execute("SELECT id FROM images WHERE created_at < ?", (border,))]
        dead = [i for i in old if i not in ref]
        for i in range(0, len(dead), 500):
            chunk = dead[i:i + 500]
            db.execute(f"DELETE FROM images WHERE id IN ({','.join('?' * len(chunk))})", chunk)
        return len(dead)
    finally:
        db.close()


@bp.post("")
@editor_required
def upload():
    f = request.files.get("file")
    if not f:
        raise ApiError("Выберите изображение.")
    try:
        iid = store_image(get_db(), g.lib, f.read())
    except ImageError as exc:
        raise ApiError(str(exc), 422)
    return jsonify(id=iid, url=f"/api/images/{iid}"), 201


@bp.get("/<int:iid>")
@login_required
def serve(iid):
    row = get_db().execute("SELECT mime, data, sha1 FROM images WHERE id = ? AND user_id IN (?, ?)", (iid, g.uid, g.lib)).fetchone()
    if not row:
        return jsonify(error="Изображение не найдено."), 404
    if request.headers.get("If-None-Match") == f'"{row["sha1"]}"':
        return Response(status=304)
    resp = Response(row["data"], mimetype=row["mime"])
    resp.headers["Cache-Control"] = "private, max-age=604800, immutable"
    resp.headers["ETag"] = f'"{row["sha1"]}"'
    # для SVG-обёртки формул разрешаем только встроенный data:-PNG, никаких скриптов
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
