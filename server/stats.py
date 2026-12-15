"""Сводка для личного кабинета и аналитика."""
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request

from .attempts import summary
from .auth import login_required
from .db import get_db, jloads
from .subjects import subjects_with_stats

bp = Blueprint("stats", __name__, url_prefix="/api/stats")


def _totals(db, uid):
    r = db.execute(
        """SELECT COUNT(q.id) AS questions,
                  SUM(CASE WHEN st.times_answered > 0 THEN 1 ELSE 0 END) AS answered,
                  SUM(CASE WHEN st.last_correct = 1 THEN 1 ELSE 0 END) AS mastered,
                  SUM(CASE WHEN st.in_mistakes = 1 THEN 1 ELSE 0 END) AS mistakes,
                  SUM(COALESCE(mk.is_favorite, 0)) AS favorites,
                  SUM(COALESCE(mk.is_bookmarked, 0)) AS bookmarks
             FROM questions q
             LEFT JOIN question_stats st ON st.question_id = q.id AND st.user_id = ?
             LEFT JOIN marks mk ON mk.question_id = q.id AND mk.user_id = ?
            WHERE q.user_id = ?""",
        (uid, uid, g.lib),
    ).fetchone()
    a = db.execute(
        """SELECT COUNT(*) AS tests, AVG(score) AS avg_score, SUM(elapsed_sec) AS time_spent
             FROM attempts WHERE user_id = ? AND status = 'finished'""",
        (uid,),
    ).fetchone()
    log = db.execute(
        "SELECT COUNT(*) AS n, SUM(is_correct) AS ok FROM answer_log WHERE user_id = ?", (uid,)
    ).fetchone()
    questions = r["questions"] or 0
    return {
        "questions": questions,
        "answered": r["answered"] or 0,
        "mastered": r["mastered"] or 0,
        "mistakes": r["mistakes"] or 0,
        "favorites": r["favorites"] or 0,
        "bookmarks": r["bookmarks"] or 0,
        "tests": a["tests"] or 0,
        "avg_score": round(a["avg_score"], 1) if a["avg_score"] is not None else None,
        "time_spent_sec": a["time_spent"] or 0,
        "answers_total": log["n"] or 0,
        "accuracy": round(100 * (log["ok"] or 0) / log["n"], 1) if log["n"] else None,
        "progress": round(100 * (r["mastered"] or 0) / questions, 1) if questions else 0,
        "coverage": round(100 * (r["answered"] or 0) / questions, 1) if questions else 0,
    }


def _streak_days(db, uid):
    days = {r[0] for r in db.execute(
        "SELECT DISTINCT substr(answered_at, 1, 10) FROM answer_log WHERE user_id = ?", (uid,)
    )}
    d = date.today()
    if d.isoformat() not in days:
        d -= timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


@bp.get("/overview")
@login_required
def overview():
    db = get_db()
    recent = db.execute(
        "SELECT * FROM attempts WHERE user_id = ? AND status = 'finished' ORDER BY finished_at DESC LIMIT 6",
        (g.uid,),
    ).fetchall()
    unfinished = db.execute(
        "SELECT * FROM attempts WHERE user_id = ? AND status = 'in_progress' ORDER BY started_at DESC LIMIT 5",
        (g.uid,),
    ).fetchall()
    totals = _totals(db, g.uid)
    totals["streak_days"] = _streak_days(db, g.uid)
    return jsonify(
        totals=totals,
        recent=[summary(r) for r in recent],
        unfinished=[summary(r) for r in unfinished],
        subjects=subjects_with_stats(db, g.lib),
    )


@bp.get("/analytics")
@login_required
def analytics():
    db = get_db()
    try:
        days = max(7, min(int(request.args.get("days", 30)), 365))
    except ValueError:
        days = 30
    start = date.today() - timedelta(days=days - 1)
    start_s = start.isoformat()

    by_day_tests = {
        r["d"]: r for r in db.execute(
            """SELECT substr(finished_at, 1, 10) AS d, COUNT(*) AS tests, AVG(score) AS avg_score
                 FROM attempts WHERE user_id = ? AND status = 'finished' AND finished_at >= ?
                GROUP BY d""",
            (g.uid, start_s),
        )
    }
    by_day_answers = {
        r["d"]: r for r in db.execute(
            """SELECT substr(answered_at, 1, 10) AS d, COUNT(*) AS n, SUM(is_correct) AS ok
                 FROM answer_log WHERE user_id = ? AND answered_at >= ? GROUP BY d""",
            (g.uid, start_s),
        )
    }
    # Накопительная динамика: сколько разных вопросов освоено (хотя бы раз отвечено верно) к концу дня
    first_correct = db.execute(
        """SELECT substr(MIN(answered_at), 1, 10) AS d FROM answer_log
            WHERE user_id = ? AND is_correct = 1 GROUP BY question_id""",
        (g.uid,),
    ).fetchall()
    fc_dates = sorted(r["d"] for r in first_correct)
    daily = []
    cum_idx = 0
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        while cum_idx < len(fc_dates) and fc_dates[cum_idx] <= d:
            cum_idx += 1
        t = by_day_tests.get(d)
        a = by_day_answers.get(d)
        daily.append({
            "date": d,
            "tests": t["tests"] if t else 0,
            "avg_score": round(t["avg_score"], 1) if t and t["avg_score"] is not None else None,
            "answers": a["n"] if a else 0,
            "accuracy": round(100 * (a["ok"] or 0) / a["n"], 1) if a and a["n"] else None,
            "learned_total": cum_idx,
        })

    subjects = []
    for r in db.execute(
        """SELECT s.id, s.name, s.color, COUNT(l.id) AS n, SUM(l.is_correct) AS ok
             FROM subjects s LEFT JOIN answer_log l ON l.subject_id = s.id AND l.user_id = ?
            WHERE s.user_id = ? GROUP BY s.id ORDER BY s.name COLLATE NOCASE""",
        (g.uid, g.lib),
    ):
        subjects.append({
            "id": r["id"], "name": r["name"], "color": r["color"], "answers": r["n"],
            "accuracy": round(100 * (r["ok"] or 0) / r["n"], 1) if r["n"] else None,
        })

    def qrows(sql, params):
        out = []
        for r in db.execute(sql, params):
            out.append({
                "id": r["id"], "text": r["text"], "subject_name": r["subject_name"],
                "times_answered": r["times_answered"], "times_wrong": r["times_wrong"],
                "error_rate": round(100 * r["times_wrong"] / r["times_answered"], 1) if r["times_answered"] else 0,
                "in_mistakes": bool(r["in_mistakes"]),
            })
        return out

    base = """SELECT q.id, q.text, s.name AS subject_name, st.times_answered, st.times_wrong, st.in_mistakes
                FROM question_stats st JOIN questions q ON q.id = st.question_id JOIN subjects s ON s.id = q.subject_id
               WHERE st.user_id = ? AND st.times_wrong > 0"""
    hardest = qrows(base + " AND st.times_answered >= 2 ORDER BY 1.0 * st.times_wrong / st.times_answered DESC, st.times_wrong DESC LIMIT 10", (g.uid,))
    most_wrong = qrows(base + " ORDER BY st.times_wrong DESC, st.times_answered ASC LIMIT 10", (g.uid,))

    modes = [dict(r) for r in db.execute(
        """SELECT mode, COUNT(*) AS tests, ROUND(AVG(score), 1) AS avg_score
             FROM attempts WHERE user_id = ? AND status = 'finished' GROUP BY mode""",
        (g.uid,),
    )]
    scores = [
        {"id": r["id"], "date": r["finished_at"], "score": r["score"], "mode": r["mode"], "title": r["title"]}
        for r in db.execute(
            """SELECT id, finished_at, score, mode, title FROM attempts
                WHERE user_id = ? AND status = 'finished' ORDER BY finished_at DESC LIMIT 30""",
            (g.uid,),
        )
    ][::-1]
    totals = _totals(db, g.uid)
    totals["streak_days"] = _streak_days(db, g.uid)
    return jsonify(
        totals=totals, daily=daily, subjects=subjects, hardest=hardest,
        most_wrong=most_wrong, modes=modes, scores=scores, days=days,
    )
