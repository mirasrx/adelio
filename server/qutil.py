"""Общие функции для вопросов: нормализация, хэш дублей, проверка, сохранение."""
import hashlib
import re

from .auth import ApiError
from .db import jdumps, jloads, now_iso

PALETTE = ["#4f46e5", "#7c3aed", "#2563eb", "#0891b2", "#059669", "#d97706", "#db2777", "#475569"]


def normalize(text):
    text = (text or "").lower().replace("ё", "е")
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


INLINE_IMG_RE = re.compile(r"\[\[img:(\d+)\]\]")


def inline_ids(*texts):
    """id картинок, вставленных внутрь текста (формулы): метки [[img:ID]]."""
    return {int(x) for t in texts for x in INLINE_IMG_RE.findall(t or "")}


def replace_inline(text, fn):
    """Заменяет метки [[img:ID]] результатом fn(id) (строка)."""
    return INLINE_IMG_RE.sub(lambda m: fn(int(m.group(1))), text or "")


def _img_id(v):
    try:
        v = int(v)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def question_hash(text, options, images=None, option_images=None):
    """Хэш для защиты от дублей. Для вопросов без картинок совпадает с прежней версией."""
    option_images = option_images or []
    opts = []
    for i, o in enumerate(options):
        img = option_images[i] if i < len(option_images) else None
        opts.append(normalize(o) + (f"#img{img}" if img else ""))
    key = normalize(text) + "||" + "|".join(sorted(opts))
    if images:
        key += "||img:" + ",".join(str(i) for i in images)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def clean_question(data, require_correct=True, db=None, uid=None):
    """Проверяет и нормализует вопрос из запроса.

    Пустые варианты (без текста и без картинки) отбрасываются, индексы правильных ответов пересчитываются.
    Возвращает dict: text, options, option_images, correct, explanation, images.
    """
    text = re.sub(r"[ \t]+", " ", str(data.get("text") or "")).strip()
    raw_opts = data.get("options") or []
    raw_imgs = data.get("option_images") or []
    images = []
    for i in data.get("images") or []:
        i = _img_id(i)
        if i and i not in images:
            images.append(i)
    options, option_images, remap = [], [], {}
    for i, o in enumerate(raw_opts):
        t = re.sub(r"\s+", " ", str(o or "")).strip()
        img = _img_id(raw_imgs[i]) if i < len(raw_imgs) else None
        if t or img:
            remap[i] = len(options)
            options.append(t)
            option_images.append(img)
    raw_correct = data.get("correct") or []
    if isinstance(raw_correct, int):
        raw_correct = [raw_correct]
    try:
        raw_correct = {int(c) for c in raw_correct}
    except (TypeError, ValueError):
        raise ApiError("Некорректный правильный ответ.")
    if any(c not in remap for c in raw_correct):
        raise ApiError("Правильный ответ указывает на пустой или несуществующий вариант.")
    correct = sorted(remap[c] for c in raw_correct)
    explanation = str(data.get("explanation") or "").strip()
    if not text and not images:
        raise ApiError("Добавьте текст вопроса или изображение.")
    if len(text) > 5000:
        raise ApiError("Текст вопроса слишком длинный.")
    if len(images) > 10:
        raise ApiError("Максимум 10 изображений в вопросе.")
    if len(options) < 2:
        raise ApiError("Нужно минимум два варианта ответа.")
    if len(options) > 12:
        raise ApiError("Максимум 12 вариантов ответа.")
    keys = [(normalize(o), option_images[i]) for i, o in enumerate(options)]
    if len(set(keys)) != len(keys):
        raise ApiError("Варианты ответа повторяются.")
    if require_correct and not correct:
        raise ApiError("Укажите правильный ответ.")
    if db is not None:
        from .images import owned_image_ids
        wanted = set(images) | {i for i in option_images if i} | inline_ids(text, explanation, *options)
        if wanted - owned_image_ids(db, uid, wanted):
            raise ApiError("Изображение не найдено — загрузите его заново.")
    if not any(option_images):
        option_images = []
    return {
        "text": text, "options": options, "option_images": option_images,
        "correct": correct, "explanation": explanation, "images": images,
    }


def get_or_create_subject(db, uid, name):
    name = (name or "").strip()[:120] or "Без предмета"
    row = db.execute("SELECT id FROM subjects WHERE user_id = ? AND name = ?", (uid, name)).fetchone()
    if row:
        return row["id"]
    count = db.execute("SELECT COUNT(*) FROM subjects WHERE user_id = ?", (uid,)).fetchone()[0]
    cur = db.execute(
        "INSERT INTO subjects(user_id, name, color, created_at) VALUES (?,?,?,?)",
        (uid, name, PALETTE[count % len(PALETTE)], now_iso()),
    )
    return cur.lastrowid


def owned_subject(db, uid, subject_id):
    row = db.execute("SELECT * FROM subjects WHERE id = ? AND user_id = ?", (subject_id, uid)).fetchone()
    if not row:
        raise ApiError("Предмет не найден.", 404)
    return row


def insert_question(db, uid, subject_id, q, extra=None, marks_uid=None):
    """Вставляет вопрос (dict из clean_question). Возвращает id или None, если это дубликат."""
    h = question_hash(q["text"], q["options"], q["images"], q["option_images"])
    if db.execute("SELECT 1 FROM questions WHERE user_id = ? AND hash = ?", (uid, h)).fetchone():
        return None
    extra = extra or {}
    ts = now_iso()
    cur = db.execute(
        """INSERT INTO questions(user_id, subject_id, text, options, correct, explanation, hash,
               images, option_images, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            uid, subject_id, q["text"], jdumps(q["options"]), jdumps(q["correct"]), q["explanation"], h,
            jdumps(q["images"]), jdumps(q["option_images"]), ts, ts,
        ),
    )
    qid = cur.lastrowid
    # личные отметки (избранное, заметка) того, кто добавляет вопрос — например, из резервной копии
    fav, bm, note = bool(extra.get("is_favorite")), bool(extra.get("is_bookmarked")), str(extra.get("note") or "")[:5000]
    if fav or bm or note:
        set_marks(db, marks_uid or uid, qid, is_favorite=fav, is_bookmarked=bm, note=note)
    return qid


# столбцы личных отметок текущего пользователя (подключаются через LEFT JOIN marks mk)
MARK_COLS = ("COALESCE(mk.is_favorite, 0) AS mk_favorite, COALESCE(mk.is_bookmarked, 0) AS mk_bookmarked,"
             " COALESCE(mk.note, '') AS mk_note")
MARK_JOIN = " LEFT JOIN marks mk ON mk.question_id = q.id AND mk.user_id = cur_uid()"
STATS_JOIN = " LEFT JOIN question_stats st ON st.question_id = q.id AND st.user_id = cur_uid()"


def set_marks(db, uid, qid, **values):
    """Меняет личные отметки пользователя к вопросу: is_favorite, is_bookmarked, note."""
    db.execute("INSERT OR IGNORE INTO marks(user_id, question_id) VALUES (?, ?)", (uid, qid))
    for key, val in values.items():
        if key in ("is_favorite", "is_bookmarked"):
            db.execute(f"UPDATE marks SET {key} = ? WHERE user_id = ? AND question_id = ?", (1 if val else 0, uid, qid))
        elif key == "note":
            db.execute("UPDATE marks SET note = ? WHERE user_id = ? AND question_id = ?", (str(val or "")[:5000], uid, qid))
    db.execute("DELETE FROM marks WHERE user_id = ? AND question_id = ? AND is_favorite = 0 AND is_bookmarked = 0"
               " AND note = ''", (uid, qid))


def serialize_question(row, with_stats=True):
    q = {
        "id": row["id"],
        "subject_id": row["subject_id"],
        "text": row["text"],
        "options": jloads(row["options"], []),
        "correct": jloads(row["correct"], []),
        "explanation": row["explanation"],
        "images": jloads(row["images"], []),
        "option_images": jloads(row["option_images"], []),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    keys = row.keys()
    mk = "mk_favorite" in keys
    q["is_favorite"] = bool(row["mk_favorite"]) if mk else False
    q["is_bookmarked"] = bool(row["mk_bookmarked"]) if mk else False
    q["note"] = row["mk_note"] if mk else ""
    if "subject_name" in keys:
        q["subject_name"] = row["subject_name"]
        q["subject_color"] = row["subject_color"]
    if with_stats and "times_answered" in keys:
        q["stats"] = {
            "times_answered": row["times_answered"] or 0,
            "times_correct": row["times_correct"] or 0,
            "times_wrong": row["times_wrong"] or 0,
            "streak": row["streak"] or 0,
            "in_mistakes": bool(row["in_mistakes"]),
            "last_correct": row["last_correct"],
        }
    return q


def record_answer(db, uid, attempt_id, question_id, subject_id, chosen, is_correct, required_streak):
    """Пишет ответ в журнал и обновляет статистику вопроса (в т.ч. «работу над ошибками»)."""
    ts = now_iso()
    db.execute(
        "INSERT INTO answer_log(user_id, attempt_id, question_id, subject_id, chosen, is_correct, answered_at) VALUES (?,?,?,?,?,?,?)",
        (uid, attempt_id, question_id, subject_id, jdumps(chosen), 1 if is_correct else 0, ts),
    )
    st = db.execute("SELECT * FROM question_stats WHERE question_id = ? AND user_id = ?", (question_id, uid)).fetchone()
    if not st:
        db.execute("INSERT INTO question_stats(question_id, user_id) VALUES (?, ?)", (question_id, uid))
        st = db.execute("SELECT * FROM question_stats WHERE question_id = ? AND user_id = ?", (question_id, uid)).fetchone()
    if is_correct:
        streak = st["streak"] + 1
        in_mistakes = st["in_mistakes"]
        removed = bool(in_mistakes and streak >= required_streak)
        if removed:
            in_mistakes = 0
        db.execute(
            """UPDATE question_stats SET times_answered = times_answered + 1, times_correct = times_correct + 1,
                   streak = ?, in_mistakes = ?, last_correct = 1, last_answered_at = ? WHERE question_id = ? AND user_id = ?""",
            (streak, in_mistakes, ts, question_id, uid),
        )
        return {"streak": streak, "in_mistakes": bool(in_mistakes), "removed_from_mistakes": removed}
    db.execute(
        """UPDATE question_stats SET times_answered = times_answered + 1, times_wrong = times_wrong + 1,
               streak = 0, in_mistakes = 1, last_correct = 0, last_answered_at = ? WHERE question_id = ? AND user_id = ?""",
        (ts, question_id, uid),
    )
    return {"streak": 0, "in_mistakes": True, "removed_from_mistakes": False}
