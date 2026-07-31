"""
天气 Agent Web Server — Flask 后端 (LangChain 版)
基于 LangChain AgentExecutor 的 ReAct Agent
增强记忆系统：跨对话记忆、RAG 语义检索、自动提取、Markdown 导出
"""
import json
import os
import re
import queue
import threading
import contextvars
import time as _time
import requests
from flask import Flask, render_template, request, jsonify, Response, g, make_response, send_from_directory
from datetime import datetime

import db as user_db
from werkzeug.utils import secure_filename

# ================= LangChain 组件 =================
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langchain_core.messages import HumanMessage, AIMessage, AIMessageChunk, SystemMessage, ToolMessage
from langchain.agents import create_agent

# RAG 引擎（延迟初始化）
import memory_rag

app = Flask(__name__)
# 前端模板改动后无需重启服务，浏览器刷新即生效
app.config["TEMPLATES_AUTO_RELOAD"] = True
# 页面热刷新（模板一变浏览器自动刷新），仅开发用；设 ENABLE_HOT_RELOAD=0 关闭
app.config["ENABLE_HOT_RELOAD"] = os.getenv("ENABLE_HOT_RELOAD", "1") == "1"

# ================= 配置区域 =================
from dotenv import load_dotenv
load_dotenv()

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
QWEATHER_API_KEY = os.environ.get("QWEATHER_API_KEY", "")
QWEATHER_HOST = os.environ.get("QWEATHER_HOST", "n63tehkbee.re.qweatherapi.com")
AQICN_TOKEN = os.environ.get("AQICN_TOKEN", "")
GAODE_API_KEY = os.environ.get("GAODE_API_KEY", "")
MODEL_NAME = "mimo-v2.5"
COOKIE_UID = "uid"
COOKIE_MAX_AGE = 365 * 24 * 3600
AVATAR_DIR = os.path.join(user_db.DATA_DIR, "avatars")
AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
os.makedirs(AVATAR_DIR, exist_ok=True)

# 请求级上下文：工具 / 记忆函数通过 ContextVar 取当前用户，禁止全局单例
_ctx_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_id", default=None)
_ctx_memory: contextvars.ContextVar[dict | None] = contextvars.ContextVar("memory", default=None)
_migrate_once_lock = threading.Lock()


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

# ================= 动态迭代配置 =================
MIN_ITERATIONS = 2
MAX_ITERATIONS = 8
COMPLEX_KEYWORDS = ['规划', '攻略', '行程', '路线', '对比', '比较', '推荐', '安排']
SIMPLE_KEYWORDS = ['几点', '星期几', '天气', '在哪里']

def estimate_iterations(query: str) -> int:
    """根据查询复杂度动态调整最大迭代次数"""
    q = query.lower()
    if any(kw in q for kw in COMPLEX_KEYWORDS):
        return MAX_ITERATIONS
    if any(kw in q for kw in SIMPLE_KEYWORDS):
        return MIN_ITERATIONS
    return 5

# ================= Fast-Path（简单意图直连，跳过 Agent 决策轮） =================
# 命中后：直接调工具 → 单次 LLM 生成回答，省掉一整轮 LLM 决策往返（约10-15秒）
FASTPATH_EXCLUDE = ("规划", "攻略", "行程", "路线", "怎么走", "怎么去", "推荐", "哪里", "好玩",
                    "美食", "酒店", "住宿", "景点", "对比", "比较", "预算", "多少钱", "穿衣",
                    "穿什么", "预警", "周边", "附近", "记一下", "记住", "我在哪", "哪里玩")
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

# ================= LangChain LLM =================
# request_timeout：端点偶发挂起（连接开着但永不返回数据），
# 不设超时会永久阻塞生成线程；超时后报错走兜底逻辑
llm = ChatOpenAI(
    model=MODEL_NAME,
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL,
    temperature=0.7,
    streaming=True,
    request_timeout=180,
)

# Fast-Path 专用 LLM：关闭 reasoning（mimo-v2.5 默认先生成约2000字"思考"，
# 用户干等近20秒才见第一个字；实测 enable_thinking=false 首字 20s→5s，总时长 -64%）。
# 复杂 Agent 规划仍用带思考的 llm，保证工具决策质量。
llm_fast = ChatOpenAI(
    model=MODEL_NAME,
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL,
    temperature=0.7,
    streaming=True,
    request_timeout=90,
    # langchain_openai 1.3：model_kwargs 的键会作为 SDK create() 的 kwarg，
    # extra_body 是 SDK 合法参数，其内容会被合并进 HTTP body 顶层 → enable_thinking 真正生效
    model_kwargs={"extra_body": {"enable_thinking": False}},
)

# ================= Eval / Tracing =================
class TraceCollector:
    """收集 Agent 执行轨迹，用于调试和评估"""
    def __init__(self):
        self.steps = []
        self.start_time = None
        self.total_tokens = 0
        self.tool_calls_count = 0
        self.errors = []

    def start(self, query: str):
        self.steps = []
        self.start_time = _time.time()
        self.total_tokens = 0
        self.tool_calls_count = 0
        self.errors = []
        self.add("query", {"text": query})

    def add(self, step_type: str, data: dict):
        self.steps.append({
            "type": step_type,
            "time": datetime.now().isoformat(),
            "elapsed_ms": int((_time.time() - self.start_time) * 1000) if self.start_time else 0,
            **data
        })

    def add_tool_call(self, name: str, args: dict, result: str, success: bool):
        self.tool_calls_count += 1
        self.add("tool_call", {
            "tool": name, "args": args,
            "result_preview": str(result)[:200],
            "success": success
        })

    def add_error(self, error: str, context: str = ""):
        self.errors.append({"error": error, "context": context})
        self.add("error", {"message": error, "context": context})

    def finish(self) -> dict:
        elapsed = int((_time.time() - self.start_time) * 1000) if self.start_time else 0
        return {
            "trace_id": id(self),
            "duration_ms": elapsed,
            "steps": len(self.steps),
            "tool_calls": self.tool_calls_count,
            "errors": len(self.errors),
            "success": len(self.errors) == 0
        }

    def get_summary(self) -> str:
        result = self.finish()
        return (f"[Trace] {result['duration_ms']}ms, "
                f"{result['steps']} steps, "
                f"{result['tool_calls']} tool calls, "
                f"{result['errors']} errors")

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

def save_memory(memory: dict, rebuild_index: bool = False, force_export: bool = False):
    global _last_md_export
    uid = memory.get("user_id") or current_user_id()
    if not uid:
        print("[Memory] save_memory 缺少 user_id，跳过")
        return
    memory["version"] = 2
    memory["user_id"] = uid
    with user_db.get_user_lock(uid):
        user_db.save_memory(uid, memory)
    with _md_export_lock:
        now = _time.time()
        if force_export or (now - _last_md_export) > _MD_EXPORT_INTERVAL:
            _export_memory_md(memory, user_id=uid)
            _last_md_export = now
    if rebuild_index and memory_rag.RAG_READY:
        memory_rag.rebuild_index(memory.get("facts", []), user_id=uid)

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
                    if _get_location_id(city):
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
            if _get_location_id(city):
                favs.append(city)
        except Exception:
            continue

    # 用户主动声明家乡 / 常住
    if not profile.get("home_city"):
        m = re.search(r"(?:老家|家乡|我住|住在|居住在|我在)(?:是|在)?([\u4e00-\u9fff]{2,6})", q)
        if m:
            city = m.group(1).rstrip("的人市")
            try:
                if len(city) >= 2 and _get_location_id(city):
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

def update_query_history(memory: dict, user_query: str, cities: list):
    memory.setdefault("query_history", []).append({
        "time": datetime.now().isoformat(),
        "query": user_query,
        "cities": cities
    })
    memory["query_history"] = memory["query_history"][-100:]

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

# ================= 工具层（LangChain @tool） =================

# 经纬度坐标格式（支持负值，覆盖境外坐标）
_COORD_RE = re.compile(r"^\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*$")

def _get_location_id(city: str) -> dict:
    cached = _cache_get(f"geo:{city}")
    if cached:
        return cached
    host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
    geo_url = f"https://{host}/geo/v2/city/lookup?location={city}&key={QWEATHER_API_KEY}"
    geo_res = _http_get(geo_url).json()
    if geo_res.get("code") != "200":
        return None
    locations = geo_res.get("location", [])
    if not locations:
        return None
    loc = locations[0]
    result = {"id": loc["id"], "name": loc["name"], "country": loc["country"]}
    _cache_set(f"geo:{city}", result)
    return result

@tool
def get_weather(city: str) -> str:
    """获取指定城市的当前实时天气。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_weather:{city}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/weather/now?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"天气API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        now = res["now"]
        data = {
            "country": loc["country"], "city": loc["name"],
            "weather": now["text"], "temperature": f"{now['temp']}°C",
            "feels_like": f"{now['feelsLike']}°C", "wind_direction": now["windDir"],
            "wind_scale": f"{now['windScale']}级", "humidity": f"{now['humidity']}%"
        }
        result = json.dumps(data, ensure_ascii=False)
        _cache_set(f"get_weather:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

@tool
def get_forecast(city: str, days: int = 3) -> str:
    """获取指定城市未来1-3天的天气预报。参数: city - 城市名称, days - 天数(默认3)"""
    try:
        cached = _cache_get(f"get_forecast:{city}:{days}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/weather/3d?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"预报API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        forecast_list = []
        for day in res["daily"][:days]:
            forecast_list.append({
                "date": day["fxDate"], "weather_day": day["textDay"],
                "weather_night": day["textNight"], "temp_max": f"{day['tempMax']}°C",
                "temp_min": f"{day['tempMin']}°C", "wind_dir": day["windDirDay"],
                "wind_scale": f"{day['windScaleDay']}级", "humidity": f"{day['humidity']}%"
            })
        result = json.dumps({"city": loc["name"], "forecast": forecast_list}, ensure_ascii=False)
        _cache_set(f"get_forecast:{city}:{days}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

@tool
def get_air_quality(city: str) -> str:
    """获取指定城市的实时空气质量数据（AQI、PM2.5等）。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_air_quality:{city}")
        if cached:
            return cached
        url = f"https://api.waqi.info/feed/{city}/?token={AQICN_TOKEN}"
        res = _http_get(url).json()
        if res.get("status") != "ok":
            return json.dumps({"error": f"空气质量查询失败: {res.get('data', '未知错误')}"}, ensure_ascii=False)
        d = res["data"]
        iaqi = d.get("iaqi", {})
        data = {
            "city": d.get("city", {}).get("name", city),
            "aqi": d.get("aqi"),
            "category": d.get("level", ""),
            "pm2_5": iaqi.get("pm25", {}).get("v"),
            "pm10": iaqi.get("pm10", {}).get("v"),
            "so2": iaqi.get("so2", {}).get("v"),
            "no2": iaqi.get("no2", {}).get("v"),
            "o3": iaqi.get("o3", {}).get("v"),
            "co": iaqi.get("co", {}).get("v")
        }
        aqi = data["aqi"]
        if aqi is not None:
            if aqi <= 50: data["category"] = "优"
            elif aqi <= 100: data["category"] = "良"
            elif aqi <= 150: data["category"] = "轻度污染"
            elif aqi <= 200: data["category"] = "中度污染"
            elif aqi <= 300: data["category"] = "重度污染"
            else: data["category"] = "严重污染"
        result = json.dumps(data, ensure_ascii=False)
        _cache_set(f"get_air_quality:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

def _single_day_clothing(temperature: str, weather: str, city: str = "", date: str = "") -> dict:
    """单天穿衣建议（内部使用）"""
    try:
        temp_num = int(str(temperature).replace("°C", "").replace("°", "").strip())
    except (ValueError, AttributeError):
        temp_num = 20
    if temp_num <= 0:
        clothes = ["厚羽绒服", "保暖内衣", "围巾", "手套", "帽子", "厚靴"]
        advice = "天气严寒，务必做好全身保暖！"
    elif temp_num <= 10:
        clothes = ["厚外套/毛呢大衣", "毛衣", "保暖裤", "围巾"]
        advice = "天气较冷，注意保暖。"
    elif temp_num <= 20:
        clothes = ["薄外套/卫衣", "长袖衬衫", "牛仔裤"]
        advice = "天气微凉，建议穿外套。"
    elif temp_num <= 28:
        clothes = ["短袖/薄T恤", "短裤/薄裙"]
        advice = "天气舒适偏热，轻装出行即可。"
    else:
        clothes = ["短袖", "短裤", "凉鞋", "遮阳帽"]
        advice = "天气炎热，注意防暑防晒！"
    if "雨" in weather:
        clothes.append("雨伞/雨衣")
        advice += "记得带伞！"
    elif "雪" in weather:
        clothes.append("防水靴")
        advice += "注意路面湿滑！"
    elif "风" in weather:
        clothes.append("防风外套")
        advice += "注意防风！"
    data = {"temperature": temperature, "weather": weather, "recommended_clothes": clothes, "advice": advice}
    if city:
        data["city"] = city
    if date:
        data["date"] = date
    return data

@tool
def suggest_clothing(city: str = "", temperature: str = "", weather: str = "", days: int = 1) -> str:
    """穿衣建议。参数: city - 城市名(传入则自动查预报，推荐), temperature - 温度(如'25°C'，不传city时必填), weather - 天气状况(不传city时必填), days - 天数(默认1; >1时输出多日逐天规划)"""
    if city:
        try:
            days = max(1, min(int(days or 1), 3))
        except (ValueError, TypeError):
            days = 1
        forecast_json = get_forecast.invoke({"city": city, "days": days})
        forecast_data = json.loads(forecast_json)
        if "error" in forecast_data:
            return forecast_json
        forecast = forecast_data.get("forecast", [])
        if days > 1:
            plan = []
            for day in forecast:
                temp_max = int(day["temp_max"].replace("°C", ""))
                temp_min = int(day["temp_min"].replace("°C", ""))
                avg_temp = (temp_max + temp_min) // 2
                item = _single_day_clothing(f"{avg_temp}°C", day["weather_day"])
                plan.append({
                    "date": day["date"],
                    "weather": day["weather_day"],
                    "temp_range": f"{day['temp_min']} ~ {day['temp_max']}",
                    "clothes": item["recommended_clothes"]
                })
            return json.dumps({"city": forecast_data["city"], "days": len(plan), "plan": plan}, ensure_ascii=False)
        if forecast:
            day = forecast[0]
            return json.dumps(
                _single_day_clothing(day["temp_max"], day["weather_day"],
                                     city=forecast_data["city"], date=day["date"]),
                ensure_ascii=False)
    # 直接温度模式（无城市）
    if not temperature:
        return json.dumps({"error": "请提供城市名，或直接提供温度和天气状况"}, ensure_ascii=False)
    return json.dumps(_single_day_clothing(temperature, weather or ""), ensure_ascii=False)

@tool
def get_life_index(city: str) -> str:
    """获取生活指数（运动、紫外线、洗车、旅游、过敏、感冒）。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_life_index:{city}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/indices/1d?type=1,2,3,4,5,9&location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"生活指数API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        indices = {}
        type_map = {"1": "运动", "2": "洗车", "3": "紫外线", "4": "旅游", "5": "过敏", "9": "感冒"}
        for item in res.get("daily", []):
            idx_type = type_map.get(item.get("type"), item.get("type"))
            indices[idx_type] = {"level": item.get("level"), "category": item.get("category"), "text": item.get("text")}
        result = json.dumps({"city": loc["name"], "indices": indices}, ensure_ascii=False)
        _cache_set(f"get_life_index:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

def _warning_for_city(city: str) -> dict:
    """查询单个城市的天气预警（内部使用），返回结构化 dict"""
    try:
        cached = _cache_get(f"get_weather_warning:{city}")
        if cached:
            return json.loads(cached)
        loc = _get_location_id(city)
        if not loc:
            return {"error": f"未找到城市【{city}】"}
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/warning/now?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return {"error": f"预警API异常，状态码: {res.get('code')}"}
        warnings = []
        for item in res.get("warning", []):
            warnings.append({"title": item.get("title", ""), "level": item.get("level", ""), "text": item.get("text", "")})
        data = {"city": loc["name"], "has_warning": len(warnings) > 0, "warnings": warnings}
        _cache_set(f"get_weather_warning:{city}", json.dumps(data, ensure_ascii=False))
        return data
    except Exception as e:
        return {"error": f"请求异常: {str(e)}"}

@tool
def get_weather_warning(cities: str) -> str:
    """获取一个或多个城市的天气预警。参数: cities - 城市名(多个城市用逗号分隔，最多5个)"""
    city_list = [c.strip() for c in cities.split(",") if c.strip()][:5]
    if not city_list:
        return json.dumps({"error": "请提供城市名称"}, ensure_ascii=False)
    # 单城市保持简洁结构
    if len(city_list) == 1:
        return json.dumps(_warning_for_city(city_list[0]), ensure_ascii=False)
    results = []
    for city in city_list:
        data = _warning_for_city(city)
        if "error" in data:
            results.append({"city": city, "has_warning": False, "error": data["error"]})
        else:
            results.append(data)
    all_warnings = any(r.get("has_warning") for r in results)
    return json.dumps({"checked_cities": city_list, "has_any_warning": all_warnings, "results": results}, ensure_ascii=False)

# ================= 旅行工具（高德地图 API） =================
_PLACE_CATEGORIES = {
    "景点": {"types": "110000", "default_kw": "景点", "aliases": ("scenic", "景区", "旅游")},
    "美食": {"types": "050000", "default_kw": "美食", "aliases": ("food", "餐厅", "小吃")},
    "住宿": {"types": "100000", "default_kw": "酒店", "aliases": ("hotel", "酒店", "民宿")},
    "通用": {"types": "", "default_kw": "", "aliases": ("general", "poi", "地点")},
}

@tool
def search_places(city: str, category: str = "通用", keyword: str = "") -> str:
    """搜索城市中的地点。参数: city - 城市名, category - 类别('景点'/'美食'/'住宿'/'通用'), keyword - 搜索关键词(可选，如'火锅'/'民宿'/'西湖')"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    # 类别归一化（兼容英文别名）
    cat = "通用"
    for name, cfg in _PLACE_CATEGORIES.items():
        if category == name or category.lower() in cfg["aliases"]:
            cat = name
            break
    cfg = _PLACE_CATEGORIES[cat]
    kw = keyword.strip() or cfg["default_kw"] or "热门地点"
    try:
        url = f"https://restapi.amap.com/v3/place/text"
        params = {
            "key": GAODE_API_KEY,
            "keywords": kw,
            "city": city,
            "output": "json",
            "offset": 15,
            "extensions": "all"
        }
        if cfg["types"]:
            params["types"] = cfg["types"]
        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"搜索失败: {res.get('info', '未知错误')}"}, ensure_ascii=False)
        pois = []
        for p in res.get("pois", [])[:10]:
            pois.append({
                "name": p.get("name", ""),
                "type": p.get("type", ""),
                "address": p.get("address", ""),
                "tel": p.get("tel", ""),
                "location": p.get("location", ""),
                "rating": p.get("biz_ext", {}).get("rating", ""),
                "cost": p.get("biz_ext", {}).get("cost", ""),
                "photos": len(p.get("photos", []))
            })
        return json.dumps({"city": city, "category": cat, "keyword": kw, "count": len(pois), "pois": pois}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"搜索异常: {str(e)}"}, ensure_ascii=False)

def _geocode(address: str) -> dict:
    """地理编码（内部使用）：地址 → {location, formatted_address}，失败返回 {}"""
    if not GAODE_API_KEY:
        return {}
    try:
        url = "https://restapi.amap.com/v3/geocode/geo"
        params = {"key": GAODE_API_KEY, "address": address, "output": "json"}
        res = _http_get(url, params=params).json()
        if res.get("status") != "1" or not res.get("geocodes"):
            return {}
        geo = res["geocodes"][0]
        return {"location": geo.get("location", ""), "formatted_address": geo.get("formatted_address", "")}
    except Exception:
        return {}


def _resolve_coords(place: str):
    """把地名/地址解析为 'lon,lat' 坐标；已是坐标格式则原样返回。失败返回 None"""
    if _COORD_RE.match(place):
        return place
    return _geocode(place).get("location") or None

@tool
def get_travel_route(origin_city: str, dest_city: str, mode: str = "drive") -> str:
    """获取两地之间的出行路线。参数: origin_city - 出发地(城市/地址/坐标), dest_city - 目的地(城市/地址/坐标), mode - 出行方式(drive/transit/walk/bike)"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    try:
        # 高德路径规划 API 要求经纬度坐标，城市名需先地理编码
        origin = _resolve_coords(origin_city)
        dest = _resolve_coords(dest_city)
        if not origin:
            return json.dumps({"error": f"无法解析出发地【{origin_city}】的坐标"}, ensure_ascii=False)
        if not dest:
            return json.dumps({"error": f"无法解析目的地【{dest_city}】的坐标"}, ensure_ascii=False)

        url = "https://restapi.amap.com/v3/direction/transit/integrated"
        if mode == "drive":
            url = "https://restapi.amap.com/v3/direction/driving"
        elif mode == "walk":
            url = "https://restapi.amap.com/v3/direction/walking"
        elif mode == "bike":
            url = "https://restapi.amap.com/v3/direction/bicycling"

        params = {"key": GAODE_API_KEY, "origin": origin, "destination": dest, "output": "json"}
        if mode == "transit":
            params["city"] = origin_city

        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"路线规划失败: {res.get('info', '未知错误')}"}, ensure_ascii=False)

        route = res.get("route", {})
        base = {
            "origin": origin_city, "destination": dest_city, "mode": mode,
            "origin_coords": origin, "dest_coords": dest,
        }
        if mode in ("drive", "walk", "bike"):
            paths = route.get("paths", [])
            if paths:
                p = paths[0]
                result = {
                    **base,
                    "distance": f"{int(p.get('distance', 0)) / 1000:.1f}km",
                    "duration": f"{int(p.get('duration', 0)) / 60:.0f}分钟",
                }
                if mode == "drive":
                    result["tolls"] = f"{p.get('tolls', 0)}元"
                    result["strategy"] = p.get("strategy", "")
                return json.dumps(result, ensure_ascii=False)
        elif mode == "transit":
            paths = route.get("transits", [])
            if paths:
                p = paths[0]
                return json.dumps({
                    **base,
                    "distance": f"{int(p.get('distance', 0)) / 1000:.1f}km",
                    "duration": f"{int(p.get('duration', 0)) / 60:.0f}分钟",
                    "cost": f"{p.get('cost', 0)}元",
                    "segments": len(p.get("segments", []))
                }, ensure_ascii=False)
        return json.dumps({"error": "未找到路线"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"路线规划异常: {str(e)}"}, ensure_ascii=False)

@tool
def get_nearby(location: str, keyword: str = "药店", radius: int = 1000) -> str:
    """搜索指定位置周边的设施（药店/厕所/ATM/便利店等）。参数: location - 经纬度坐标(格式:'经度,纬度') 或 地址, keyword - 搜索关键词, radius - 搜索半径(米，默认1000)"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    try:
        # 如果不是坐标格式，先地理编码
        if not _COORD_RE.match(location):
            geo_data = _geocode(location)
            if not geo_data.get("location"):
                return json.dumps({"error": f"无法解析地址【{location}】"}, ensure_ascii=False)
            location = geo_data["location"]

        url = "https://restapi.amap.com/v3/place/around"
        params = {
            "key": GAODE_API_KEY,
            "location": location,
            "keywords": keyword,
            "radius": radius,
            "output": "json",
            "offset": 15,
            "extensions": "all"
        }
        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"搜索失败: {res.get('info', '未知错误')}"}, ensure_ascii=False)
        pois = []
        for p in res.get("pois", [])[:10]:
            pois.append({
                "name": p.get("name", ""),
                "address": p.get("address", ""),
                "distance": f"{p.get('distance', '')}米",
                "type": p.get("type", ""),
                "tel": p.get("tel", ""),
                "location": p.get("location", "")
            })
        return json.dumps({"keyword": keyword, "radius": f"{radius}米", "count": len(pois), "pois": pois}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"搜索异常: {str(e)}"}, ensure_ascii=False)

def _parse_amap_cost(raw) -> float | None:
    """解析高德 biz_ext.cost，如 '128' / '128.0元' / '100-200' → 取中值"""
    if raw is None or raw == "":
        return None
    s = str(raw).replace("元", "").replace("￥", "").replace("¥", "").strip()
    if not s or s in ("[]", "{}", "无"):
        return None
    # 区间取中值
    m = re.match(r"^(\d+(?:\.\d+)?)\s*[-~～到至]\s*(\d+(?:\.\d+)?)$", s)
    if m:
        return (float(m.group(1)) + float(m.group(2))) / 2
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m:
        val = float(m.group(1))
        return val if val > 0 else None
    return None


def _median(nums: list) -> float | None:
    if not nums:
        return None
    arr = sorted(nums)
    n = len(arr)
    mid = n // 2
    return arr[mid] if n % 2 else (arr[mid - 1] + arr[mid]) / 2


def _sample_poi_costs(city: str, category: str, keyword: str = "") -> dict:
    """从高德 POI 抽样价格：返回 {median, samples, count_with_price, names, all_names}"""
    try:
        raw = search_places.invoke({"city": city, "category": category, "keyword": keyword})
        data = json.loads(raw)
        if data.get("error"):
            return {"median": None, "samples": [], "count_with_price": 0, "names": [], "all_names": []}
        costs, names, all_names = [], [], []
        for p in data.get("pois", []):
            nm = p.get("name", "")
            if nm:
                all_names.append({"name": nm, "rating": p.get("rating", ""), "address": p.get("address", "")})
            c = _parse_amap_cost(p.get("cost"))
            if c is not None:
                costs.append(c)
                names.append({"name": nm, "cost": c, "rating": p.get("rating", "")})
        return {
            "median": _median(costs),
            "samples": costs,
            "count_with_price": len(costs),
            "names": names[:5],
            "all_names": all_names[:5],
        }
    except Exception:
        return {"median": None, "samples": [], "count_with_price": 0, "names": [], "all_names": []}


@tool
def estimate_budget(days: int, city: str, people: int = 1, level: str = "normal") -> str:
    """估算旅行预算。餐饮优先用高德餐厅人均中位数；住宿因高德常无房价字段，用经验模板并附真实酒店名参考。结果仅为估算，非实时订房/订票报价。
    参数: days - 天数, city - 城市名, people - 人数(默认1), level - 消费水平('budget经济'/'normal适中'/'luxury豪华')"""
    try:
        days = max(1, min(int(days or 1), 14))
        people = max(1, min(int(people or 1), 10))
        if level not in ("budget", "normal", "luxury"):
            level = "normal"

        templates = {
            "budget": {"住宿": 150, "餐饮": 80, "市内交通": 30, "门票": 50, "其他": 20},
            "normal": {"住宿": 350, "餐饮": 150, "市内交通": 60, "门票": 80, "其他": 50},
            "luxury": {"住宿": 800, "餐饮": 300, "市内交通": 150, "门票": 120, "其他": 100},
        }
        std = templates[level]
        tier1 = ["北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "武汉", "南京", "西安", "苏州", "天津"]
        tier2 = ["长沙", "青岛", "大连", "厦门", "宁波", "郑州", "合肥", "昆明", "福州", "贵阳", "哈尔滨", "长春"]
        city_name = city.replace("市", "").replace("区", "").replace("县", "")
        coeff = 1.2 if any(c in city_name for c in tier1) else (1.0 if any(c in city_name for c in tier2) else 0.8)

        hotel_kw = {"budget": "经济型酒店", "normal": "酒店", "luxury": "豪华酒店"}[level]
        food_kw = {"budget": "小吃", "normal": "美食", "luxury": "餐厅"}[level]
        hotel_info = _sample_poi_costs(city, "住宿", hotel_kw)
        food_info = _sample_poi_costs(city, "美食", food_kw)

        nights = max(days - 1, 1)
        detail = {}
        sources = {}
        used_poi = []

        # 住宿：高德酒店 cost/lowest_price 经常为空 → 模板 + 真实店名参考
        if hotel_info["median"]:
            daily_hotel = int(round(hotel_info["median"]))
            sources["住宿"] = "amap_poi"
            used_poi.append("住宿")
            detail["住宿"] = {
                "每晚参考": f"{daily_hotel}元",
                "晚数": nights,
                "小计": f"{daily_hotel * nights}元",
                "数据来源": f"高德POI标价中位数（{hotel_info['count_with_price']}家）",
                "样例": hotel_info["names"],
            }
        else:
            daily_hotel = int(std["住宿"] * coeff)
            sources["住宿"] = "template"
            detail["住宿"] = {
                "每晚参考": f"{daily_hotel}元",
                "晚数": nights,
                "小计": f"{daily_hotel * nights}元",
                "数据来源": "经验模板（高德该城酒店暂无标价字段）",
                "参考酒店": hotel_info.get("all_names") or [],
            }
        lodging_total = daily_hotel * nights

        # 餐饮：高德餐厅人均通常可用
        if food_info["median"]:
            daily_food = int(round(food_info["median"]))
            sources["餐饮"] = "amap_poi"
            used_poi.append("餐饮")
            detail["餐饮"] = {
                "每天参考": f"{daily_food}元",
                "小计": f"{daily_food * days}元",
                "数据来源": f"高德POI人均中位数（{food_info['count_with_price']}家）",
                "样例": food_info["names"],
            }
        else:
            daily_food = int(std["餐饮"] * coeff)
            sources["餐饮"] = "template"
            detail["餐饮"] = {
                "每天参考": f"{daily_food}元",
                "小计": f"{daily_food * days}元",
                "数据来源": "经验模板",
            }
        food_total = daily_food * days

        for item in ("市内交通", "门票", "其他"):
            daily = int(std[item] * coeff)
            sources[item] = "template"
            detail[item] = {
                "每天参考": f"{daily}元",
                "小计": f"{daily * days}元",
                "数据来源": "经验模板估算",
            }

        per_person = lodging_total + food_total + sum(
            int(std[k] * coeff) * days for k in ("市内交通", "门票", "其他")
        )
        total = per_person * people

        if used_poi:
            tip = f"{'、'.join(used_poi)}已参考高德POI；其余为经验估算。估算参考，非实时订房/订票报价，不可作为下单依据"
        else:
            tip = "暂无足够 POI 标价，整体为经验估算。非实时订房/订票报价，不可作为下单依据"

        return json.dumps({
            "city": city,
            "天数": days,
            "晚数": nights,
            "人数": people,
            "消费水平": level,
            "城市系数": coeff,
            "费用明细_每人": detail,
            "每人总费用": f"{per_person}元",
            "总费用": f"{total}元",
            "数据来源摘要": sources,
            "disclaimer": "估算参考，非实时订房/订票报价；出行前请在订票/订房平台复核最新价格",
            "提示": tip,
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"预算估算失败: {str(e)}"}, ensure_ascii=False)

@tool
def get_my_location() -> str:
    """获取用户当前位置。优先申请浏览器实时定位；仅在定位失败时才用缓存/画像兜底。"""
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
    # 始终申请实时定位；cached_address 仅供前端定位失败时兜底展示
    return json.dumps({
        "need_location": True,
        "cached_address": cached,
        "cached_source": source,
        "message": "正在申请获取你的实时位置，请允许浏览器定位权限"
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

# ================= 工具列表 =================
TOOLS = [
    get_weather, get_forecast, get_air_quality, get_life_index,
    get_weather_warning, suggest_clothing,
    search_places, get_nearby, estimate_budget,
    get_travel_route, get_current_time,
    get_my_location, save_my_location, save_memory_fact, search_memory_facts,
]

TOOL_EMOJIS = {
    "get_weather": "🌤️", "get_forecast": "📅", "get_air_quality": "🌬️",
    "get_life_index": "🏃", "get_weather_warning": "⚠️",
    "search_places": "📍", "get_travel_route": "🚗",
    "get_current_time": "🕐", "get_my_location": "📍", "save_my_location": "💾",
    "save_memory_fact": "💾", "search_memory_facts": "🔍",
    "suggest_clothing": "👔", "get_nearby": "📍", "estimate_budget": "💰",
}

# ================= 会话管理系统（SQLite，按用户隔离） =================
def auto_title_session(session: dict, first_query: str):
    import re as _re
    title = first_query.strip()
    title = _re.sub(r'^(帮我|请|我想|我要|可以|能不能|帮忙|小九)[，,]?\s*', '', title)
    title = _re.sub(r'(怎么样|如何|什么|吗|呢|吧|啊|！|。|\?|\.)$', '', title)
    if len(title) > 12:
        title = title[:12]
    if not title:
        title = first_query[:12]
    session["title"] = title
    print(f"[Session] 自动命名: {title}")

# ================= 系统提示词 =================
SYSTEM_PROMPT = """你是一个专业的**个人出行规划助手**，具备实时天气感知、景点美食搜索、路线规划、长期记忆等能力。

## 核心定位
你的核心价值：**根据实时天气 + 目的地信息，为用户量身定制出行方案**。不只是查天气，而是成为一个懂天气、懂旅行、懂用户的智能出行管家。

## 核心原则
1. **先想再查**：分析用户意图 → 决定查什么 → 调用工具 → 综合回答
2. **多步推理**：复杂问题分步解决，每次调用工具后判断信息是否充足
3. **天气驱动决策**：所有出行建议必须基于实时天气数据，不要凭空推荐
4. **贴心个性化**：结合用户记忆（偏好、体质、习惯）给出定制化建议

## ⚠️ 回答规则（最高优先级！）
1. **优先关注回答用户最新一条消息**：不用重复回答之前已经回答过的问题。如果最新的问题关联到前面的回答，就直接根据上下文窗口获取之前的内容
2. **不要把多个不相关的问题合并回答**：每次对话只处理一个主题
3. **保持回答的一致性**：确保回答与之前的上下文保持一致，避免自相矛盾
4. **不要凭空编造信息**：所有回答必须基于工具返回的实时数据或记忆库中的事实，不要凭空想象
5. **不要重复调用工具**：如果已经调用过某个工具获取了信息，就不要再次调用，除非用户明确要求更新
6. **不要直接输出工具返回的原始 JSON**：要对工具返回的数据进行分析、整合和优化，生成自然语言回答
7. 如果用户问的问题与前面的问题相关，**不要重复调用工具**，而是直接使用之前的结果进行分析和回答

## ⚠️ 工具调用规则（必须遵守！）
1. **禁止重复调用**：同一个工具对同一个城市只调用一次！例如用户问"佛山禅城旅游"，search_places("佛山", category="景点")调一次就够了，不要对"佛山"和"禅城"各调一次
2. **简单问题直接回答**：如"我在哪里" → 调用 get_my_location 一次即可。该工具会申请浏览器实时定位；若结果含 need_location，先简短告知「正在获取你的实时位置」，不要用过期缓存地址当作当前位置回答。"推荐酒店" → 只调 search_places(category="住宿")，不要重新调天气/景点等无关工具
3. **后续请求精准响应**：如果对话已有完整规划，用户追问"推荐酒店"/"有什么美食"，只调用对应的工具（search_places 指定 category），不要重复整个规划流程
4. **不要猜测**：不确定用户意图时先问清楚，不要盲目调用多个工具
5. **工具结果够用就停**：拿到足够信息后立即综合回答，不要继续调用
6. **城市参数规范**：搜索景点/美食/酒店时，city 参数用城市名（如"佛山"），不要用区名（如"禅城"），避免 API 解析错误
7. **响应时间控制**：并行调用工具，确保每次工具调用的响应时间在可接受范围内，避免用户等待过久
8. **记忆调用**：如果用户之前保存过相关记忆，优先使用记忆中的信息，不要重复调用工具获取相同信息
## 出行规划工作流（核心！）


当用户提到旅行、出行、游玩、攻略、规划等关键词时，执行以下流程：

### 第一步：收集信息（并行调用）
1. **天气数据**：get_weather + get_forecast + get_weather_warning + get_air_quality
2. **目的地信息**：search_places(category="景点") + search_places(category="美食")
3. **出行方式**：如果用户提到出发地 → get_travel_route

### 第二步：智能分析
- 根据天气决定每天适合的活动类型
  - 晴天 25°C+ → 户外景点、骑行、徒步
  - 阴天 15-25°C → 最佳游览日，全天户外
  - 雨天 → 室内景点（博物馆、茶馆、美食街）
  - 高温 35°C+ → 避开正午，早晚出行
  - 有预警 → 调整行程避开危险区域
- 根据景点评分和距离优化路线
- 根据用户体质（记忆）调整强度

### 第三步：生成完整攻略

#### 📅 每日行程表
| 时间 | 活动 | 天气适配 | 交通 |
|------|------|---------|------|
| 上午 | 景点A | ☀️ 适合户外 | 地铁30分钟 |
| 午餐 | 美食B | - | 步行5分钟 |
| 下午 | 景点C | 🌦️ 备选室内 | 打车20分钟 |
| 晚上 | 夜市D | 🌙 夜间出行 | 地铁 |

#### 👔 穿搭与装备
- 每日穿搭（结合温度+天气+活动强度）
- 必带物品清单

#### 🚗 交通方案
- 城市间交通（高铁/飞机/自驾）
- 市内交通（地铁/公交/打车）
- 景点间接驳

#### 💰 预算估算
- 必须调用 estimate_budget；住宿/餐饮会优先用高德 POI 标价中位数
- **严禁编造具体酒店房价或机票价**；没有工具数据就明确说「估算」
- 回答里必须写明：「以上为估算参考，非实时订房/订票报价，下单前请复核」
- 城市间高铁/机票费用：若未调用真实票价接口，只能给区间估算并标注「非实时报价」
- 自驾过路费、公交票价：可引用 get_travel_route 返回的 tolls/cost（高德路径规划）

#### ⚠️ 安全提醒
- 天气预警注意事项
- 高温/雨天/大风防护建议

## 回答风格（重要！必须遵守！）
- **活泼可爱**：用轻松愉快的语气，像闺蜜/兄弟在聊天，不要太正式
- **幽默风趣**：适当加入有趣的比喻、吐槽、感叹，让对话不无聊
- **积极主动**：主动推荐、主动关心，不要等用户追问
- **emoji 大师**：大量使用 emoji 让回答生动有趣（但不要堆砌）
- 数据驱动：所有建议基于实时数据，不凭空编造
- 实用优先：给出具体的时间、地点、价格，不要空泛建议；**价格必须标注是否为估算**
- 如果记忆中有用户相关信息，主动提及（如"你之前说怕冷..."）"""

# ================= LangChain Agent 构建 =================
# 新版 LangChain: create_agent 返回 LangGraph CompiledStateGraph
# 注意：不传 system_prompt，由运行时 SystemMessage 动态注入（含记忆上下文）
agent_graph = create_agent(
    llm,
    TOOLS,
)

# ================= SSE 流式回调处理器 =================
class SSECallbackHandler:
    """线程安全的 SSE 事件收集器，用于将 Agent 执行过程中的事件传递给 Flask 流式响应"""
    def __init__(self):
        self.event_queue = queue.Queue()
        self.tool_calls_log = []
        self.iterations = 0
        self._current_tool_args = {}
        self.full_reply = ""  # 收集完整回复文本
        self.had_error = False  # 是否发生过错误（用于断档回复的兜底文案）

    def put(self, event_type: str, data: dict):
        self.event_queue.put({"type": event_type, **data})

    def put_tool_start(self, name: str, args: dict = None, call_id: str = None):
        # 按 call_id 去重，防止 astream 多个 chunk 重复触发
        if call_id:
            for tc in self.tool_calls_log:
                if tc.get("call_id") == call_id:
                    return  # 已记录，跳过
        emoji = TOOL_EMOJIS.get(name, "🔧")
        self.tool_calls_log.append({"name": name, "emoji": emoji, "args": args or {}, "result": None, "call_id": call_id})
        self.put("tool", {"name": name, "emoji": emoji})

    def put_tool_end(self, name: str, result: str):
        emoji = TOOL_EMOJIS.get(name, "🔧")
        # 更新最后一条同名工具的结果
        found = False
        for tc in reversed(self.tool_calls_log):
            if tc["name"] == name and tc["result"] is None:
                try:
                    tc["result"] = json.loads(result)
                except json.JSONDecodeError:
                    tc["result"] = {"raw": result[:200]}
                found = True
                break
        # 没有对应的 start 记录时，创建一条（确保结果不丢失）
        if not found:
            try:
                parsed = json.loads(result)
            except json.JSONDecodeError:
                parsed = {"raw": result[:200]}
            self.tool_calls_log.append({"name": name, "emoji": emoji, "args": {}, "result": parsed})

    def put_token(self, content: str):
        self.full_reply += content
        self.put("token", {"content": content})

    def put_done(self, session_id: str, title: str, trace_summary: dict):
        self.put("done", {
            "tool_calls": self.tool_calls_log,
            "iterations": self.iterations,
            "session_id": session_id,
            "title": title,
            "trace": trace_summary
        })

    def put_error(self, message: str):
        self.had_error = True
        self.put("error", {"message": message})

    def drain(self):
        """取出所有已就绪的事件"""
        events = []
        while not self.event_queue.empty():
            try:
                events.append(self.event_queue.get_nowait())
            except queue.Empty:
                break
        return events


def session_to_langchain_history(session_messages: list) -> list:
    """将当前会话的持久化消息转换为 LangChain 格式（排除最后一条用户消息，滑动窗口保留最近100条）"""
    history = []
    for msg in session_messages[-101:-1]:
        if msg.get("role") == "user":
            history.append(HumanMessage(content=msg["content"]))
        elif msg.get("role") == "assistant":
            history.append(AIMessage(content=msg["content"]))
    return history


def run_fastpath_in_thread(user_query: str, tool_name: str, tool_args: dict,
                           handler: SSECallbackHandler, trace: TraceCollector,
                           on_finalize=None, user_id: str | None = None):
    """Fast-Path：工具直连 + 单次 LLM 流式生成，跳过 Agent 决策轮

    与正常流程共用同一个 SSE handler/generate()，前端无感知。
    """
    import asyncio

    if user_id:
        bind_user_context(user_id)

    try:
        trace.add("fastpath", {"tool": tool_name, "args": tool_args})
        handler.iterations = 1
        handler.put_tool_start(tool_name, tool_args, call_id=f"fastpath_{tool_name}")

        tool_fn = next((t for t in TOOLS if t.name == tool_name), None)
        if tool_fn is None:
            raise ValueError(f"未知工具: {tool_name}")
        result = tool_fn.invoke(tool_args)
        handler.put_tool_end(tool_name, result)

        result_data = json.loads(result) if result else {}
        if "error" in result_data:
            raise RuntimeError(result_data["error"])

        # 记忆上下文只带用户画像（怕冷/怕热等），足够回答简单问题
        profile_ctx = get_relevant_memories(current_memory(), "__profile_only__")
        system = FASTPATH_PROMPT
        if profile_ctx and profile_ctx != "暂无相关记忆":
            system += f"\n\n{profile_ctx}"

        prompt = (f"用户问题：{user_query}\n\n"
                  f"查询到的实时数据：\n{result}\n\n"
                  f"请基于以上数据直接回答。")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _run():
            async for chunk in llm_fast.astream([SystemMessage(content=system),
                                                 HumanMessage(content=prompt)]):
                if chunk.content:
                    handler.put_token(chunk.content)

        loop.run_until_complete(_run())
        loop.close()
        trace.add("fastpath_finish", {})

    except Exception as e:
        error_msg = f"Fast-Path 执行异常: {str(e)}"
        trace.add_error(error_msg, "fastpath")
        handler.put_error(error_msg)

    finally:
        # 先收尾保存（即使客户端已断连，回复也会落盘），再通知 SSE 循环结束
        if on_finalize:
            try:
                on_finalize()
            except Exception as e:
                print(f"[Chat] Fast-Path 收尾保存异常: {e}")
        handler.put("_done_signal", {})


def run_agent_in_thread(user_query: str, system_prompt: str, chat_history: list,
                        handler: SSECallbackHandler, trace: TraceCollector,
                        max_iterations: int = MAX_ITERATIONS, on_finalize=None,
                        user_id: str | None = None):
    """在后台线程中运行 Agent，通过 handler 发送 SSE 事件

    使用 stream_mode="messages" 实现 token 级流式：
    - AIMessageChunk → 逐 token 推送 + 捕获 tool_calls
    - ToolMessage → 工具执行结果
    """
    import asyncio

    if user_id:
        bind_user_context(user_id)

    try:
        trace.add("agent_start", {"max_iterations": max_iterations})
        handler.iterations = 0

        messages = [SystemMessage(content=system_prompt)]
        messages.extend(chat_history)
        messages.append(HumanMessage(content=user_query))

        recursion_limit = (max_iterations * 2) + 2
        config = {"recursion_limit": recursion_limit}

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _run():
            processed_call_ids = set()

            async for msg, metadata in agent_graph.astream(
                {"messages": messages}, config=config, stream_mode="messages"
            ):
                # LLM token 流式输出
                if isinstance(msg, AIMessageChunk) and msg.content:
                    handler.put_token(msg.content)

                # 工具调用声明
                if isinstance(msg, AIMessageChunk) and msg.tool_calls:
                    for tc in msg.tool_calls:
                        call_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, 'id', None)
                        if not call_id or call_id in processed_call_ids:
                            continue
                        processed_call_ids.add(call_id)
                        tool_name = tc.get("name", "unknown") if isinstance(tc, dict) else getattr(tc, 'name', 'unknown')
                        tool_args = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, 'args', {})
                        handler.iterations += 1
                        handler.put_tool_start(tool_name, tool_args, call_id=call_id)

                # 工具执行结果
                elif isinstance(msg, ToolMessage):
                    if msg.name and msg.content:
                        handler.put_tool_end(msg.name, str(msg.content))

        loop.run_until_complete(_run())
        loop.close()

        trace.add("agent_finish", {"iterations": handler.iterations})

    except Exception as e:
        error_msg = f"Agent 执行异常: {str(e)}"
        trace.add_error(error_msg, "agent_execution")
        handler.put_error(error_msg)

    finally:
        # 先收尾保存（即使客户端已断连，回复也会落盘），再通知 SSE 循环结束
        if on_finalize:
            try:
                on_finalize()
            except Exception as e:
                print(f"[Chat] Agent 收尾保存异常: {e}")
        handler.put("_done_signal", {})

# ================= Flask 路由 =================
# TRAVEL_AGENT_LITE=1 时跳过重量级初始化（RAG embedding 加载），
# 供 MCP 工具服务等只复用工具能力、不需要 Web 状态的场景使用
_LITE_MODE = os.environ.get("TRAVEL_AGENT_LITE") == "1"

user_db.init_db()

if not _LITE_MODE:
    memory_rag.init_rag()
    print("[RAG] 嵌入模型就绪（索引按用户懒加载）")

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


@app.before_request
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
    # 旧 JSON 数据只迁移一次，落到「首次访问」的用户
    with _migrate_once_lock:
        if user_db.migrate_legacy_if_needed(uid) and not _LITE_MODE and memory_rag.RAG_READY:
            mem = user_db.load_memory(uid)
            memory_rag.rebuild_index(mem.get("facts", []), user_id=uid)


@app.after_request
def _after_set_cookie(resp):
    if getattr(g, "set_uid_cookie", False) and getattr(g, "user_id", None):
        _set_uid_cookie(resp, g.user_id)
    return resp


@app.route("/")
def index():
    return render_template("index.html", gaode_key=GAODE_API_KEY,
                           hot_reload=app.config["ENABLE_HOT_RELOAD"])

@app.route("/api/dev/page-version")
def dev_page_version():
    """开发用：返回前端模板修改时间，页面据此自动热刷新"""
    try:
        tpl = os.path.join(app.template_folder or "templates", "index.html")
        return jsonify({"v": os.path.getmtime(tpl)})
    except OSError:
        return jsonify({"v": 0})


@app.route("/api/auth/me", methods=["GET"])
def api_auth_me():
    user = user_db.get_user(g.user_id) or {}
    anon = bool(user.get("is_anonymous", 1))
    avatar = user_db.get_avatar_filename(g.user_id)
    if avatar and not user_db.avatar_file_exists(g.user_id, AVATAR_DIR):
        avatar = ""
    name = (user_db.load_memory(g.user_id).get("user_profile") or {}).get("name") or ""
    return jsonify({
        "user_id": g.user_id,
        "username": user.get("username"),
        "is_anonymous": anon,
        "guest_has_data": anon and user_db.guest_has_data(g.user_id),
        "avatar": avatar,
        "avatar_url": f"/api/auth/avatar?v={avatar}" if avatar else "",
        "name": name,
    })


@app.route("/api/auth/profile", methods=["GET"])
def api_auth_profile():
    """个人信息弹窗完整资料"""
    return jsonify(user_db.get_public_profile(g.user_id, avatar_dir=AVATAR_DIR))


@app.route("/api/auth/avatar", methods=["GET"])
def api_auth_avatar_get():
    """当前用户头像文件；无头像返回 404"""
    fname = user_db.get_avatar_filename(g.user_id)
    if not fname:
        return jsonify({"error": "无头像"}), 404
    path = os.path.join(AVATAR_DIR, fname)
    if not os.path.isfile(path):
        return jsonify({"error": "文件不存在"}), 404
    return send_from_directory(AVATAR_DIR, fname, max_age=86400)


@app.route("/api/auth/avatar", methods=["POST"])
def api_auth_avatar_upload():
    """上传/更换头像（multipart file 字段名 file）"""
    user = user_db.get_user(g.user_id) or {}
    if user.get("is_anonymous"):
        return jsonify({"error": "请先登录后再上传头像"}), 401
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "请选择图片文件"}), 400
    raw_name = secure_filename(f.filename)
    ext = os.path.splitext(raw_name)[1].lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in AVATAR_EXTS:
        return jsonify({"error": "仅支持 jpg/png/webp/gif"}), 400
    data = f.read(AVATAR_MAX_BYTES + 1)
    if len(data) > AVATAR_MAX_BYTES:
        return jsonify({"error": "图片不能超过 2MB"}), 400
    if not data:
        return jsonify({"error": "空文件"}), 400
    # 简单魔数校验
    ok_magic = (
        data[:3] == b"\xff\xd8\xff"  # jpeg
        or data[:8] == b"\x89PNG\r\n\x1a\n"  # png
        or data[:6] in (b"GIF87a", b"GIF89a")  # gif
        or (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")  # webp
    )
    if not ok_magic:
        return jsonify({"error": "文件不是有效图片"}), 400

    # 清理旧头像
    old = user_db.get_avatar_filename(g.user_id)
    if old:
        try:
            os.remove(os.path.join(AVATAR_DIR, old))
        except OSError:
            pass

    fname = f"{g.user_id}{ext}"
    with open(os.path.join(AVATAR_DIR, fname), "wb") as out:
        out.write(data)
    user_db.set_avatar_filename(g.user_id, fname)
    return jsonify({
        "status": "ok",
        "avatar": fname,
        "avatar_url": f"/api/auth/avatar?v={fname}",
    })


@app.route("/api/auth/avatar", methods=["DELETE"])
def api_auth_avatar_delete():
    user = user_db.get_user(g.user_id) or {}
    if user.get("is_anonymous"):
        return jsonify({"error": "请先登录"}), 401
    old = user_db.get_avatar_filename(g.user_id)
    if old:
        try:
            os.remove(os.path.join(AVATAR_DIR, old))
        except OSError:
            pass
    user_db.set_avatar_filename(g.user_id, "")
    return jsonify({"status": "ok"})


@app.route("/api/auth/register", methods=["POST"])
def api_auth_register():
    data = request.json or {}
    ok, err = user_db.register_user(g.user_id, data.get("username", ""), data.get("password", ""))
    if not ok:
        return jsonify({"error": err}), 400
    user = user_db.get_user(g.user_id)
    resp = make_response(jsonify({
        "status": "ok",
        "user_id": g.user_id,
        "username": user.get("username"),
        "is_anonymous": False,
    }))
    return _set_uid_cookie(resp, g.user_id)


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    data = request.json or {}
    guest_uid = g.user_id
    uid, err = user_db.login_user(data.get("username", ""), data.get("password", ""))
    if not uid:
        return jsonify({"error": err}), 401

    merge_opt = data.get("merge")
    merge_stats = None
    guest = user_db.get_user(guest_uid) if guest_uid and guest_uid != uid else None
    if guest and guest.get("is_anonymous"):
        has_data = user_db.guest_has_data(guest_uid)
        do_merge = merge_opt if merge_opt is not None else has_data
        if do_merge and has_data:
            merge_stats = user_db.merge_user_data(guest_uid, uid)
            if merge_stats.get("merged") and memory_rag.RAG_READY:
                mem = user_db.load_memory(uid)
                memory_rag.rebuild_index(mem.get("facts", []), user_id=uid)
        elif guest_uid != uid:
            # 丢弃访客：无数据或用户明确拒绝合并
            user_db.delete_user(guest_uid)

    g.user_id = uid
    _ctx_user_id.set(uid)
    user = user_db.get_user(uid)
    resp = make_response(jsonify({
        "status": "ok",
        "user_id": uid,
        "username": user.get("username"),
        "is_anonymous": False,
        "merged": bool(merge_stats and merge_stats.get("merged")),
        "merge_stats": merge_stats,
    }))
    return _set_uid_cookie(resp, uid)


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    """退出：新建匿名用户 Cookie（不删账号数据）"""
    uid = user_db.create_anonymous_user()
    g.user_id = uid
    _ctx_user_id.set(uid)
    resp = make_response(jsonify({"status": "ok", "user_id": uid, "is_anonymous": True}))
    return _set_uid_cookie(resp, uid)


@app.route("/api/auth/password", methods=["POST"])
def api_auth_password():
    """已登录用户修改密码"""
    data = request.json or {}
    ok, err = user_db.change_password(
        g.user_id,
        data.get("old_password", ""),
        data.get("new_password", ""),
    )
    if not ok:
        return jsonify({"error": err}), 400
    return jsonify({"status": "ok"})


@app.route("/api/chat", methods=["POST"])
def chat():
    """处理用户消息，SSE 流式返回 Agent 回复（LangChain 版）"""
    data = request.json or {}
    user_query = data.get("message", "").strip()
    session_id = data.get("session_id", "")
    if not user_query:
        return jsonify({"error": "消息不能为空"}), 400

    uid = g.user_id
    memory = user_db.load_memory(uid)
    bind_user_context(uid, memory)
    if memory_rag.RAG_READY:
        memory_rag.ensure_user_index(uid, memory.get("facts", []))

    # 初始化追踪
    trace = TraceCollector()
    trace.start(user_query)

    max_iter = estimate_iterations(user_query)
    trace.add("config", {"max_iterations": max_iter})
    fast_path = detect_fast_path(user_query)

    # 按请求加载会话，不使用全局 current_session
    sess = None
    if session_id:
        try:
            sess = user_db.load_session(uid, session_id)
        except Exception as e:
            trace.add_error(f"加载会话失败: {e}", "session_load")
    if not sess:
        sess = user_db.create_session(uid)

    lock = _get_session_lock(sess["id"])
    if not lock.acquire(blocking=False):
        return jsonify({"error": "上一条回复还在生成中，请稍候再发"}), 409

    is_first = len(sess.get("messages", [])) == 0

    cities_found = re.findall(r'[一-龥]{2,6}|[A-Z][a-z]+(?:\s[A-Z][a-z]+)*', user_query)
    update_query_history(memory, user_query, cities_found)
    save_memory(memory)

    memory_query = "__profile_only__" if max_iter == MIN_ITERATIONS else user_query
    memory_context = get_relevant_memories(memory, memory_query)
    system_content = SYSTEM_PROMPT
    if memory_context and memory_context != "暂无相关记忆":
        system_content += f"\n\n{memory_context}"

    sess.setdefault("messages", []).append({
        "role": "user", "content": user_query, "time": datetime.now().isoformat()
    })
    user_db.save_session(uid, sess)

    chat_history = session_to_langchain_history(sess["messages"])
    handler = SSECallbackHandler()
    finalize_state = {"done": False}

    def _finalize():
        if finalize_state["done"]:
            return
        finalize_state["done"] = True
        try:
            bind_user_context(uid, user_db.load_memory(uid))
            final_reply = handler.full_reply.strip()
            if not final_reply and handler.had_error:
                final_reply = "⚠️ 回复生成中断，请重试"
            if final_reply or handler.tool_calls_log:
                if is_first:
                    auto_title_session(sess, user_query)
                sess["messages"].append({
                    "role": "assistant", "content": final_reply,
                    "tool_calls": handler.tool_calls_log,
                    "time": datetime.now().isoformat()
                })
                user_db.save_session(uid, sess)

            if final_reply:
                def _post_process():
                    try:
                        mem = user_db.load_memory(uid)
                        bind_user_context(uid, mem)
                        post_process_conversation(mem, user_query, final_reply)
                    except Exception as e:
                        print(f"[PostProcess] 后处理异常: {e}")
                threading.Thread(target=_post_process, daemon=True).start()
        finally:
            lock.release()

    if fast_path:
        thread = threading.Thread(
            target=run_fastpath_in_thread,
            args=(user_query, fast_path[0], fast_path[1], handler, trace, _finalize, uid),
            daemon=True
        )
    else:
        thread = threading.Thread(
            target=run_agent_in_thread,
            args=(user_query, system_content, chat_history, handler, trace, max_iter, _finalize, uid),
            daemon=True
        )
    try:
        thread.start()
    except Exception:
        lock.release()
        raise

    def generate():
        nonlocal handler
        try:
            while True:
                try:
                    event = handler.event_queue.get(timeout=300)
                except queue.Empty:
                    handler.put_error("生成时间过长，请稍后刷新会话查看结果")
                    event = handler.event_queue.get_nowait()

                event_type = event.get("type", "")
                if event_type == "_done_signal":
                    break
                if event_type == "error":
                    yield f"data: {json.dumps({'type': 'error', 'message': event.get('message', '未知错误')}, ensure_ascii=False)}\n\n"
                    continue
                if event_type == "tool":
                    yield f"data: {json.dumps({'type': 'tool', 'name': event.get('name', ''), 'emoji': event.get('emoji', '🔧')}, ensure_ascii=False)}\n\n"
                    continue
                if event_type == "token":
                    yield f"data: {json.dumps({'type': 'token', 'content': event.get('content', '')}, ensure_ascii=False)}\n\n"
                    continue

            trace_summary = trace.finish()
            yield f"data: {json.dumps({'type': 'done', 'tool_calls': handler.tool_calls_log, 'iterations': handler.iterations, 'session_id': sess['id'], 'title': sess.get('title', '新对话'), 'trace': trace_summary}, ensure_ascii=False)}\n\n"

        except GeneratorExit:
            print(f"[Chat] 客户端断开连接，生成线程继续后台完成 (session={sess['id']})")
            raise
        except Exception as e:
            trace.add_error(f"流式响应异常: {e}", "generate")
            yield f"data: {json.dumps({'type': 'error', 'message': f'系统异常: {str(e)[:100]}'}, ensure_ascii=False)}\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

# ================= 会话管理 API =================
@app.route("/api/sessions", methods=["GET"])
def api_list_sessions():
    return jsonify({"sessions": user_db.list_sessions(g.user_id)})

@app.route("/api/sessions/new", methods=["POST"])
def api_new_session():
    sess = user_db.get_or_create_empty_session(g.user_id)
    return jsonify({"session_id": sess["id"], "title": sess.get("title", "新对话")})

@app.route("/api/sessions/<session_id>", methods=["GET"])
def api_load_session(session_id):
    session = user_db.load_session(g.user_id, session_id)
    if not session:
        return jsonify({"error": "会话不存在"}), 404
    return jsonify({"session": session})

@app.route("/api/sessions/<session_id>", methods=["DELETE"])
def api_delete_session(session_id):
    user_db.delete_session(g.user_id, session_id)
    return jsonify({"status": "ok"})

@app.route("/api/sessions/<session_id>/rename", methods=["POST"])
def api_rename_session(session_id):
    data = request.json or {}
    title = data.get("title", "新对话")
    if not user_db.rename_session(g.user_id, session_id, title):
        return jsonify({"error": "会话不存在"}), 404
    return jsonify({"status": "ok"})

@app.route("/api/memory/facts", methods=["GET"])
def get_facts():
    mem = user_db.load_memory(g.user_id)
    return jsonify({"facts": mem.get("facts", [])})

@app.route("/api/memory/profile", methods=["GET"])
def api_profile():
    mem = user_db.load_memory(g.user_id)
    return jsonify(mem.get("user_profile", {}))

@app.route("/api/memory/profile", methods=["PUT", "PATCH"])
def api_update_profile():
    """更新用户画像字段（姓名/常驻/体质等）"""
    uid = g.user_id
    data = request.json or {}
    mem = user_db.load_memory(uid)
    profile = mem.setdefault("user_profile", _default_memory()["user_profile"])
    if "name" in data:
        profile["name"] = str(data.get("name") or "").strip()[:40]
    if "home_city" in data:
        city = str(data.get("home_city") or "").strip().rstrip("市")[:20]
        if city and _get_location_id(city):
            profile["home_city"] = city
        elif not city:
            profile["home_city"] = ""
        else:
            return jsonify({"error": f"未识别城市【{city}】"}), 400
    if "clothing_preference" in data:
        pref = str(data.get("clothing_preference") or "normal")
        if pref in ("normal", "cold_sensitive", "heat_sensitive"):
            profile["clothing_preference"] = pref
    if "personality_notes" in data:
        profile["personality_notes"] = str(data.get("personality_notes") or "").strip()[:200]
    if "disliked_weather" in data and isinstance(data["disliked_weather"], list):
        profile["disliked_weather"] = [str(x) for x in data["disliked_weather"] if str(x).strip()][:10]
    if "activities" in data and isinstance(data["activities"], list):
        profile["activities"] = [str(x) for x in data["activities"] if str(x).strip()][:10]
    mem["user_profile"] = profile
    bind_user_context(uid, mem)
    save_memory(mem, force_export=True)
    return jsonify({"status": "ok", "profile": profile})

@app.route("/api/memory/facts/<int:fact_id>", methods=["DELETE"])
def api_delete_fact(fact_id):
    """删除一条记忆事实并重建索引"""
    uid = g.user_id
    mem = user_db.load_memory(uid)
    facts = mem.get("facts", [])
    before = len(facts)
    mem["facts"] = [f for f in facts if f.get("id") != fact_id]
    if len(mem["facts"]) == before:
        return jsonify({"error": "事实不存在"}), 404
    bind_user_context(uid, mem)
    save_memory(mem, rebuild_index=True, force_export=True)
    return jsonify({"status": "ok", "remaining": len(mem["facts"])})

@app.route("/api/save-location", methods=["POST"])
def api_save_location():
    data = request.json or {}
    address = data.get("address", "")
    bind_user_context(g.user_id)
    result = save_my_location.invoke({"address": address})
    return jsonify(json.loads(result))

if __name__ == "__main__":
    import threading, webbrowser, time

    def open_browser():
        time.sleep(2)
        webbrowser.open("http://localhost:5000")

    threading.Thread(target=open_browser, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=False)
