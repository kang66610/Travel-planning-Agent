"""线程本地 HTTP Session。"""
from __future__ import annotations

import threading

import requests

# ================= HTTP 连接复用（按线程） =================
_http_local = threading.local()

def _http_get(url: str, **kwargs) -> requests.Response:
    """按线程复用 requests.Session，避免每次调用重建 TCP+TLS 连接"""
    sess = getattr(_http_local, "session", None)
    if sess is None:
        sess = requests.Session()
        _http_local.session = sess
    kwargs.setdefault("timeout", 10)
    return sess.get(url, **kwargs)
