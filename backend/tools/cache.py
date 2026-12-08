"""工具结果进程内缓存。"""
from __future__ import annotations

import time as _time

# ================= 工具缓存 =================
_tool_cache = {}
CACHE_TTL = 600

def _cache_get(key: str):
    item = _tool_cache.get(key)
    if item and _time.time() < item["expire"]:
        return item["data"]
    _tool_cache.pop(key, None)
    return None

def _cache_set(key: str, data):
    _tool_cache[key] = {"data": data, "expire": _time.time() + CACHE_TTL}
