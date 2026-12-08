"""请求钩子、会话锁、Cookie。"""
from __future__ import annotations

import os
import threading

from flask import request, g

from backend import db as user_db
from backend import memory_rag
from backend.config import COOKIE_UID, COOKIE_MAX_AGE
from backend.context import _ctx_user_id

_LITE_MODE = os.environ.get("TRAVEL_AGENT_LITE") == "1"
_migrate_once_lock = threading.Lock()

# 每个会话一把互斥锁：同一会话同一时间只允许一个生成请求
_session_locks = {}
_session_locks_guard = threading.Lock()

def _get_session_lock(sid: str) -> threading.Lock:
    with _session_locks_guard:
        lock = _session_locks.get(sid)
        if lock is None:
            lock = threading.Lock()
            _session_locks[sid] = lock
        return lock


def _set_uid_cookie(resp, uid: str):
    resp.set_cookie(
        COOKIE_UID, uid,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="Lax",
        path="/",
    )
    return resp


def _ensure_user():
    if request.method == "OPTIONS":
        return None
    uid = request.cookies.get(COOKIE_UID)
    fresh = False
    if not uid or not user_db.get_user(uid):
        uid = user_db.create_anonymous_user()
        fresh = True
    g.user_id = uid
    g.set_uid_cookie = fresh
    _ctx_user_id.set(uid)
    with _migrate_once_lock:
        if user_db.migrate_legacy_if_needed(uid) and not _LITE_MODE and memory_rag.RAG_READY:
            mem = user_db.load_memory(uid)
            memory_rag.rebuild_index(mem.get("facts", []), user_id=uid)


def _after_set_cookie(resp):
    if getattr(g, "set_uid_cookie", False) and getattr(g, "user_id", None):
        _set_uid_cookie(resp, g.user_id)
    return resp


def register(app):
    app.before_request(_ensure_user)
    app.after_request(_after_set_cookie)
