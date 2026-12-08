"""用户位置/时间/记忆工具。"""
from __future__ import annotations

import json
from datetime import datetime

from langchain_core.tools import tool

from backend import db as user_db
from backend.context import current_user_id, current_memory, current_user_location
from backend.services.memory import add_fact, search_memory

@tool
def get_my_location() -> str:
    """获取用户当前位置（规划行程时优先调用）。优先用本轮前端实时定位；否则申请浏览器定位；最后才用缓存/画像兜底。"""
    live = current_user_location()
    if live.get("address") or live.get("location"):
        return json.dumps({
            "address": live.get("address") or "",
            "location": live.get("location") or "",
            "source": "realtime",
            "need_location": False,
            "message": "已获取用户实时位置，规划路线时请用此地址/坐标作为起点",
        }, ensure_ascii=False)

    cached = ""
    source = ""
    uid = current_user_id()
    if uid:
        cached = user_db.get_location(uid) or ""
        if cached:
            source = "saved"
    if not cached:
        mem = current_memory()
        home = mem.get("user_profile", {}).get("home_city", "")
        if home:
            cached, source = home, "profile"
        else:
            favs = mem.get("user_profile", {}).get("favorite_cities", [])
            if favs:
                cached, source = favs[0], "favorite"
    # 始终申请实时定位；若有缓存可先用于本轮路线规划
    return json.dumps({
        "need_location": True,
        "address": cached,
        "cached_address": cached,
        "cached_source": source,
        "message": "正在申请获取你的实时位置，请允许浏览器定位权限；若有 cached_address 可暂作本轮路线起点",
    }, ensure_ascii=False)

@tool
def get_current_time() -> str:
    """获取当前日期和时间"""
    now = datetime.now()
    weekdays = ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日']
    data = {
        "date": now.strftime("%Y年%m月%d日"),
        "time": now.strftime("%H:%M:%S"),
        "weekday": weekdays[now.weekday()],
        "timestamp": now.isoformat()
    }
    return json.dumps(data, ensure_ascii=False)

@tool
def save_my_location(address: str) -> str:
    """保存用户定位信息。参数: address - 地址"""
    uid = current_user_id()
    if uid:
        user_db.save_location(uid, address)
    return json.dumps({"status": "saved", "address": address}, ensure_ascii=False)

@tool
def save_memory_fact(content: str, category: str = "general", importance: str = "medium") -> str:
    """手动保存一条重要事实到记忆库。参数: content - 事实内容, category - 分类, importance - 重要性"""
    mem = current_memory()
    fact = add_fact(mem, content, category=category, importance=importance, source="manual")
    return json.dumps({"status": "saved", "fact_id": fact.get("id"), "content": fact.get("content", "")}, ensure_ascii=False)

@tool
def search_memory_facts(query: str) -> str:
    """搜索记忆库中的相关信息。参数: query - 搜索关键词"""
    results = search_memory(current_memory(), query)
    if not results:
        return json.dumps({"results": [], "message": "未找到相关记忆"}, ensure_ascii=False)
    items = []
    for r in results:
        items.append({
            "id": r["id"], "content": r["content"],
            "category": r.get("category", ""),
            "importance": r.get("importance", ""),
            "created": r.get("created", "")[:10]
        })
    return json.dumps({"results": items, "count": len(items)}, ensure_ascii=False)
