"""开发热刷新。"""
from __future__ import annotations

import json
import os
import time as _time

from flask import jsonify, Response


def _collect_watch_paths(app) -> list[str]:
    paths = [
        os.path.join(app.template_folder or "", "index.html"),
        os.path.join(app.static_folder or "", "css", "app.css"),
    ]
    js_dir = os.path.join(app.static_folder or "", "js")
    if js_dir and os.path.isdir(js_dir):
        for root, _dirs, files in os.walk(js_dir):
            for name in files:
                if name.endswith(".js") and not name.endswith(".bak"):
                    paths.append(os.path.join(root, name))
    elif app.static_folder:
        paths.append(os.path.join(app.static_folder, "js", "app.js"))
    return paths


def _frontend_version(app) -> float:
    mtimes = [os.path.getmtime(p) for p in _collect_watch_paths(app) if p and os.path.isfile(p)]
    return max(mtimes) if mtimes else 0.0


def register(app):
    @app.route("/api/dev/page-version")
    def dev_page_version():
        """开发用：返回前端模板/静态资源最新修改时间（兼容旧轮询客户端）"""
        try:
            return jsonify({"v": _frontend_version(app)})
        except OSError:
            return jsonify({"v": 0})

    @app.route("/api/dev/reload-stream")
    def dev_reload_stream():
        """开发用：SSE 推送前端资源版本变化（替代客户端轮询，避免刷日志）。"""
        if not app.config.get("ENABLE_HOT_RELOAD"):
            return jsonify({"error": "hot reload disabled"}), 404

        def generate():
            last = _frontend_version(app)
            yield f"data: {json.dumps({'v': last})}\n\n"
            while True:
                _time.sleep(0.9)
                try:
                    cur = _frontend_version(app)
                except OSError:
                    cur = last
                if cur != last:
                    last = cur
                    yield f"data: {json.dumps({'v': last})}\n\n"
                    return

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
