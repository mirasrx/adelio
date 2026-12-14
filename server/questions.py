"""Банк вопросов: просмотр, поиск, ручное добавление, редактирование, избранное, заметки."""
from flask import Blueprint, g, jsonify, request

from .auth import ApiError, body, login_required
from .db import get_db, jdumps, now_iso, transaction, ulower
from .qutil import clean_question, get_or_create_subject, insert_question, owned_subject, question_hash, serialize_question

bp = Blueprint("questions", __name__, url_prefix="/api/questions")

BASE_SELECT = """
SELECT q.*, s.name AS subject_name, s.color AS subject_color,
       st.times_answered, st.times_correct, st.times_wrong, st.streak, st.in_mistakes, st.last_correct
  FROM questions q
  JOIN subjects s ON s.id = q.subject_id
  LEFT JOIN question_stats st ON st.question_id = q.id
"""

FILTERS = {
    "favorites": "q.is_favorite = 1",
    "bookmarks": "q.is_bookmarked = 1",
    "mistakes": "st.in_mistakes = 1",
    "notes": "q.note != ''",
    "unanswered": "COALESCE(st.times_answered, 0) = 0",
    "hard": "COALESCE(st.times_wrong, 0) > 0",
}


def build_filter(uid, args):
    where = ["q.user_id = ?"]
    params = [uid]
    sid = args.get("subject_id")
    if sid:
        where.append("q.subject_id = ?")
        params.append(int(sid))
    f = args.get("filter")
    if f in FILTERS:
        where.append(FILTERS[f])
    search = (args.get("q") or "").strip()
    if search:
        # ulower — регистронезависимый поиск и для кириллицы (встроенный LIKE понимает только латиницу)
        where.append("(ulower(q.text) LIKE ? ESCAPE '\\' OR ulower(q.options) LIKE ? ESCAPE '\\' OR ulower(q.note) LIKE ? ESCAPE '\\')")
        esc_s = ulower(search).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{esc_s}%"
        params += [like, like, like]
    return " WHERE " + " AND ".join(where), params


@bp.get("")
@login_required
def list_questions():
    db = get_db()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = max(1, min(int(request.args.get("per_page", 20)), 200))
    except ValueError:
        raise ApiError("Некорректные параметры страницы.")
    where, params = build_filter(g.uid, request.args)
    order = {
        "new": "q.id DESC",
        "old": "q.id ASC",
        "wrong": "COALESCE(st.times_wrong,0) DESC, q.id DESC",
        "alpha": "q.text COLLATE NOCASE ASC",
    }.get(request.args.get("sort"), "q.id DESC")
    total = db.execute(
        "SELECT COUNT(*) FROM questions q LEFT JOIN question_stats st ON st.question_id = q.id" + where, params
    ).fetchone()[0]
    rows = db.execute(
        BASE_SELECT + where + f" ORDER BY {order} LIMIT ? OFFSET ?", params + [per_page, (page - 1) * per_page]
    ).fetchall()
    return jsonify(items=[serialize_question(r) for r in rows], total=total, page=page, per_page=per_page)


def owned_question(db, qid):
    row = db.execute(BASE_SELECT + " WHERE q.id = ? AND q.user_id = ?", (qid, g.uid)).fetchone()
    if not row:
        raise ApiError("Вопрос не найден.", 404)
    return row


@bp.get("/<int:qid>")
@login_required
def get_question(qid):
    return jsonify(question=serialize_question(owned_question(get_db(), qid)))


def _subject_from(db, data):
    if data.get("subject_id"):
        return owned_subject(db, g.uid, int(data["subject_id"]))["id"]
    if (data.get("subject_name") or "").strip():
        return get_or_create_subject(db, g.uid, data["subject_name"])
    raise ApiError("Выберите предмет.")


@bp.post("")
@login_required
def create_question():
    db = get_db()
    data = body()
    q = clean_question(data, db=db, uid=g.uid)
    with transaction(db):
        sid = _subject_from(db, data)
        qid = insert_question(db, g.uid, sid, q, data)
        if qid is None:
            raise ApiError("Такой вопрос уже есть в вашей базе.", 409)
    return jsonify(id=qid), 201


@bp.patch("/<int:qid>")
@login_required
def update_question(qid):
    db = get_db()
    row = owned_question(db, qid)
    data = body()
    sets, params = [], []
    content_keys = ("text", "options", "correct", "explanation", "images", "option_images")
    if any(k in data for k in content_keys):
        cur_q = serialize_question(row)
        merged = {k: data.get(k, cur_q[k]) for k in content_keys}
        if "options" in data and "option_images" not in data:
            merged["option_images"] = []  # варианты заменены целиком — старые картинки к ним не относятся
        q = clean_question(merged, db=db, uid=g.uid)
        h = question_hash(q["text"], q["options"], q["images"], q["option_images"])
        if db.execute("SELECT 1 FROM questions WHERE user_id = ? AND hash = ? AND id != ?", (g.uid, h, qid)).fetchone():
            raise ApiError("Такой вопрос уже есть в вашей базе.", 409)
        sets += ["text = ?", "options = ?", "correct = ?", "explanation = ?", "images = ?", "option_images = ?", "hash = ?"]
        params += [q["text"], jdumps(q["options"]), jdumps(q["correct"]), q["explanation"],
                   jdumps(q["images"]), jdumps(q["option_images"]), h]
    if "subject_id" in data or "subject_name" in data:
        sets.append("subject_id = ?")
        params.append(_subject_from(db, data))
    for flag in ("is_favorite", "is_bookmarked"):
        if flag in data:
            sets.append(f"{flag} = ?")
            params.append(1 if data[flag] else 0)
    if "note" in data:
        sets.append("note = ?")
        params.append(str(data["note"] or "")[:5000])
    if not sets:
        raise ApiError("Нет данных для обновления.")
    sets.append("updated_at = ?")
    params.append(now_iso())
    db.execute(f"UPDATE questions SET {', '.join(sets)} WHERE id = ?", params + [qid])
    return jsonify(question=serialize_question(owned_question(db, qid)))


@bp.delete("/<int:qid>")
@login_required
def delete_question(qid):
    db = get_db()
    owned_question(db, qid)
    db.execute("DELETE FROM questions WHERE id = ?", (qid,))
    return jsonify(ok=True)


@bp.post("/bulk")
@login_required
def bulk_action():
    """Массовые действия: delete | move | reset_stats | favorite | unfavorite."""
    db = get_db()
    data = body()
    ids = [int(i) for i in (data.get("ids") or []) if str(i).isdigit()]
    action = data.get("action")
    if not ids:
        raise ApiError("Не выбраны вопросы.")
    marks = ",".join("?" * len(ids))
    scope = f" WHERE user_id = ? AND id IN ({marks})"
    params = [g.uid] + ids
    with transaction(db):
        if action == "delete":
            n = db.execute("DELETE FROM questions" + scope, params).rowcount
        elif action == "move":
            sid = owned_subject(db, g.uid, int(data.get("subject_id") or 0))["id"]
            n = db.execute("UPDATE questions SET subject_id = ?" + scope, [sid] + params).rowcount
        elif action in ("favorite", "unfavorite"):
            n = db.execute("UPDATE questions SET is_favorite = ?" + scope, [1 if action == "favorite" else 0] + params).rowcount
        elif action == "reset_stats":
            n = db.execute(
                f"DELETE FROM question_stats WHERE user_id = ? AND question_id IN ({marks})", params
            ).rowcount
        else:
            raise ApiError("Неизвестное действие.")
    return jsonify(ok=True, affected=n)
