"""Запуск Adelio: python run.py [--port 8080] [--host 127.0.0.1] [--dev]"""
import argparse

from server import create_app


def main():
    parser = argparse.ArgumentParser(description="Adelio — платформа подготовки к экзаменам")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--dev", action="store_true", help="режим разработки (Flask debug)")
    args = parser.parse_args()
    app = create_app()
    print(f"Adelio запущен: http://{args.host}:{args.port}")
    if args.dev:
        app.run(host=args.host, port=args.port, debug=True)
    else:
        from waitress import serve
        serve(app, host=args.host, port=args.port, threads=8)


if __name__ == "__main__":
    main()
