"""Adelio — платформа подготовки к экзаменам. Фабрика приложения Flask."""
import os
import secrets
from datetime import timedelta

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import db as dbmod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _secret_key(data_dir):
    path = os.path.join(data_dir, "secret.key")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def create_app(data_dir=None, start_backups=True):
    data_dir = data_dir or os.environ.get("EXAMPREP_DATA", os.path.join(ROOT, "data"))
    os.makedirs(data_dir, exist_ok=True)

    app = Flask(__name__, static_folder=os.path.join(ROOT, "static"), static_url_path="/static")
    app.config.update(
        DATABASE=os.path.join(data_dir, "examprep.db"),
        BACKUP_DIR=os.path.join(data_dir, "backups"),
        SECRET_KEY=_secret_key(data_dir),
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,  # 50 МБ на файл (документы с картинками)
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ADELIO_HTTPS") == "1",  # cookie только по HTTPS на хостинге
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        JSON_AS_ASCII=False,
    )
    app.json.ensure_ascii = False

    dbmod.init_db(app.config["DATABASE"])
    # thread — фоновый поток (обычный запуск); request — снимок по ходу запросов раз в 6 часов
    # (хостинги вроде PythonAnywhere не запускают фоновые потоки в веб-приложениях)
    backup_mode = os.environ.get("ADELIO_BACKUPS", "thread")
    if start_backups and backup_mode == "thread":
        dbmod.start_backup_thread(app.config["DATABASE"], app.config["BACKUP_DIR"])
    app.teardown_appcontext(dbmod.close_db)

    if start_backups and backup_mode == "request":
        import threading
        import time
        lock = threading.Lock()
        state = {"next": dbmod.last_snapshot_time(app.config["BACKUP_DIR"]) + 6 * 3600}

        @app.teardown_request
        def periodic_backup(_exc):
            if time.time() < state["next"] or not lock.acquire(blocking=False):
                return
            try:
                state["next"] = time.time() + 6 * 3600
                dbmod.maintenance(app.config["DATABASE"], app.config["BACKUP_DIR"])
            finally:
                lock.release()

    from .auth import bp as auth_bp
    from .subjects import bp as subjects_bp
    from .questions import bp as questions_bp
    from .importer import bp as import_bp
    from .attempts import bp as attempts_bp
    from .stats import bp as stats_bp
    from .backup import bp as backup_bp
    from .images import bp as images_bp

    for bp in (auth_bp, subjects_bp, questions_bp, import_bp, attempts_bp, stats_bp, backup_bp, images_bp):
        app.register_blueprint(bp)

    @app.before_request
    def csrf_guard():
        # Простая защита от CSRF: все изменяющие запросы к API должны идти из нашего JS.
        if request.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-Requested-With") != "ExamPrep":
                return jsonify(error="Запрос отклонён (CSRF)."), 403

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith("/api/"):
            messages = {
                404: "Не найдено.",
                405: "Метод не поддерживается.",
                413: "Файл слишком большой (максимум 50 МБ).",
            }
            return jsonify(error=messages.get(exc.code, exc.description)), exc.code
        return exc

    @app.errorhandler(Exception)
    def server_error(exc):  # pragma: no cover
        app.logger.exception(exc)
        if request.path.startswith("/api/"):
            return jsonify(error="Внутренняя ошибка сервера. Попробуйте ещё раз."), 500
        return "Internal Server Error", 500

    @app.get("/")
    def index():
        resp = send_from_directory(app.static_folder, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.after_request
    def no_cache_static(resp):
        if request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    return app
