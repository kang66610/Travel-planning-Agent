"""请求级用户上下文（ContextVar）。"""
from __future__ import annotations

import contextvars

from flask import g

from backend import db as user_db

# 请求级上下文：工具 / 记忆函数通过 ContextVar 取当前用户，禁止全局单例
_ctx_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_id", default=None)
_ctx_memory: contextvars.ContextVar[dict | None] = contextvars.ContextVar("memory", default=None)

def current_user_id() -> str | None:
    uid = _ctx_user_id.get()
    if uid:
        return uid
    try:
        return getattr(g, "user_id", None)
    except RuntimeError:
        return None


def current_memory() -> dict:
    mem = _ctx_memory.get()
    if mem is not None:
        return mem
    uid = current_user_id()
    if not uid:
        from backend.services.memory import _default_memory
        return _default_memory()
    mem = user_db.load_memory(uid)
    _ctx_memory.set(mem)
    return mem


def bind_user_context(user_id: str, memory: dict | None = None):
    _ctx_user_id.set(user_id)
    if memory is not None:
        _ctx_memory.set(memory)
    else:
        _ctx_memory.set(user_db.load_memory(user_id))

_ctx_user_location: contextvars.ContextVar[dict | None] = contextvars.ContextVar("user_location", default=None)


def current_user_location() -> dict:
    """本轮请求中前端传入的实时定位 {address, location}。"""
    return _ctx_user_location.get() or {}
