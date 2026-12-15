"""Прохождение тестов: режимы «Обучение», «Экзамен», «Работа над ошибками»."""
import random
import re
import time

from flask import Blueprint, g, jsonify, request

from .auth import ApiError, body, login_required, user_settings
from .db import get_db, jdumps, jloads, now_iso, transaction
from .questions import FILTERS
from .qutil import MARK_COLS, MARK_JOIN, STATS_JOIN, record_answer

bp = Blueprint("attempts", __name__, url_prefix="/api/attempts")

LABEL_OPT_RE = re.compile(r"^\s*[A-Ha-hА-Жа-жСс]\s*[).;:]?\s*$")
MODES = {"learn": "Обучение", "exam": "Экзамен", "mistakes": "Работа над ошибками"}
TICK_CAP = 90  # сек.: максимум, засчитываемый между двумя «пингами» клиента (закрытая вкладка не «съедает» время)


def grade(score):
    if score is None:
        return None
    if score >= 90:
        return {"mark": 5, "label": "Отлично"}
    if score >= 75:
        return {"mark": 4, "label": "Хорошо"}
    if score >= 60:
        return {"mark": 3, "label": "Удовлетворительно"}
    return {"mark": 2, "label": "Неудовлетворительно"}


def load_attempt(db, aid):
    row = db.execute("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (aid, g.uid)).fetchone()
    if not row:
        raise ApiError("Тест не найден.", 404)
    return row


def load_questions(db, ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = db.execute(
        f"""SELECT q.*, s.name AS subject_name, st.times_wrong, st.streak, st.in_mistakes, {MARK_COLS}
              FROM questions q JOIN subjects s ON s.id = q.subject_id
              {STATS_JOIN} {MARK_JOIN}
             WHERE q.user_id = ? AND q.id IN ({marks})""",
        [g.lib] + list(ids),
    ).fetchall()
    return {r["id"]: r for r in rows}


def tick(db, att):
    """Учитывает прошедшее время. Возвращает elapsed_sec."""
    now = time.time()
    elapsed = att["elapsed_sec"]
    if att["status"] == "in_progress":
        if att["last_seen_at"]:
            elapsed += int(round(min(max(now - att["last_seen_at"], 0), TICK_CAP)))
        db.execute("UPDATE attempts SET elapsed_sec = ?, last_seen_at = ? WHERE id = ?", (elapsed, now, att["id"]))
    return elapsed


def is_expired(att, elapsed):
    return att["mode"] == "exam" and att["time_limit_sec"] > 0 and elapsed >= att["time_limit_sec"]


def summary(row):
    return {
        "id": row["id"],
        "mode": row["mode"],
        "mode_label": MODES.get(row["mode"], row["mode"]),
        "title": row["title"],
        "status": row["status"],
        "total": row["total"],
        "answered": len(jloads(row["answers"], {})),
        "current_index": row["current_index"],
        "correct_count": row["correct_count"],
        "wrong_count": row["wrong_count"],
        "skipped_count": row["skipped_count"],
        "score": row["score"],
        "grade": grade(row["score"]),
        "elapsed_sec": row["elapsed_sec"],
        "time_limit_sec": row["time_limit_sec"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


# --------------------------------------------------------------------------- создание
@bp.post("")
@login_required
def create_attempt():
    return jsonify(id=create_from(get_db(), body())), 201


def create_from(db, data):
    settings = user_settings()
    mode = data.get("mode")
    if mode not in MODES:
        raise ApiError("Неизвестный режим тестирования.")
    subject_ids = [int(s) for s in (data.get("subject_ids") or []) if str(s).isdigit()]
    explicit_ids = [int(s) for s in (data.get("question_ids") or []) if str(s).isdigit()]
    source = "mistakes" if mode == "mistakes" else data.get("source", "all")

    where = ["q.user_id = ?"]
    params = [g.lib]
    if explicit_ids:
        where.append(f"q.id IN ({','.join('?' * len(explicit_ids))})")
        params += explicit_ids
    else:
        if subject_ids:
            where.append(f"q.subject_id IN ({','.join('?' * len(subject_ids))})")
            params += subject_ids
        if source in FILTERS:
            where.append(FILTERS[source])
    rows = db.execute(
        "SELECT q.id, q.correct FROM questions q" + STATS_JOIN + MARK_JOIN + " WHERE "
        + " AND ".join(where) + " ORDER BY q.id",
        params,
    ).fetchall()
    if not rows:
        if mode == "mistakes":
            raise ApiError("Ошибок нет — работать не над чем. Отличная работа! 🎉", 404)
        raise ApiError("Нет вопросов, подходящих под выбранные условия.", 404)

    ids = [r["id"] for r in rows]
    shuffle_q = True if mode == "exam" else bool(data.get("shuffle_questions", mode == "mistakes"))
    shuffle_o = bool(data.get("shuffle_options", settings["shuffle_options"] if mode == "exam" else False))
    if shuffle_q:
        random.shuffle(ids)
    try:
        count = int(data.get("count") or 0)
    except (TypeError, ValueError):
        raise ApiError("Некорректное количество вопросов.")
    if count > 0:
        if not shuffle_q:  # случайная выборка, но в исходном порядке
            keep = set(random.sample(ids, min(count, len(ids))))
            ids = [i for i in ids if i in keep]
        ids = ids[:count]

    opts_of = {
        r[0]: jloads(r[1], [])
        for r in db.execute(f"SELECT id, options FROM questions WHERE id IN ({','.join('?' * len(ids))})", ids)
    }
    items = []
    for qid in ids:
        opts = opts_of.get(qid, [])
        order = list(range(len(opts)))
        # варианты-подписи к рисунку («A)», «В)», «3») не перемешиваем, чтобы буквы кнопок совпадали с рисунком
        labels_only = opts and all(LABEL_OPT_RE.match(o or "") for o in opts)
        if shuffle_o and not labels_only:
            random.shuffle(order)
        items.append({"qid": qid, "order": order})

    time_limit = 0
    if mode == "exam":
        try:
            minutes = int(data.get("time_limit_min") if data.get("time_limit_min") is not None else settings["exam_minutes"])
        except (TypeError, ValueError):
            raise ApiError("Некорректное время экзамена.")
        time_limit = max(0, min(minutes, 600)) * 60

    if explicit_ids and data.get("title"):
        title = str(data["title"])[:150]
    else:
        names = [r["name"] for r in db.execute(
            f"SELECT name FROM subjects WHERE user_id = ? AND id IN ({','.join('?' * len(subject_ids))})",
            [g.lib] + subject_ids,
        )] if subject_ids else []
        scope = names[0] if len(names) == 1 else (f"{len(names)} предмета(ов)" if names else "Все предметы")
        title = f"{MODES[mode]} · {scope}"

    cur = db.execute(
        """INSERT INTO attempts(user_id, mode, title, items, settings, time_limit_sec, total, started_at, last_seen_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            g.uid, mode, title, jdumps(items),
            jdumps({"shuffle_questions": shuffle_q, "shuffle_options": shuffle_o, "source": source,
                    "subject_ids": subject_ids, "required_streak": settings["mistakes_required_streak"]}),
            time_limit, len(items), now_iso(), time.time(),
        ),
    )
    return cur.lastrowid


# --------------------------------------------------------------------------- состояние
def build_state(db, att, elapsed):
    items = jloads(att["items"], [])
    answers = jloads(att["answers"], {})
    flags = jloads(att["flags"], {})
    qmap = load_questions(db, [it["qid"] for it in items])
    reveal = att["mode"] != "exam" or att["status"] == "finished"
    questions = []
    for it in items:
        q = qmap.get(it["qid"])
        if not q:
            continue  # вопрос удалён из базы
        opts = jloads(q["options"], [])
        oimgs = jloads(q["option_images"], [])
        order = [i for i in it["order"] if i < len(opts)]
        if len(order) != len(opts):  # вопрос отредактировали после начала теста
            order = list(range(len(opts)))
        correct = jloads(q["correct"], [])
        chosen = answers.get(str(q["id"]))
        entry = {
            "qid": q["id"],
            "text": q["text"],
            "images": jloads(q["images"], []),
            "subject_name": q["subject_name"],
            "options": [{"idx": i, "text": opts[i], "image": oimgs[i] if i < len(oimgs) else None} for i in order],
            "multi": len(correct) > 1,
            "answer": chosen,
            "flagged": bool(flags.get(str(q["id"]))),
            "is_favorite": bool(q["mk_favorite"]),
            "is_bookmarked": bool(q["mk_bookmarked"]),
            "note": q["mk_note"],
        }
        if reveal and chosen is not None:
            entry["feedback"] = {
                "correct": correct,
                "is_correct": sorted(chosen) == sorted(correct),
                "explanation": q["explanation"],
                "times_wrong": q["times_wrong"] or 0,
                "streak": q["streak"] or 0,
                "in_mistakes": bool(q["in_mistakes"]),
            }
        questions.append(entry)
    state = summary(att)
    state.update(
        elapsed_sec=elapsed,
        remaining_sec=max(0, att["time_limit_sec"] - elapsed) if att["time_limit_sec"] else None,
        questions=questions,
        total=len(questions),
        required_streak=jloads(att["settings"], {}).get("required_streak", 3),
    )
    return state


@bp.get("")
@login_required
def list_attempts():
    db = get_db()
    status = request.args.get("status")
    limit = max(1, min(int(request.args.get("limit", 50)), 500))
    sql = "SELECT * FROM attempts WHERE user_id = ?"
    params = [g.uid]
    if status in ("in_progress", "finished"):
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY COALESCE(finished_at, started_at) DESC LIMIT ?"
    rows = db.execute(sql, params + [limit]).fetchall()
    return jsonify(items=[summary(r) for r in rows])


@bp.get("/<int:aid>")
@login_required
def get_attempt(aid):
    db = get_db()
    with transaction(db):
        att = load_attempt(db, aid)
        elapsed = tick(db, att)
        if att["status"] == "in_progress" and is_expired(att, elapsed):
            finish_attempt(db, att, elapsed)
        att = load_attempt(db, aid)
    return jsonify(attempt=build_state(db, att, att["elapsed_sec"]))


# --------------------------------------------------------------------------- ответы
@bp.post("/<int:aid>/answer")
@login_required
def answer(aid):
    db = get_db()
    data = body()
    with transaction(db):
        att = load_attempt(db, aid)
        if att["status"] != "in_progress":
            raise ApiError("Тест уже завершён.", 409)
        elapsed = tick(db, att)
        if is_expired(att, elapsed):
            finish_attempt(db, att, elapsed)
            raise ApiError("Время экзамена истекло — тест завершён.", 409)
        try:
            qid = int(data.get("qid"))
        except (TypeError, ValueError):
            raise ApiError("Не указан вопрос.")
        items = jloads(att["items"], [])
        if qid not in {it["qid"] for it in items}:
            raise ApiError("Вопрос не относится к этому тесту.")
        q = load_questions(db, [qid]).get(qid)
        if not q:
            raise ApiError("Вопрос был удалён из базы.", 404)
        opts = jloads(q["options"], [])
        try:
            chosen = sorted({int(c) for c in (data.get("chosen") or [])})
        except (TypeError, ValueError):
            raise ApiError("Некорректный ответ.")
        if any(c < 0 or c >= len(opts) for c in chosen):
            raise ApiError("Некорректный вариант ответа.")
        answers = jloads(att["answers"], {})
        if chosen:
            answers[str(qid)] = chosen
        else:
            answers.pop(str(qid), None)
        cur_idx = next((i for i, it in enumerate(items) if it["qid"] == qid), att["current_index"])
        db.execute("UPDATE attempts SET answers = ?, current_index = ? WHERE id = ?", (jdumps(answers), cur_idx, aid))

        if att["mode"] == "exam" or not chosen:
            return jsonify(ok=True, answered=len(answers))

        correct = jloads(q["correct"], [])
        ok = chosen == sorted(correct)
        required = jloads(att["settings"], {}).get("required_streak", 3)
        st = record_answer(db, g.uid, aid, qid, q["subject_id"], chosen, ok, required)
        times_wrong = db.execute("SELECT times_wrong FROM question_stats WHERE question_id = ? AND user_id = ?",
                                 (qid, g.uid)).fetchone()[0]
    return jsonify(
        ok=True,
        answered=len(answers),
        feedback={
            "correct": correct,
            "is_correct": ok,
            "explanation": q["explanation"],
            "times_wrong": times_wrong,
            "streak": st["streak"],
            "in_mistakes": st["in_mistakes"],
            "removed_from_mistakes": st["removed_from_mistakes"],
        },
    )


@bp.post("/<int:aid>/progress")
@login_required
def progress(aid):
    """Сохраняет позицию, отметки «вернуться позже» и время (пинг)."""
    db = get_db()
    data = body()
    with transaction(db):
        att = load_attempt(db, aid)
        if att["status"] != "in_progress":
            return jsonify(status=att["status"])
        elapsed = tick(db, att)
        if "current_index" in data:
            idx = max(0, min(int(data["current_index"] or 0), max(att["total"] - 1, 0)))
            db.execute("UPDATE attempts SET current_index = ? WHERE id = ?", (idx, aid))
        if isinstance(data.get("flag"), dict):
            flags = jloads(att["flags"], {})
            qid = str(data["flag"].get("qid"))
            if data["flag"].get("value"):
                flags[qid] = True
            else:
                flags.pop(qid, None)
            db.execute("UPDATE attempts SET flags = ? WHERE id = ?", (jdumps(flags), aid))
        if is_expired(att, elapsed):
            finish_attempt(db, att, elapsed)
            return jsonify(status="finished", elapsed_sec=elapsed, remaining_sec=0)
    remaining = max(0, att["time_limit_sec"] - elapsed) if att["time_limit_sec"] else None
    return jsonify(status="in_progress", elapsed_sec=elapsed, remaining_sec=remaining)


# --------------------------------------------------------------------------- завершение и результаты
def finish_attempt(db, att, elapsed):
    items = jloads(att["items"], [])
    answers = jloads(att["answers"], {})
    qmap = load_questions(db, [it["qid"] for it in items])
    required = jloads(att["settings"], {}).get("required_streak", 3)
    correct_n = wrong_n = skipped_n = total = 0
    for it in items:
        q = qmap.get(it["qid"])
        if not q:
            continue
        total += 1
        chosen = answers.get(str(q["id"]))
        if not chosen:
            skipped_n += 1
            continue
        ok = sorted(chosen) == sorted(jloads(q["correct"], []))
        if ok:
            correct_n += 1
        else:
            wrong_n += 1
        if att["mode"] == "exam":  # в остальных режимах статистика пишется сразу при ответе
            record_answer(db, g.uid, att["id"], q["id"], q["subject_id"], chosen, ok, required)
    score = round(100 * correct_n / total, 1) if total else 0
    db.execute(
        """UPDATE attempts SET status = 'finished', finished_at = ?, elapsed_sec = ?, total = ?,
               correct_count = ?, wrong_count = ?, skipped_count = ?, score = ? WHERE id = ?""",
        (now_iso(), elapsed, total, correct_n, wrong_n, skipped_n, score, att["id"]),
    )


@bp.post("/<int:aid>/finish")
@login_required
def finish(aid):
    db = get_db()
    with transaction(db):
        att = load_attempt(db, aid)
        if att["status"] == "in_progress":
            elapsed = tick(db, att)
            finish_attempt(db, att, elapsed)
    return jsonify(ok=True, id=aid)


@bp.get("/<int:aid>/result")
@login_required
def result(aid):
    db = get_db()
    att = load_attempt(db, aid)
    if att["status"] != "finished":
        raise ApiError("Тест ещё не завершён.", 409)
    items = jloads(att["items"], [])
    answers = jloads(att["answers"], {})
    qmap = load_questions(db, [it["qid"] for it in items])
    review = []
    for n, it in enumerate(items, 1):
        q = qmap.get(it["qid"])
        if not q:
            continue
        correct = jloads(q["correct"], [])
        chosen = answers.get(str(q["id"])) or []
        status = "skipped" if not chosen else ("correct" if sorted(chosen) == sorted(correct) else "wrong")
        review.append({
            "n": n,
            "qid": q["id"],
            "text": q["text"],
            "images": jloads(q["images"], []),
            "option_images": jloads(q["option_images"], []),
            "subject_name": q["subject_name"],
            "options": jloads(q["options"], []),
            "chosen": chosen,
            "correct": correct,
            "status": status,
            "explanation": q["explanation"],
            "is_favorite": bool(q["mk_favorite"]),
            "is_bookmarked": bool(q["mk_bookmarked"]),
        })
    return jsonify(result=summary(att), review=review)


@bp.post("/<int:aid>/retry")
@login_required
def retry(aid):
    """Новый тест из вопросов, на которые ответили неверно или пропустили."""
    db = get_db()
    att = load_attempt(db, aid)
    if att["status"] != "finished":
        raise ApiError("Тест ещё не завершён.", 409)
    data = body()
    items = jloads(att["items"], [])
    answers = jloads(att["answers"], {})
    qmap = load_questions(db, [it["qid"] for it in items])
    only_wrong = data.get("only_wrong", True)
    ids = []
    for it in items:
        q = qmap.get(it["qid"])
        if not q:
            continue
        chosen = answers.get(str(q["id"]))
        if not only_wrong or not chosen or sorted(chosen) != sorted(jloads(q["correct"], [])):
            ids.append(q["id"])
    if not ids:
        raise ApiError("Ошибок в этом тесте нет — повторять нечего! 🎉", 404)
    mode = data.get("mode") if data.get("mode") in MODES else "learn"
    sett = jloads(att["settings"], {})
    payload = {
        "mode": mode,
        "question_ids": ids,
        "title": f"{MODES[mode]} · {'ошибки' if only_wrong else 'повтор'}: {att['title']}",
        "shuffle_questions": True,
        "shuffle_options": sett.get("shuffle_options", False),
        "time_limit_min": max(1, att["time_limit_sec"] * len(ids) // max(att["total"], 1) // 60) if mode == "exam" and att["time_limit_sec"] else data.get("time_limit_min"),
        "source": "all",
    }
    return jsonify(id=create_from(db, payload)), 201


@bp.delete("/<int:aid>")
@login_required
def delete_attempt(aid):
    db = get_db()
    load_attempt(db, aid)
    db.execute("DELETE FROM attempts WHERE id = ?", (aid,))
    return jsonify(ok=True)
