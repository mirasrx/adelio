"""Авторизация: регистрация, вход, выход, смена пароля, настройки пользователя."""
import os
import re
import time
from collections import defaultdict, deque
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, jdumps, jloads, now_iso

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_SETTINGS = {
    "exam_count": 30,
    "exam_minutes": 30,
    "shuffle_options": True,
    "mistakes_required_streak": 3,
    "funny_comments": True,
}

_fails = defaultdict(deque)  # ip -> времена неудачных попыток


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


@bp.app_errorhandler(ApiError)
def handle_api_error(exc):
    return jsonify(error=exc.message), exc.status


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = session.get("uid")
        if not uid:
            return jsonify(error="Требуется вход в систему."), 401
        user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not user or session.get("ver") != user["password_hash"][-12:]:
            session.clear()
            return jsonify(error="Сессия истекла. Войдите снова."), 401
        g.user = user
        g.uid = user["id"]
        return fn(*args, **kwargs)

    return wrapper


def user_settings(user=None):
    user = user or g.user
    s = dict(DEFAULT_SETTINGS)
    s.update(jloads(user["settings"], {}))
    return s


def public_user(user):
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "created_at": user["created_at"],
        "settings": user_settings(user),
    }


def _login(user):
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]
    session["ver"] = user["password_hash"][-12:]  # смена пароля завершает все сессии


def _rate_limited(ip):
    q = _fails[ip]
    now = time.time()
    while q and now - q[0] > 600:
        q.popleft()
    return len(q) >= 10


@bp.post("/register")
def register():
    # На публичном хостинге (wsgi.py) регистрация закрывается после создания первого аккаунта
    if os.environ.get("ADELIO_SINGLE_USER") == "1":
        if get_db().execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise ApiError("Регистрация закрыта: это личный сайт. Войдите в свой аккаунт.", 403)
    data = body()
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not name:
        raise ApiError("Укажите имя.")
    if not EMAIL_RE.match(email):
        raise ApiError("Некорректный e-mail.")
    if len(password) < 6:
        raise ApiError("Пароль должен содержать не менее 6 символов.")
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise ApiError("Пользователь с таким e-mail уже зарегистрирован.", 409)
    cur = db.execute(
        "INSERT INTO users(email, name, password_hash, settings, created_at) VALUES (?,?,?,?,?)",
        (email, name[:80], generate_password_hash(password), jdumps({}), now_iso()),
    )
    user = db.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
    _login(user)
    return jsonify(user=public_user(user)), 201


@bp.post("/login")
def login():
    ip = request.remote_addr or "?"
    if _rate_limited(ip):
        raise ApiError("Слишком много неудачных попыток. Подождите 10 минут.", 429)
    data = body()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        _fails[ip].append(time.time())
        raise ApiError("Неверный e-mail или пароль.", 401)
    _fails.pop(ip, None)
    _login(user)
    return jsonify(user=public_user(user))


@bp.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.get("/me")
def me():
    uid = session.get("uid")
    if not uid:
        return jsonify(user=None)
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not user or session.get("ver") != user["password_hash"][-12:]:
        session.clear()
        return jsonify(user=None)
    return jsonify(user=public_user(user))


@bp.put("/password")
@login_required
def change_password():
    data = body()
    if not check_password_hash(g.user["password_hash"], data.get("current") or ""):
        raise ApiError("Текущий пароль указан неверно.")
    new = data.get("new") or ""
    if len(new) < 6:
        raise ApiError("Новый пароль должен содержать не менее 6 символов.")
    db = get_db()
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.uid))
    user = db.execute("SELECT * FROM users WHERE id = ?", (g.uid,)).fetchone()
    _login(user)
    return jsonify(ok=True)


@bp.put("/profile")
@login_required
def update_profile():
    data = body()
    db = get_db()
    name = (data.get("name") or g.user["name"]).strip()[:80]
    settings = user_settings()
    incoming = data.get("settings") or {}
    for key, default in DEFAULT_SETTINGS.items():
        if key in incoming:
            val = incoming[key]
            if isinstance(default, bool):
                settings[key] = bool(val)
            else:
                try:
                    settings[key] = max(1, min(int(val), 1000))
                except (TypeError, ValueError):
                    raise ApiError("Некорректное значение настройки.")
    settings["mistakes_required_streak"] = max(1, min(settings["mistakes_required_streak"], 10))
    db.execute("UPDATE users SET name = ?, settings = ? WHERE id = ?", (name or g.user["name"], jdumps(settings), g.uid))
    user = db.execute("SELECT * FROM users WHERE id = ?", (g.uid,)).fetchone()
    return jsonify(user=public_user(user))
