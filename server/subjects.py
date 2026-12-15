"""Предметы / дисциплины."""
import re

from flask import Blueprint, g, jsonify

from .auth import ApiError, editor_required, body, login_required
from .db import get_db, now_iso
from .qutil import PALETTE, owned_subject

bp = Blueprint("subjects", __name__, url_prefix="/api/subjects")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def subjects_with_stats(db, uid):
    rows = db.execute(
        """SELECT s.*,
                  COUNT(q.id) AS question_count,
                  SUM(CASE WHEN st.times_answered > 0 THEN 1 ELSE 0 END) AS answered_count,
                  SUM(CASE WHEN st.last_correct = 1 THEN 1 ELSE 0 END) AS mastered_count,
                  SUM(CASE WHEN st.in_mistakes = 1 THEN 1 ELSE 0 END) AS mistakes_count,
                  SUM(COALESCE(st.times_correct, 0)) AS total_correct,
                  SUM(COALESCE(st.times_answered, 0)) AS total_answered
             FROM subjects s
             LEFT JOIN questions q ON q.subject_id = s.id
             LEFT JOIN question_stats st ON st.question_id = q.id AND st.user_id = cur_uid()
            WHERE s.user_id = ?
            GROUP BY s.id
            ORDER BY s.name COLLATE NOCASE""",
        (uid,),
    ).fetchall()
    out = []
    for r in rows:
        qc = r["question_count"] or 0
        ta = r["total_answered"] or 0
        out.append({
            "id": r["id"],
            "name": r["name"],
            "description": r["description"],
            "color": r["color"],
            "created_at": r["created_at"],
            "question_count": qc,
            "answered_count": r["answered_count"] or 0,
            "mastered_count": r["mastered_count"] or 0,
            "mistakes_count": r["mistakes_count"] or 0,
            "accuracy": round(100 * (r["total_correct"] or 0) / ta, 1) if ta else None,
            "progress": round(100 * (r["mastered_count"] or 0) / qc, 1) if qc else 0,
        })
    return out


@bp.get("")
@login_required
def list_subjects():
    return jsonify(subjects=subjects_with_stats(get_db(), g.lib))


def _validate(data, partial=False):
    name = (data.get("name") or "").strip()
    if not partial or "name" in data:
        if not name:
            raise ApiError("Название предмета не может быть пустым.")
        if len(name) > 120:
            raise ApiError("Название слишком длинное.")
    color = data.get("color")
    if color is not None and not COLOR_RE.match(str(color)):
        raise ApiError("Некорректный цвет.")
    return name, color, (data.get("description") or "").strip()[:500]


@bp.post("")
@editor_required
def create_subject():
    db = get_db()
    name, color, desc = _validate(body())
    if db.execute("SELECT 1 FROM subjects WHERE user_id = ? AND name = ?", (g.lib, name)).fetchone():
        raise ApiError("Предмет с таким названием уже существует.", 409)
    if not color:
        count = db.execute("SELECT COUNT(*) FROM subjects WHERE user_id = ?", (g.lib,)).fetchone()[0]
        color = PALETTE[count % len(PALETTE)]
    cur = db.execute(
        "INSERT INTO subjects(user_id, name, description, color, created_at) VALUES (?,?,?,?,?)",
        (g.lib, name, desc, color, now_iso()),
    )
    return jsonify(id=cur.lastrowid), 201


@bp.put("/<int:sid>")
@editor_required
def update_subject(sid):
    db = get_db()
    subj = owned_subject(db, g.lib, sid)
    data = body()
    name, color, desc = _validate(data, partial=True)
    name = name or subj["name"]
    if name != subj["name"] and db.execute(
        "SELECT 1 FROM subjects WHERE user_id = ? AND name = ? AND id != ?", (g.lib, name, sid)
    ).fetchone():
        raise ApiError("Предмет с таким названием уже существует.", 409)
    db.execute(
        "UPDATE subjects SET name = ?, description = ?, color = ? WHERE id = ?",
        (name, desc if "description" in data else subj["description"], color or subj["color"], sid),
    )
    return jsonify(ok=True)


@bp.delete("/<int:sid>")
@editor_required
def delete_subject(sid):
    db = get_db()
    owned_subject(db, g.lib, sid)
    db.execute("DELETE FROM subjects WHERE id = ?", (sid,))  # вопросы удаляются каскадно
    return jsonify(ok=True)
