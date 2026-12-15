"""Авторизация: регистрация, вход, выход, смена пароля, настройки пользователя."""
import re
import time
from collections import defaultdict, deque
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, jdumps, jloads, new_invite_code, now_iso

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

ROLES = ("admin", "editor", "student")  # администратор / редактор тестов / ученик
EDIT_ROLES = ("admin", "editor")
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
        g.is_admin = user["role"] == "admin"
        g.can_edit = user["role"] in EDIT_ROLES
        g.lib = library_owner(get_db()) or g.uid  # чьи тесты видят все
        return fn(*args, **kwargs)

    return wrapper


def library_owner(db):
    row = db.execute("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def require_admin():
    """Управлять пользователями и восстанавливать копии может только администратор."""
    if not g.get("is_admin"):
        raise ApiError("Это действие доступно только администратору сайта.", 403)


def require_editor():
    """Изменять общий банк тестов могут администратор и редакторы."""
    if not g.get("can_edit"):
        raise ApiError("Изменять тесты могут только администратор и редакторы сайта.", 403)


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        require_admin()
        return fn(*args, **kwargs)

    return login_required(wrapper)


def editor_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        require_editor()
        return fn(*args, **kwargs)

    return login_required(wrapper)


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
        "role": user["role"],
        "is_admin": user["role"] == "admin",
        "can_edit": user["role"] in EDIT_ROLES,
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


def invite_code(db):
    row = db.execute("SELECT value FROM meta WHERE key = 'invite_code'").fetchone()
    if row and row["value"]:
        return row["value"]
    code = new_invite_code()
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('invite_code', ?)", (code,))
    return code


def invite_enabled(db):
    """Регистрация только по коду — включает администратор (по умолчанию регистрация открыта)."""
    row = db.execute("SELECT value FROM meta WHERE key = 'invite_required'").fetchone()
    return bool(row and row["value"] == "1")


def _norm_code(code):
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


@bp.get("/signup-info")
def signup_info():
    db = get_db()
    has_users = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
    return jsonify(invite_required=has_users and invite_enabled(db), first=not has_users)


@bp.post("/register")
def register():
    """Первый аккаунт становится администратором; остальные регистрируются по коду-приглашению."""
    db = get_db()
    data = body()
    first = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
    if not first and invite_enabled(db):
        ip = request.remote_addr or "?"
        if _rate_limited(ip):
            raise ApiError("Слишком много неудачных попыток. Подождите 10 минут.", 429)
        if not _norm_code(data.get("invite")) or _norm_code(data.get("invite")) != _norm_code(invite_code(db)):
            _fails[ip].append(time.time())
            raise ApiError("Неверный код приглашения. Попросите код у администратора сайта.", 403)
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not name:
        raise ApiError("Укажите имя.")
    if not EMAIL_RE.match(email):
        raise ApiError("Некорректный e-mail.")
    if len(password) < 6:
        raise ApiError("Пароль должен содержать не менее 6 символов.")
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise ApiError("Пользователь с таким e-mail уже зарегистрирован.", 409)
    cur = db.execute(
        "INSERT INTO users(email, name, password_hash, settings, role, created_at) VALUES (?,?,?,?,?,?)",
        (email, name[:80], generate_password_hash(password), jdumps({}), "admin" if first else "student", now_iso()),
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


# --------------------------------------------------------------------------- администрирование
@bp.get("/admin")
@admin_required
def admin_info():
    """Код приглашения и список пользователей сайта."""
    db = get_db()
    users = []
    for u in db.execute(
        """SELECT u.id, u.name, u.email, u.role, u.created_at,
                  (SELECT COUNT(*) FROM attempts a WHERE a.user_id = u.id AND a.status = 'finished') AS tests,
                  (SELECT MAX(answered_at) FROM answer_log l WHERE l.user_id = u.id) AS last_active
             FROM users u ORDER BY u.id"""
    ):
        users.append(dict(u))
    return jsonify(invite_code=invite_code(db), invite_required=invite_enabled(db), users=users)


@bp.put("/admin/invite-required")
@admin_required
def set_invite_required():
    on = bool(body().get("value"))
    get_db().execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('invite_required', ?)", ("1" if on else "0",))
    return jsonify(invite_required=on)


@bp.post("/admin/invite")
@admin_required
def regenerate_invite():
    """Новый код: старый перестаёт действовать (уже созданные аккаунты не затрагиваются)."""
    code = new_invite_code()
    get_db().execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('invite_code', ?)", (code,))
    return jsonify(invite_code=code)


def _student(db, uid):
    u = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise ApiError("Пользователь не найден.", 404)
    if u["role"] == "admin":
        raise ApiError("Это действие недоступно для администратора.", 403)
    return u


@bp.put("/admin/users/<int:uid>/role")
@admin_required
def admin_set_role(uid):
    """Назначить пользователя редактором (ведёт общие тесты) или вернуть в ученики."""
    db = get_db()
    _student(db, uid)
    role = body().get("role")
    if role not in ("editor", "student"):
        raise ApiError("Неизвестная роль.")
    db.execute("UPDATE users SET role = ? WHERE id = ?", (role, uid))
    return jsonify(ok=True, role=role)


@bp.put("/admin/users/<int:uid>/password")
@admin_required
def admin_set_password(uid):
    """Новый пароль ученику (если он забыл свой). Его открытые сессии завершаются."""
    db = get_db()
    _student(db, uid)
    new = body().get("password") or ""
    if len(new) < 6:
        raise ApiError("Пароль должен содержать не менее 6 символов.")
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), uid))
    return jsonify(ok=True)


@bp.delete("/admin/users/<int:uid>")
@admin_required
def admin_delete_user(uid):
    """Удаляет ученика вместе с его результатами (тесты администратора не затрагиваются)."""
    db = get_db()
    _student(db, uid)
    db.execute("DELETE FROM users WHERE id = ?", (uid,))
    return jsonify(ok=True)
