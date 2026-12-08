"""Flask 应用入口。"""
from __future__ import annotations

from backend.app_factory import app  # noqa: F401
from backend.config import FLASK_HOST, FLASK_PORT


def main():
    import threading
    import webbrowser
    import time

    def open_browser():
        time.sleep(2)
        webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}")

    threading.Thread(target=open_browser, daemon=True).start()
    app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False)


if __name__ == "__main__":
    main()
