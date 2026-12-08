"""结构化记忆：加载/保存/事实/检索/后处理。"""
from __future__ import annotations

import json
import os
import re
import threading
import time as _time
from datetime import datetime

from backend import db as user_db
from backend import memory_rag
from backend.context import current_user_id
from backend.llm import llm


def _geo_location_id(city: str):
    """延迟导入，避免 services.memory ↔ tools 包初始化循环。"""
    from backend.tools.geo import _get_location_id
    return _get_location_id(city)

# ================= 结构化记忆格式 =================

def _default_memory() -> dict:
    return {
        "version": 2,
        "user_profile": {
            "name": "",
            "home_city": "",
            "favorite_cities": [],
            "clothing_preference": "normal",
            "disliked_weather": [],
            "activities": [],
            "personality_notes": ""
        },
        "facts": [],
        "query_history": []
    }

_MD_EXPORT_INTERVAL = 60  # Markdown 导出节流秒数
_last_md_export = 0.0
_md_export_lock = threading.Lock()

def load_memory(user_id: str | None = None) -> dict:
    uid = user_id or current_user_id()
    if not uid:
        return _default_memory()
    return user_db.load_memory(uid)

def _prefer_fact(a: dict, b: dict) -> dict:
    """合并同一 id 的两条事实：保留更新的访问信息与更具体内容。"""
    out = dict(a)
    out.update({k: v for k, v in b.items() if v not in (None, "")})
    try:
        if int(b.get("access_count") or 0) >= int(a.get("access_count") or 0):
            out["access_count"] = b.get("access_count", a.get("access_count"))
            if b.get("last_accessed"):
                out["last_accessed"] = b["last_accessed"]
            if b.get("content"):
                out["content"] = b["content"]
    except (TypeError, ValueError):
        pass
    return out

def _merge_memory_for_save(db_mem: dict, incoming: dict) -> tuple[dict, set]:
    """
    合并 DB 最新快照与调用方持有的旧快照，避免后保存者 DELETE 掉并发新写入的事实。
    返回 (merged_memory, deleted_ids)。
    """
    deleted = set(incoming.get("_deleted_fact_ids") or [])
    db_facts = {f["id"]: dict(f) for f in (db_mem.get("facts") or []) if f.get("id") is not None}
    inc_facts = [dict(f) for f in (incoming.get("facts") or [])]

    merged = {}
    for fid, f in db_facts.items():
        if fid in deleted:
            continue
        merged[fid] = f

    pending_new = []
    for f in inc_facts:
        fid = f.get("id")
        if fid in deleted:
            continue
        if fid is None:
            pending_new.append(f)
            continue
        if fid in merged:
            merged[fid] = _prefer_fact(merged[fid], f)
        elif fid in db_facts:
            # 已被上面跳过（deleted）
            continue
        else:
            # 调用方新增且已分配 id，或 DB 尚无
            merged[fid] = f

    existing_contents = {(f.get("content") or "").strip() for f in merged.values()}
    for f in pending_new:
        c = (f.get("content") or "").strip()
        if c and c not in existing_contents:
            pending_new_id = f"new:{c}"
            merged[pending_new_id] = f
            existing_contents.add(c)

    # query_history：按 (time, query) 去重合并，保留最近 50
    qh_map = {}
    for item in (db_mem.get("query_history") or []) + (incoming.get("query_history") or []):
        key = (item.get("time") or "", item.get("query") or "")
        qh_map[key] = item
    qh = sorted(qh_map.values(), key=lambda x: x.get("time") or "")[-50:]

    out = {
        "version": 2,
        "user_id": incoming.get("user_id") or db_mem.get("user_id"),
        "user_profile": incoming.get("user_profile") or db_mem.get("user_profile") or {},
        "facts": [f for f in merged.values()],
        "query_history": qh,
    }
    return out, deleted

def save_memory(memory: dict, rebuild_index: bool = False, force_export: bool = False):
    """在用户锁内：读最新 DB → 与入参合并 → 写回，消除 chat/后处理线程竞态丢事实。"""
    global _last_md_export
    uid = memory.get("user_id") or current_user_id()
    if not uid:
        print("[Memory] save_memory 缺少 user_id，跳过")
        return
    memory["version"] = 2
    memory["user_id"] = uid
    with user_db.get_user_lock(uid):
        db_mem = user_db.load_memory(uid)
        merged, deleted = _merge_memory_for_save(db_mem, memory)
        user_db.save_memory(uid, merged, delete_fact_ids=deleted)
        # 写回调用方引用，避免继续持有过期快照
        memory.clear()
        memory.update(merged)
        memory.pop("_deleted_fact_ids", None)
        facts_for_index = merged.get("facts") or []
    with _md_export_lock:
        now = _time.time()
        if force_export or (now - _last_md_export) > _MD_EXPORT_INTERVAL:
            _export_memory_md(memory, user_id=uid)
            _last_md_export = now
    if memory_rag.RAG_READY:
        if rebuild_index:
            memory_rag.rebuild_index(facts_for_index, user_id=uid)
        else:
            memory_rag.ensure_consistent(uid, facts_for_index)

def update_query_history(memory: dict, user_query: str, cities: list):
    """追加查询历史（DB 追加，不再靠全量 DELETE 重写）。"""
    item = {
        "time": datetime.now().isoformat(),
        "query": user_query,
        "cities": cities or [],
    }
    memory.setdefault("query_history", []).append(item)
    memory["query_history"] = memory["query_history"][-100:]
    uid = memory.get("user_id") or current_user_id()
    if uid:
        try:
            user_db.append_query_history(uid, item)
        except Exception as e:
            print(f"[Memory] append_query_history 失败: {e}")

def _next_fact_id(memory: dict) -> int:
    if not memory["facts"]:
        return 1
    return max(f["id"] for f in memory["facts"]) + 1

def add_fact(memory: dict, content: str, category: str = "general",
             importance: str = "medium", source: str = "conversation") -> dict:
    content = (content or "").strip()
    if not content or _is_noise_fact(content):
        return {}
    category = _normalize_category(category)

    for fact in memory["facts"]:
        if fact["content"].strip() == content:
            fact["last_accessed"] = datetime.now().isoformat()
            fact["access_count"] = fact.get("access_count", 0) + 1
            # 同步强化画像字段（若已有事实重复提及）
            _promote_fact_to_profile(memory, content, category)
            save_memory(memory)
            return fact

    # 语义去重：向量库中已有高度相似事实则视为重复，只更新访问记录
    uid = memory.get("user_id") or current_user_id() or "default"
    if memory_rag.RAG_READY:
        try:
            dup = memory_rag.find_similar_fact(content, threshold=0.85, user_id=uid)
            if dup:
                for fact in memory["facts"]:
                    if fact["id"] == dup["fact_id"]:
                        fact["last_accessed"] = datetime.now().isoformat()
                        fact["access_count"] = fact.get("access_count", 0) + 1
                        # 若新内容更具体/更短更清晰，可替换保留文案
                        if len(content) < len(fact["content"]) and len(content) >= 6:
                            fact["content"] = content
                        _promote_fact_to_profile(memory, content, category)
                        save_memory(memory)
                        print(f"[Memory] 语义去重: '{content[:20]}' ≈ #{fact['id']} (sim={dup['similarity']})")
                        return fact
        except Exception as e:
            print(f"[Memory] 语义去重检查异常: {e}")

    fact = {
        "id": _next_fact_id(memory),
        "content": content,
        "category": category,
        "importance": importance,
        "source": source,
        "created": datetime.now().isoformat(),
        "last_accessed": datetime.now().isoformat(),
        "access_count": 1
    }
    memory["facts"].append(fact)
    _promote_fact_to_profile(memory, content, category)
    if memory_rag.RAG_READY:
        memory_rag.add_to_index(fact, user_id=uid)
    save_memory(memory)
    return fact


_NOISE_FACT_PATTERNS = [
    r"(询问|查询|问过|查了|查询过|关注过).{0,24}(天气|空气|预报|景点)",
    r"(当前|现在).{0,8}(天气|时间|日期|气温|位置)",
    r"可能.{0,6}(居住|关注|来自|位于|计划|在)",
    r"(对话日期|当前日期|当前时间是)",
    r"(需要一份?.{0,8}(攻略|规划)|需要出行规划|有出行游玩的需求)",
    r"(Hello\s*World|微积分|C语言)",
    r"(睡不着|准备睡觉)",
    r"^月?\d{1,2}日",
    r"(未来两天适合|天气闷热且有)",
    r"(提到佛山或罗定|关注过佛山)$",
]
_NOISE_FACT_RE = [re.compile(p) for p in _NOISE_FACT_PATTERNS]

_CATEGORY_ALIASES = {
    "personal": "personal", "个人信息": "personal", "个人": "personal",
    "preference": "preference", "偏好": "preference", "喜好": "preference",
    "plan": "plan", "计划": "plan",
    "travel": "travel", "旅行": "travel", "旅游": "travel",
    "health": "health", "健康": "health",
    "work": "work", "工作": "work",
    "general": "general", "其他": "general", "其他信息": "general",
}


def _normalize_category(cat: str) -> str:
    return _CATEGORY_ALIASES.get((cat or "general").strip(), "general")


def _is_noise_fact(content: str) -> bool:
    """过滤瞬时查询、猜测性语句、无价值碎片"""
    c = content.strip()
    if len(c) < 4 or len(c) > 80:
        return True
    if any(k in c for k in ("街道", "号附近", "经纬度", "殡仪馆", "烈士")):
        return True
    if c in ("你是罗定人",) or c.endswith("的需求"):
        return True
    for pat in _NOISE_FACT_RE:
        if pat.search(c):
            return True
    return False


def _promote_fact_to_profile(memory: dict, content: str, category: str):
    """从稳定事实反哺用户画像字段"""
    profile = memory.setdefault("user_profile", _default_memory()["user_profile"])
    # 家乡 / 常住
    if not profile.get("home_city"):
        m = re.search(r"(?:老家|家乡|住在|居住在|来自)(?:是|在)?([\u4e00-\u9fff]{2,6})", content)
        if m:
            city = m.group(1).rstrip("的人市")
            if len(city) >= 2:
                try:
                    if _geo_location_id(city):
                        profile["home_city"] = city
                except Exception:
                    pass
    # 体质
    if "怕热" in content:
        profile["clothing_preference"] = "heat_sensitive"
    elif "怕冷" in content:
        profile["clothing_preference"] = "cold_sensitive"
    # 姓名
    if not profile.get("name"):
        m = re.search(r"(?:我叫|我的名字是|姓名[:：]\s*)([\u4e00-\u9fffA-Za-z]{2,12})", content)
        if m:
            profile["name"] = m.group(1)
    memory["user_profile"] = profile


def search_memory(memory: dict, query: str) -> list:
    facts = memory.get("facts", [])
    if not facts:
        return []

    uid = memory.get("user_id") or current_user_id() or "default"
    if memory_rag.RAG_READY:
        results = memory_rag.hybrid_search(query, facts, top_k=10, user_id=uid)
    else:
        results = []
        query_lower = query.lower()
        keywords = set(re.findall(r'[一-鿿]+|[a-zA-Z]+', query_lower))
        for fact in facts:
            content_lower = fact["content"].lower()
            score = 0
            for kw in keywords:
                if kw in content_lower:
                    score += 2
            if query_lower in fact.get("category", ""):
                score += 1
            if score > 0:
                results.append({**fact, "_score": score})
        results.sort(key=lambda x: -x["_score"])

    for r in results[:5]:
        for fact in memory["facts"]:
            if fact["id"] == r["id"]:
                fact["last_accessed"] = datetime.now().isoformat()
                fact["access_count"] = fact.get("access_count", 0) + 1
                break

    return results[:10]

def get_relevant_memories(memory: dict, user_query: str) -> str:
    parts = []

    profile = memory.get("user_profile", {})
    profile_items = []
    if profile.get("name"):
        profile_items.append(f"姓名: {profile['name']}")
    if profile.get("home_city"):
        profile_items.append(f"常驻城市: {profile['home_city']}")
    if profile.get("favorite_cities"):
        profile_items.append(f"常查城市: {', '.join(profile['favorite_cities'][:8])}")
    if profile.get("clothing_preference") and profile["clothing_preference"] != "normal":
        pref_map = {"cold_sensitive": "怕冷", "heat_sensitive": "怕热"}
        profile_items.append(f"体质: {pref_map.get(profile['clothing_preference'], profile['clothing_preference'])}")
    if profile.get("disliked_weather"):
        profile_items.append(f"不喜欢的天气: {', '.join(profile['disliked_weather'])}")
    if profile.get("activities"):
        profile_items.append(f"常见活动: {', '.join(profile['activities'][:5])}")
    if profile.get("personality_notes"):
        profile_items.append(f"备注: {profile['personality_notes']}")
    if profile_items:
        parts.append("## 用户画像\n" + "\n".join(f"- {item}" for item in profile_items))

    if user_query == "__profile_only__":
        relevant = []
    else:
        relevant = search_memory(memory, user_query)
    if relevant:
        fact_lines = []
        for f in relevant[:8]:
            cat_emoji = {"personal": "👤", "preference": "⭐", "plan": "📋",
                         "travel": "✈️", "health": "💊", "work": "💼"}.get(f["category"], "📝")
            fact_lines.append(f"{cat_emoji} {f['content']}")
        parts.append("## 相关记忆\n" + "\n".join(fact_lines))

    return "\n\n".join(parts) if parts else "暂无相关记忆"

def post_process_conversation(memory: dict, user_query: str, assistant_reply: str):
    """每轮对话后的记忆后处理：单次 LLM 调用同时产出事实提取 + 城市识别"""
    payload = {"facts": [], "cities": []}
    try:
        prompt = f"""分析以下对话，严格输出一个 JSON 对象（不要 markdown 代码块，不要输出其他文字）：

用户说: {user_query[:300]}
助手回复: {assistant_reply[:500]}

JSON 格式：
{{"facts": [{{"content":"...", "category":"personal|preference|plan|travel|health|work"}}], "cities": ["..."]}}

facts 提取规则（非常重要）：
1. 只提取用户明确陈述的、可长期复用的个人信息（如：姓名、家乡/常住地、学校/工作、怕冷怕热、饮食偏好、明确的出行计划）
2. 严禁提取：天气查询本身、瞬时位置/GPS、"可能/推测"、对话日期时间、通用请求（要攻略）、助手自己的回复内容
3. 同一信息只写一条，措辞精炼（如"家乡是罗定"，不要写"用户可能居住在罗定或对罗定有关注"）
4. 最多 3 条；没有合格事实则返回空数组 []
5. category 必须是 personal/preference/plan/travel/health/work 之一

cities：对话中提到的真实标准城市名（如"佛山""上海"），区/街道/景点不算，没有则 []"""

        response = llm.invoke(prompt)
        text = response.content.strip()
        text = re.sub(r"```(?:json)?", "", text).strip()
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                raw_facts = data.get("facts") or []
                facts = []
                for item in raw_facts:
                    if isinstance(item, dict):
                        c = str(item.get("content", "")).strip()
                        cat = _normalize_category(str(item.get("category", "general")))
                        if c:
                            facts.append({"content": c, "category": cat})
                    elif isinstance(item, str) and item.strip():
                        facts.append({"content": item.strip(), "category": "general"})
                payload["facts"] = facts
                payload["cities"] = [str(x).strip() for x in (data.get("cities") or []) if str(x).strip()]
    except Exception as e:
        print(f"[PostProcess] LLM 后处理失败: {e}")

    # 1. 写入提取到的事实（噪声过滤 + 语义去重在 add_fact 内完成）
    importance_keywords = {"出差", "旅行", "旅游", "住", "家", "老家", "家乡", "怕冷", "怕热", "过敏", "病"}
    for item in payload["facts"][:3]:
        line = item["content"]
        if len(line) < 4 or _is_noise_fact(line):
            continue
        category = item.get("category") or "general"
        if category == "general":
            for kw, cat in (("住", "personal"), ("家", "personal"), ("工作", "work"), ("公司", "work"),
                            ("怕冷", "preference"), ("怕热", "preference"), ("喜欢", "preference"),
                            ("出差", "plan"), ("旅行", "travel"), ("旅游", "travel"), ("计划", "plan"),
                            ("跑步", "health"), ("运动", "health")):
                if kw in line:
                    category = cat
                    break
        importance = "high" if any(kw in line for kw in importance_keywords) else "medium"
        add_fact(memory, line, category=category, importance=importance, source="auto_extract")

    # 2. 更新用户画像（城市经地理 API 验证后才收录）
    _update_profile(memory, user_query, assistant_reply, cities=payload["cities"])
    save_memory(memory, force_export=True)

def _update_profile(memory: dict, user_query: str, assistant_reply: str, cities: list = None):
    profile = memory.get("user_profile", {})
    q = user_query or ""

    # 城市只收录 LLM 识别、且经地理 API 验证为真实存在的标准城市
    favs = profile.setdefault("favorite_cities", [])
    for city in (cities or []):
        city = city.strip().rstrip("市")
        if len(city) < 2 or city in favs or len(favs) >= 15:
            continue
        # 过滤明显非城市词
        if any(w in city for w in ("我", "你", "帮", "想", "去", "说", "规划", "怎么", "什么",
                                   "大学", "读书", "体育", "中心", "校区", "附近", "天气", "攻略")):
            continue
        if len(city) > 4:
            continue
        try:
            if _geo_location_id(city):
                favs.append(city)
        except Exception:
            continue

    # 用户主动声明家乡 / 常住
    if not profile.get("home_city"):
        m = re.search(r"(?:老家|家乡|我住|住在|居住在|我在)(?:是|在)?([\u4e00-\u9fff]{2,6})", q)
        if m:
            city = m.group(1).rstrip("的人市")
            try:
                if len(city) >= 2 and _geo_location_id(city):
                    profile["home_city"] = city
            except Exception:
                pass

    # 体质偏好（明确声明）
    if "怕热" in q:
        profile["clothing_preference"] = "heat_sensitive"
    elif "怕冷" in q:
        profile["clothing_preference"] = "cold_sensitive"

    if "不喜欢" in q or "讨厌" in q:
        for w in ["雨", "雪", "风", "热", "冷", "雾霾", "沙尘"]:
            if w in q:
                profile.setdefault("disliked_weather", [])
                if w not in profile["disliked_weather"]:
                    profile["disliked_weather"].append(w)

    activity_keywords = {"跑步": "跑步", "健身": "健身", "爬山": "爬山", "游泳": "游泳",
                         "骑行": "骑行", "露营": "露营", "徒步": "徒步", "钓鱼": "钓鱼",
                         "打球": "打球", "散步": "散步", "瑜伽": "瑜伽"}
    for kw, act in activity_keywords.items():
        if kw in q:
            profile.setdefault("activities", [])
            if act not in profile["activities"]:
                profile["activities"].append(act)

    # 常查城市上限裁剪
    profile["favorite_cities"] = favs[:15]
    memory["user_profile"] = profile

def _export_memory_md(memory: dict, user_id: str | None = None):
    lines = ["# 🧠 天机 · 记忆库\n"]
    lines.append(f"> 最后更新: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

    profile = memory.get("user_profile", {})
    lines.append("## 👤 用户画像\n")
    if profile.get("name"):
        lines.append(f"- **姓名**: {profile['name']}")
    if profile.get("home_city"):
        lines.append(f"- **常驻城市**: {profile['home_city']}")
    if profile.get("favorite_cities"):
        lines.append(f"- **常查城市**: {', '.join(profile['favorite_cities'][:10])}")
    if profile.get("clothing_preference") and profile["clothing_preference"] != "normal":
        pref_map = {"cold_sensitive": "怕冷", "heat_sensitive": "怕热"}
        lines.append(f"- **体质偏好**: {pref_map.get(profile['clothing_preference'], '')}")
    if profile.get("disliked_weather"):
        lines.append(f"- **不喜欢的天气**: {', '.join(profile['disliked_weather'])}")
    if profile.get("activities"):
        lines.append(f"- **常见活动**: {', '.join(profile['activities'])}")
    if profile.get("personality_notes"):
        lines.append(f"- **备注**: {profile['personality_notes']}")
    lines.append("")

    facts = memory.get("facts", [])
    if facts:
        lines.append("## 📝 记忆事实\n")
        categories = {}
        for f in facts:
            cat = f.get("category", "general")
            categories.setdefault(cat, []).append(f)

        cat_names = {"personal": "👤 个人信息", "preference": "⭐ 偏好",
                     "plan": "📋 计划", "travel": "✈️ 旅行",
                     "health": "💊 健康", "work": "💼 工作", "general": "📝 其他"}

        for cat, cat_facts in categories.items():
            lines.append(f"### {cat_names.get(cat, cat)}\n")
            for f in sorted(cat_facts, key=lambda x: x.get("created", ""), reverse=True):
                imp = "🔴" if f.get("importance") == "high" else "🟡" if f.get("importance") == "medium" else "⚪"
                time_str = f.get("created", "")[:10]
                lines.append(f"- {imp} {f['content']} `[{time_str}]`")
            lines.append("")

    lines.append("## 📊 统计\n")
    lines.append(f"- 事实总数: {len(facts)}")
    lines.append(f"- 查询总数: {len(memory.get('query_history', []))}")
    lines.append(f"- 常查城市: {len(profile.get('favorite_cities', []))} 个")

    uid = user_id or memory.get("user_id") or current_user_id()
    if not uid:
        return None
    out_dir = os.path.join(user_db.DATA_DIR, "exports")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"memory_{uid[:12]}.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return out
