"""Импорт вопросов: распознавание файла -> предпросмотр -> сохранение."""
from flask import Blueprint, g, jsonify, request

from .auth import ApiError, editor_required, body
from .db import get_db, transaction
from .parsers import ParseError, parse_file, parse_text
from .images import store_image
from .qutil import clean_question, get_or_create_subject, insert_question, owned_subject, question_hash

bp = Blueprint("importer", __name__, url_prefix="/api/import")
MAX_ITEMS = 10000


def annotate_duplicates(db, uid, items):
    existing = {
        r["hash"]: r["name"]
        for r in db.execute(
            "SELECT q.hash, s.name FROM questions q JOIN subjects s ON s.id = q.subject_id WHERE q.user_id = ?", (uid,)
        )
    }
    seen = set()
    for it in items:
        h = question_hash(it["text"], it["options"], it.get("images"), it.get("option_images"))
        it["duplicate"] = None
        if h in existing:
            it["duplicate"] = f"Уже есть в базе (предмет «{existing[h]}»)"
        elif h in seen:
            it["duplicate"] = "Повторяется в этом файле"
        seen.add(h)
    return items


@bp.post("/parse")
@editor_required
def parse():
    db = get_db()
    try:
        if "file" in request.files:
            f = request.files["file"]
            data = f.read()
            items, fmt, notes = parse_file(f.filename, data, save_image=lambda blob: store_image(db, g.lib, blob))
            source = f.filename
        else:
            text = (body().get("text") or "").strip()
            if not text:
                raise ApiError("Вставьте текст с вопросами или выберите файл.")
            items, fmt, source, notes = parse_text(text), "Текст", "Вставленный текст", []
            if not items:
                raise ParseError("В тексте не найдено ни одного вопроса.")
    except ParseError as exc:
        raise ApiError(str(exc), 422)
    if len(items) > MAX_ITEMS:
        raise ApiError(f"Слишком много вопросов в одном файле (максимум {MAX_ITEMS}).", 413)
    annotate_duplicates(db, g.lib, items)
    summary = {
        "total": len(items),
        "ok": sum(1 for it in items if not it["warnings"] and not it["duplicate"]),
        "needs_answer": sum(1 for it in items if not it["correct"]),
        "warnings": sum(1 for it in items if it["warnings"]),
        "duplicates": sum(1 for it in items if it["duplicate"]),
    }
    subjects = sorted({it["subject"] for it in items if it.get("subject")})
    summary["images"] = sum(len(it.get("images") or []) + sum(1 for i in it.get("option_images") or [] if i) for it in items)
    return jsonify(items=items, format=fmt, source=source, summary=summary, file_subjects=subjects, notes=notes)


@bp.post("/commit")
@editor_required
def commit():
    """Сохраняет проверенные пользователем вопросы.

    body: {subject_id | subject_name, use_file_subjects: bool, items: [...]}
    """
    db = get_db()
    data = body()
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        raise ApiError("Нет вопросов для сохранения.")
    if len(items) > MAX_ITEMS:
        raise ApiError("Слишком много вопросов за один раз.", 413)

    # Сначала полная проверка — чтобы не сохранить половину
    cleaned, errors = [], []
    for i, it in enumerate(items, 1):
        try:
            cleaned.append((clean_question(it, db=db, uid=g.lib), (it.get("subject") or "").strip()))
        except ApiError as exc:
            errors.append(f"Вопрос №{i}: {exc.message}")
    if errors:
        raise ApiError("Исправьте ошибки перед сохранением:\n" + "\n".join(errors[:15]))

    added = skipped = 0
    with transaction(db):
        if data.get("subject_id"):
            default_sid = owned_subject(db, g.lib, int(data["subject_id"]))["id"]
        elif (data.get("subject_name") or "").strip():
            default_sid = get_or_create_subject(db, g.lib, data["subject_name"])
        else:
            raise ApiError("Выберите предмет или введите название нового.")
        cache = {}
        for q, subj in cleaned:
            sid = default_sid
            if data.get("use_file_subjects") and subj:
                if subj not in cache:
                    cache[subj] = get_or_create_subject(db, g.lib, subj)
                sid = cache[subj]
            if insert_question(db, g.lib, sid, q) is None:
                skipped += 1
            else:
                added += 1
    return jsonify(added=added, skipped=skipped, subject_id=default_sid)
