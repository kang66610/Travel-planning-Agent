"""页面路由。"""
from __future__ import annotations

from flask import render_template

from backend.config import GAODE_JS_KEY, GAODE_API_KEY

def register(app):
    @app.route("/")
    def index():
        # 地图脚本：优先 GAODE_JS_KEY；未配置时回退 GAODE_API_KEY（与改安全拆分前一致）
        # 逆地理等 REST 仍走服务端代理，不把 Web Key 交给前端直连
        js_key = (GAODE_JS_KEY or GAODE_API_KEY or "").strip()
        return render_template(
            "index.html",
            gaode_js_key=js_key,
            hot_reload=app.config["ENABLE_HOT_RELOAD"],
        )
