"""Flask 应用工厂。"""
from __future__ import annotations

import os

from flask import Flask

from backend.config import ROOT_DIR, ENABLE_HOT_RELOAD
from backend import db as user_db
from backend import memory_rag


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(ROOT_DIR / "frontend" / "templates"),
        static_folder=str(ROOT_DIR / "frontend" / "static"),
        static_url_path="/static",
    )
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config["ENABLE_HOT_RELOAD"] = ENABLE_HOT_RELOAD

    # TRAVEL_AGENT_LITE=1 时跳过重量级初始化（RAG embedding 加载）
    lite = os.environ.get("TRAVEL_AGENT_LITE") == "1"
    user_db.init_db()
    if not lite:
        memory_rag.init_rag()
        print("[RAG] 嵌入模型就绪")

    from backend.routes import register_routes
    register_routes(app)
    return app


app = create_app()
