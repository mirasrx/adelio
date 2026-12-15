"""Резервное копирование: экспорт/импорт базы вопросов (JSON, XLSX, CSV)."""
import base64
import csv
import io
import json
import re
from datetime import datetime
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request

from .auth import ApiError, admin_required, login_required
from .db import get_db, jloads, now_iso, transaction
from .images import ImageError, store_image
from .qutil import (MARK_COLS, MARK_JOIN, STATS_JOIN, clean_question, get_or_create_subject, inline_ids,
                    insert_question, replace_inline)

bp = Blueprint("backup", __name__, url_prefix="/api/backup")
LAT = "ABCDEFGHIJKL"
BACKUP_FORMAT = "examprep-backup"


def _download(data, filename, mimetype):
    resp = Response(data, mimetype=mimetype)
    resp.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
    return resp


def _questions(db, subject_id=None):
    # тесты — общие (администратора), статистика и отметки — того, кто скачивает копию
    sql = f"""SELECT q.*, s.name AS subject_name, st.times_answered, st.times_correct, st.times_wrong,
                    st.streak, st.in_mistakes, st.last_correct, st.last_answered_at, {MARK_COLS}
               FROM questions q JOIN subjects s ON s.id = q.subject_id
               {STATS_JOIN} {MARK_JOIN}
              WHERE q.user_id = ?"""
    params = [g.lib]
    if subject_id:
        sql += " AND q.subject_id = ?"
        params.append(int(subject_id))
    return db.execute(sql + " ORDER BY s.name, q.id", params).fetchall()


@bp.get("/export")
@login_required
def export():
    db = get_db()
    fmt = request.args.get("format", "json")
    sid = request.args.get("subject_id")
    rows = _questions(db, sid)
    stamp = datetime.now().strftime("%Y-%m-%d")
    if fmt == "json":
        subjects = [dict(id=r["id"], name=r["name"], description=r["description"], color=r["color"])
                    for r in db.execute("SELECT * FROM subjects WHERE user_id = ?" + (" AND id = ?" if sid else ""),
                                        [g.lib] + ([int(sid)] if sid else []))]
        used = set()
        for r in rows:
            used.update(i for i in jloads(r["images"], []) if i)
            used.update(i for i in jloads(r["option_images"], []) if i)
            used.update(inline_ids(r["text"], r["explanation"], *jloads(r["options"], [])))
        images = {}
        if used:
            marks = ",".join("?" * len(used))
            for im in db.execute(f"SELECT id, mime, data FROM images WHERE user_id = ? AND id IN ({marks})", [g.lib] + list(used)):
                images[str(im["id"])] = {"mime": im["mime"], "data": base64.b64encode(im["data"]).decode("ascii")}
        payload = {
            "format": BACKUP_FORMAT,
            "version": 2,
            "exported_at": now_iso(),
            "subjects": subjects,
            "images": images,
            "questions": [
                {
                    "subject": r["subject_name"],
                    "text": r["text"],
                    "images": jloads(r["images"], []),
                    "option_images": jloads(r["option_images"], []),
                    "options": jloads(r["options"], []),
                    "correct": jloads(r["correct"], []),
                    "explanation": r["explanation"],
                    "is_favorite": bool(r["mk_favorite"]),
                    "is_bookmarked": bool(r["mk_bookmarked"]),
                    "note": r["mk_note"],
                    "stats": {
                        "times_answered": r["times_answered"] or 0,
                        "times_correct": r["times_correct"] or 0,
                        "times_wrong": r["times_wrong"] or 0,
                        "streak": r["streak"] or 0,
                        "in_mistakes": bool(r["in_mistakes"]),
                        "last_correct": r["last_correct"],
                        "last_answered_at": r["last_answered_at"],
                    },
                }
                for r in rows
            ],
        }
        return _download(json.dumps(payload, ensure_ascii=False, indent=1), f"adelio-backup-{stamp}.json", "application/json")

    max_opts = max([len(jloads(r["options"], [])) for r in rows] + [4])
    header = ["Предмет", "Вопрос"] + [f"Вариант {LAT[i]}" for i in range(max_opts)] + ["Правильный ответ", "Пояснение"]
    table, pictures = [], []  # pictures: (номер строки, номер столбца, id изображения)
    for n, r in enumerate(rows, 2):
        flat = lambda s: replace_inline(s, lambda i: "[формула]")  # noqa: E731 — в таблицах формулы не передаются
        opts = [flat(o) for o in jloads(r["options"], [])]
        oimgs = jloads(r["option_images"], [])
        for i, img in enumerate(oimgs):
            if img and i < len(opts):
                pictures.append((n, 3 + i, img))
                if not opts[i] and fmt == "csv":
                    opts[i] = "[рисунок]"
        for img in jloads(r["images"], []):
            pictures.append((n, 2, img))
        correct = ", ".join(LAT[i] for i in jloads(r["correct"], []) if i < len(LAT))
        table.append([r["subject_name"], flat(r["text"])] + opts + [""] * (max_opts - len(opts)) + [correct, flat(r["explanation"])])

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(header)
        writer.writerows(table)
        return _download("﻿" + buf.getvalue(), f"adelio-questions-{stamp}.csv", "text/csv; charset=utf-8")

    if fmt == "xlsx":
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Вопросы"
        ws.append(header)
        for row in table:
            ws.append(row)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="4F46E5")
        widths = [18, 60] + [28] * max_opts + [16, 30]
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
        # картинки — поверх соответствующих ячеек (так их снова распознает импорт)
        if pictures:
            from openpyxl.drawing.image import Image as XlImage
            blobs = {}
            ids = list({p[2] for p in pictures})
            marks = ",".join("?" * len(ids))
            for im in db.execute(f"SELECT id, data FROM images WHERE user_id = ? AND id IN ({marks})", [g.lib] + ids):
                blobs[im["id"]] = im["data"]
            row_h = {}
            for row_n, col_n, iid in pictures:
                if iid not in blobs:
                    continue
                try:
                    pic = XlImage(io.BytesIO(blobs[iid]))
                except Exception:
                    continue
                scale = min(1.0, 110 / max(pic.height, 1), 190 / max(pic.width, 1))
                pic.width, pic.height = int(pic.width * scale), int(pic.height * scale)
                ws.add_image(pic, f"{openpyxl.utils.get_column_letter(col_n)}{row_n}")
                row_h[row_n] = max(row_h.get(row_n, 15), pic.height * 0.75 + 20)
            for row_n, h in row_h.items():
                ws.row_dimensions[row_n].height = h
        out = io.BytesIO()
        wb.save(out)
        return _download(out.getvalue(), f"adelio-questions-{stamp}.xlsx",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    raise ApiError("Неизвестный формат экспорта.")


@bp.post("/restore")
@admin_required
def restore():
    """Восстановление из JSON-резервной копии Adelio (слияние, без дублей)."""
    f = request.files.get("file")
    if not f:
        raise ApiError("Выберите файл резервной копии (.json).")
    try:
        payload = json.loads(f.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError("Файл повреждён или не является резервной копией Adelio (JSON).", 422)
    if not isinstance(payload, dict) or payload.get("format") != BACKUP_FORMAT:
        raise ApiError("Это не резервная копия Adelio. Для импорта таблиц используйте раздел «Импорт».", 422)
    db = get_db()
    added = skipped = invalid = 0
    with transaction(db):
        colors = {}
        for s in payload.get("subjects") or []:
            name = str(s.get("name") or "").strip()
            if name:
                sid = get_or_create_subject(db, g.lib, name)
                color = s.get("color")
                if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                    colors[sid] = color
                    db.execute("UPDATE subjects SET color = ?, description = ? WHERE id = ?",
                               (color, str(s.get("description") or "")[:500], sid))
        # изображения из копии получают новые id в этой базе
        id_map = {}
        for old_id, im in (payload.get("images") or {}).items():
            try:
                id_map[str(old_id)] = store_image(db, g.lib, base64.b64decode(im.get("data") or ""))
            except (ImageError, ValueError, TypeError, AttributeError):
                continue
        remap = lambda v: id_map.get(str(v)) if v else None  # noqa: E731
        for q in payload.get("questions") or []:
            if not isinstance(q, dict):
                invalid += 1
                continue
            q = dict(q)
            q["images"] = [x for x in (remap(i) for i in q.get("images") or []) if x]
            q["option_images"] = [remap(i) for i in q.get("option_images") or []]
            # формулы внутри текста: [[img:старый id]] -> [[img:новый id]] (неизвестные убираем)
            fix = lambda s: replace_inline(str(s or ""), lambda i: f"[[img:{id_map[str(i)]}]]" if str(i) in id_map else "")  # noqa: E731
            q["text"] = fix(q.get("text"))
            q["explanation"] = fix(q.get("explanation"))
            q["options"] = [fix(o) for o in q.get("options") or []]
            try:
                cq = clean_question(q, db=db, uid=g.lib)
            except ApiError:
                invalid += 1
                continue
            sid = get_or_create_subject(db, g.lib, q.get("subject") or "Без предмета")
            qid = insert_question(db, g.lib, sid, cq, q, marks_uid=g.uid)
            if qid is None:
                skipped += 1
                continue
            added += 1
            st = q.get("stats") or {}
            if st.get("times_answered"):
                db.execute(
                    """INSERT INTO question_stats(question_id, user_id, times_answered, times_correct, times_wrong,
                           streak, in_mistakes, last_correct, last_answered_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (qid, g.uid, int(st.get("times_answered") or 0), int(st.get("times_correct") or 0),
                     int(st.get("times_wrong") or 0), int(st.get("streak") or 0), 1 if st.get("in_mistakes") else 0,
                     st.get("last_correct"), st.get("last_answered_at")),
                )
    return jsonify(added=added, skipped=skipped, invalid=invalid)
