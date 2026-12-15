"""Слой доступа к данным: SQLite, схема, миграции, резервные копии."""
import json
import os
import sqlite3
import threading
import time
from datetime import datetime

from flask import g, current_app

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    settings      TEXT NOT NULL DEFAULT '{}',
    role          TEXT NOT NULL DEFAULT 'student',   -- admin: ведёт общий банк тестов; student: проходит их
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subjects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '#4f46e5',
    created_at  TEXT NOT NULL,
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS questions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject_id    INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    text          TEXT NOT NULL,
    options       TEXT NOT NULL,           -- JSON: ["вариант 1", ...]
    correct       TEXT NOT NULL,           -- JSON: [0, 2] индексы правильных вариантов
    explanation   TEXT NOT NULL DEFAULT '',
    hash          TEXT NOT NULL,           -- для защиты от дублей
    is_favorite   INTEGER NOT NULL DEFAULT 0,
    is_bookmarked INTEGER NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT '',
    images        TEXT NOT NULL DEFAULT '[]',  -- JSON: [id изображения, ...] к тексту вопроса
    option_images TEXT NOT NULL DEFAULT '[]',  -- JSON: [id | null] по одному на вариант
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE (user_id, hash)
);
CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(user_id, subject_id);

CREATE TABLE IF NOT EXISTS images (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sha1       TEXT NOT NULL,
    mime       TEXT NOT NULL,
    width      INTEGER,
    height     INTEGER,
    size       INTEGER NOT NULL,
    data       BLOB NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, sha1)
);

CREATE TABLE IF NOT EXISTS question_stats (           -- у каждого пользователя своя статистика по вопросу
    question_id      INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    times_answered   INTEGER NOT NULL DEFAULT 0,
    times_correct    INTEGER NOT NULL DEFAULT 0,
    times_wrong      INTEGER NOT NULL DEFAULT 0,
    streak           INTEGER NOT NULL DEFAULT 0,   -- правильных ответов подряд
    in_mistakes      INTEGER NOT NULL DEFAULT 0,   -- находится в «работе над ошибками»
    last_correct     INTEGER,
    last_answered_at TEXT,
    PRIMARY KEY (user_id, question_id)
);

CREATE TABLE IF NOT EXISTS marks (                    -- личные отметки: избранное, закладки, заметки
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    question_id   INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    is_favorite   INTEGER NOT NULL DEFAULT 0,
    is_bookmarked INTEGER NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, question_id)
);

CREATE TABLE IF NOT EXISTS attempts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mode           TEXT NOT NULL,              -- learn | exam | mistakes
    title          TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress | finished
    items          TEXT NOT NULL,              -- JSON: [{"qid": 1, "order": [2,0,1,3]}]
    answers        TEXT NOT NULL DEFAULT '{}', -- JSON: {"qid": [индексы]}
    flags          TEXT NOT NULL DEFAULT '{}', -- JSON: {"qid": true} — отмеченные для возврата
    settings       TEXT NOT NULL DEFAULT '{}',
    current_index  INTEGER NOT NULL DEFAULT 0,
    time_limit_sec INTEGER NOT NULL DEFAULT 0,
    elapsed_sec    INTEGER NOT NULL DEFAULT 0,
    last_seen_at   REAL,
    total          INTEGER NOT NULL DEFAULT 0,
    correct_count  INTEGER NOT NULL DEFAULT 0,
    wrong_count    INTEGER NOT NULL DEFAULT 0,
    skipped_count  INTEGER NOT NULL DEFAULT 0,
    score          REAL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts(user_id, status, started_at);

CREATE TABLE IF NOT EXISTS answer_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    attempt_id  INTEGER REFERENCES attempts(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    subject_id  INTEGER,
    chosen      TEXT NOT NULL,
    is_correct  INTEGER NOT NULL,
    answered_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_log_user ON answer_log(user_id, answered_at);
CREATE INDEX IF NOT EXISTS idx_log_question ON answer_log(question_id);
"""


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def ulower(s):
    return s.lower().replace("ё", "е") if isinstance(s, str) else s


def _cur_uid():
    try:
        return g.get("uid")
    except RuntimeError:  # вне запроса (обслуживание, миграции)
        return None


def connect(path):
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)  # autocommit, транзакции явно
    conn.row_factory = sqlite3.Row
    conn.create_function("ulower", 1, ulower, deterministic=True)
    # cur_uid() — текущий пользователь в SQL: личная статистика и отметки подключаются по нему
    conn.create_function("cur_uid", 0, _cur_uid)
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL — устойчивость к сбоям; на сетевом диске хостинга безопаснее классический журнал (ADELIO_JOURNAL=DELETE)
    journal = os.environ.get("ADELIO_JOURNAL", "WAL").upper()
    conn.execute(f"PRAGMA journal_mode = {journal if journal in ('WAL', 'DELETE', 'TRUNCATE') else 'WAL'}")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


class transaction:
    """with transaction(db): ... — BEGIN IMMEDIATE / COMMIT / ROLLBACK."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.db.execute("COMMIT")
        else:
            self.db.execute("ROLLBACK")
        return False


def init_db(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = connect(path)
    conn.executescript(SCHEMA)
    # Миграция с версии 1: изображения в вопросах
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(questions)")}
    if "images" not in cols:
        conn.execute("ALTER TABLE questions ADD COLUMN images TEXT NOT NULL DEFAULT '[]'")
    if "option_images" not in cols:
        conn.execute("ALTER TABLE questions ADD COLUMN option_images TEXT NOT NULL DEFAULT '[]'")
    _migrate_v3(conn)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.close()


def _migrate_v3(conn):
    """Версия 3: общий банк тестов (администратор + ученики), личные отметки и статистика."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        ucols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "role" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'student'")
        if not conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
            # первый зарегистрированный пользователь — владелец тестов
            conn.execute("UPDATE users SET role = 'admin' WHERE id = (SELECT MIN(id) FROM users)")

        # статистика: раньше одна строка на вопрос, теперь — на пару (пользователь, вопрос)
        pk = [r["name"] for r in sorted(conn.execute("PRAGMA table_info(question_stats)"), key=lambda r: r["pk"]) if r["pk"]]
        if pk == ["question_id"]:
            conn.execute("DROP INDEX IF EXISTS idx_stats_user")
            conn.execute("ALTER TABLE question_stats RENAME TO question_stats_v2")
            conn.execute(
                """CREATE TABLE question_stats (
                       question_id      INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                       user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                       times_answered   INTEGER NOT NULL DEFAULT 0,
                       times_correct    INTEGER NOT NULL DEFAULT 0,
                       times_wrong      INTEGER NOT NULL DEFAULT 0,
                       streak           INTEGER NOT NULL DEFAULT 0,
                       in_mistakes      INTEGER NOT NULL DEFAULT 0,
                       last_correct     INTEGER,
                       last_answered_at TEXT,
                       PRIMARY KEY (user_id, question_id))"""
            )
            conn.execute("INSERT INTO question_stats SELECT question_id, user_id, times_answered, times_correct, times_wrong,"
                         " streak, in_mistakes, last_correct, last_answered_at FROM question_stats_v2")
            conn.execute("DROP TABLE question_stats_v2")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_stats_user ON question_stats(user_id, in_mistakes)")

        # избранное/закладки/заметки переезжают из вопроса в личные отметки владельца
        conn.execute(
            """INSERT OR IGNORE INTO marks(user_id, question_id, is_favorite, is_bookmarked, note)
               SELECT user_id, id, is_favorite, is_bookmarked, note FROM questions
                WHERE is_favorite = 1 OR is_bookmarked = 1 OR note != ''"""
        )
        conn.execute("UPDATE questions SET is_favorite = 0, is_bookmarked = 0, note = ''"
                     " WHERE is_favorite = 1 OR is_bookmarked = 1 OR note != ''")

        if not conn.execute("SELECT 1 FROM meta WHERE key = 'invite_code'").fetchone():
            conn.execute("INSERT INTO meta(key, value) VALUES ('invite_code', ?)", (new_invite_code(),))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def new_invite_code():
    import secrets
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без похожих символов (0/O, 1/I)
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2))


def snapshot(path, backup_dir, keep=10):
    """Резервная копия файла БД (безопасно при работающем сервере)."""
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, f"examprep-{stamp}.db")
    src = connect(path)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    files = sorted(f for f in os.listdir(backup_dir) if f.startswith("examprep-") and f.endswith(".db"))
    for old in files[:-keep]:
        try:
            os.remove(os.path.join(backup_dir, old))
        except OSError:
            pass
    return target


def maintenance(path, backup_dir):
    """Очистка неиспользуемых картинок и снимок базы."""
    try:
        from .images import cleanup_orphans
        cleanup_orphans(path)
    except Exception as exc:  # pragma: no cover
        print("[images] ошибка очистки:", exc)
    try:
        snapshot(path, backup_dir)
    except Exception as exc:  # pragma: no cover
        print("[backup] ошибка:", exc)


def last_snapshot_time(backup_dir):
    try:
        times = [os.path.getmtime(os.path.join(backup_dir, f)) for f in os.listdir(backup_dir)
                 if f.startswith("examprep-") and f.endswith(".db")]
    except OSError:
        return 0
    return max(times, default=0)


def start_backup_thread(path, backup_dir, interval_hours=6):
    def loop():
        while True:
            maintenance(path, backup_dir)
            time.sleep(interval_hours * 3600)

    t = threading.Thread(target=loop, daemon=True, name="db-backup")
    t.start()


def jloads(value, default):
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def jdumps(value):
    return json.dumps(value, ensure_ascii=False)
