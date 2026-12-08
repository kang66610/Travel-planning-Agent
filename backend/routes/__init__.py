"""注册全部 HTTP 路由。"""
from __future__ import annotations


def register_routes(app):
    from backend.routes import (
        hooks, pages, amap, dev, auth, chat, sessions, memory_api, location, poi,
    )
    hooks.register(app)
    pages.register(app)
    amap.register(app)
    dev.register(app)
    auth.register(app)
    chat.register(app)
    sessions.register(app)
    memory_api.register(app)
    location.register(app)
    poi.register(app)
