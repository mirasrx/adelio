"""Точка входа Adelio для хостинга (PythonAnywhere и любой WSGI-сервер).

В WSGI-файле PythonAnywhere достаточно двух строк:
    import sys; sys.path.insert(0, "/home/ВАШ_ЛОГИН/adelio")
    from wsgi import application
"""
import os

# Настройки публичного сайта (можно переопределить переменными окружения)
os.environ.setdefault("ADELIO_HTTPS", "1")          # cookie входа передаётся только по HTTPS
os.environ.setdefault("ADELIO_JOURNAL", "DELETE")   # журнал SQLite, надёжный на сетевом диске хостинга
os.environ.setdefault("ADELIO_SINGLE_USER", "1")    # после первого аккаунта регистрация закрывается
os.environ.setdefault("ADELIO_BACKUPS", "request")  # фоновые потоки на хостинге не работают — снимки по ходу запросов

from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from server import create_app  # noqa: E402

# Хостинг стоит за прокси: берём настоящий IP посетителя (для защиты от подбора пароля) и схему https
application = ProxyFix(create_app(), x_for=1, x_proto=1)
app = application
