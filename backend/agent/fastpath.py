"""Fast-Path：简单意图直连。"""
from __future__ import annotations

import re

from backend.config import MAX_ITERATIONS, MIN_ITERATIONS
from backend.context import current_memory
from backend.tools.geo import _get_location_id

# ================= 动态迭代配置 =================
COMPLEX_KEYWORDS = ['规划', '攻略', '行程', '路线', '对比', '比较', '安排', '旅游', '旅行', '自由行', '度假', '怎么去', '怎么走']
# 「推荐/好玩/景点」走轻量路径，避免一次对话打满整套出行工作流
LIGHT_TRAVEL_KEYWORDS = ['好玩', '景点', '美食', '酒店', '住宿', '哪里玩', '有什么玩', '推荐']
SIMPLE_KEYWORDS = ['几点', '星期几', '天气', '在哪里']
# 「苏州三日游 / 两天一夜 / 周末游」等也算完整行程规划
_TRIP_PLAN_RE = re.compile(
    r"(?:[一二三四五六七八九十两\d]+\s*[日天](?:游|行程|攻略)?|"
    r"日游|几日游|周末游|自由行|度假|出行|"
    r"(?:去|到).{0,8}(?:玩|逛)\s*[一二三四五六七八九十两\d]+\s*[日天])"
)


def _is_trip_plan_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if any(kw in q for kw in COMPLEX_KEYWORDS):
        return True
    if _TRIP_PLAN_RE.search(q):
        return True
    return False


def estimate_iterations(query: str) -> int:
    """根据查询复杂度动态调整最大迭代次数"""
    q = query.lower()
    if _is_trip_plan_query(query):
        return MAX_ITERATIONS
    if any(kw in q for kw in LIGHT_TRAVEL_KEYWORDS):
        return 4  # 天气 + 一次地点搜索 + 收束回答
    if any(kw in q for kw in SIMPLE_KEYWORDS):
        return MIN_ITERATIONS
    return 5

# ================= Fast-Path（简单意图直连，跳过 Agent 决策轮） =================
# 命中后：直接调工具 → 单次 LLM 生成回答，省掉一整轮 LLM 决策往返（约10-15秒）
FASTPATH_EXCLUDE = ("规划", "攻略", "行程", "路线", "怎么走", "怎么去", "推荐", "哪里", "好玩",
                    "美食", "酒店", "住宿", "景点", "对比", "比较", "预算", "多少钱", "穿衣",
                    "穿什么", "预警", "周边", "附近", "记一下", "记住", "我在哪", "哪里玩",
                    "日游", "旅游", "旅行", "自由行", "度假", "三日", "两日", "一日")
_FASTPATH_CITY_RE = re.compile(
    r"^(?:查一?下|看看|问问|告诉我|帮我看?下)?([一-龥]{2,4}?)的?"
    r"(?:今天|明天|后天|现在|这几天|这周|最近)?"
    r"(天气|天气预报|气温|空气|空气质量|雾霾|下雨|热不热|冷不冷|多少度)")
_FASTPATH_STOP = {"今天", "明天", "后天", "现在", "这里", "当地", "外面", "最近", "这几天", "这周", "全国"}

def _extract_fastpath_city(query: str) -> str:
    """提取简单查询中的城市：优先命中画像中已验证城市，其次模式匹配 + Geo API 验证"""
    favs = current_memory().get("user_profile", {}).get("favorite_cities", [])
    for c in sorted(favs, key=len, reverse=True):
        if c and len(c) >= 2 and c in query:
            return c
    m = _FASTPATH_CITY_RE.match(query)
    if m:
        cand = m.group(1)
        if cand not in _FASTPATH_STOP and len(cand) >= 2:
            try:
                if _get_location_id(cand):
                    return cand
            except Exception:
                pass
    return None

def detect_fast_path(query: str):
    """识别高频简单意图，返回 (tool_name, args) 或 None。宁可错过也不误判，未命中走正常 Agent"""
    q = query.strip()
    if any(kw in q for kw in FASTPATH_EXCLUDE):
        return None
    city = _extract_fastpath_city(q)
    if not city:
        return None
    upper_q = q.upper()
    if "空气" in q or "雾霾" in q or "AQI" in upper_q or "PM2.5" in upper_q or "PM" in upper_q:
        return ("get_air_quality", {"city": city})
    if "预报" in q or "明天" in q or "后天" in q or "未来" in q or "这几天" in q or "这周" in q:
        return ("get_forecast", {"city": city, "days": 3})
    if any(kw in q for kw in ("天气", "气温", "多少度", "几度", "热不热", "冷不冷", "下雨")):
        return ("get_weather", {"city": city})
    return None

FASTPATH_PROMPT = """你是一个活泼可爱的个人出行助手。用户问了一个简单的天气类问题，实时数据已经帮你查好。
要求：
- 直接基于给定数据回答，**不要编造数据中没有的信息**，不要提及 JSON、工具等术语
- 语气轻松贴心，像朋友聊天，适当用 emoji
- 结合数据给 1-2 条实用小建议（如带伞/防晒/添衣），怕冷怕热等用户体质信息若在记忆中要结合
- 控制在 150 字以内"""
