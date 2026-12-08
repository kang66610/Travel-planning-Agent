"""
clean_memory.py — 记忆库一次性清洗脚本

功能：
1. 清洗 user_profile.favorite_cities 中的垃圾条目
   （旧版正则把任意中文片段当城市收录，现通过和风 Geo API 逐条验证）
2. 对 facts 做语义去重（embedding 相似度 >= 阈值视为重复，合并访问记录）
3. 清洗后重建 FAISS 索引

用法：
    python clean_memory.py            # 执行清洗
    python clean_memory.py --dry-run  # 只打印将做的改动，不写盘
"""
import json
import os
import re
import sys
import shutil
from datetime import datetime

import requests
from dotenv import load_dotenv

load_dotenv()


def _env(key: str) -> str:
    if key not in os.environ:
        raise RuntimeError(f"缺少环境变量 {key}，请在 .env 中配置")
    val = os.environ[key].strip()
    if not val:
        raise RuntimeError(f"环境变量 {key} 不能为空，请在 .env 中配置")
    return val


from backend import memory_rag

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_JSON = os.path.join(BASE_DIR, "agent_memory.json")
BACKUP_JSON = os.path.join(BASE_DIR, "agent_memory.backup.json")

QWEATHER_API_KEY = _env("QWEATHER_API_KEY")
QWEATHER_HOST = _env("QWEATHER_HOST")

DUP_THRESHOLD = 0.85
DRY_RUN = "--dry-run" in sys.argv


# 与 backend.runtime._is_noise_fact 保持一致的噪声规则（脚本独立可跑，不依赖 Flask 启动）
_NOISE_PATTERNS = [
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
_NOISE_RE = [re.compile(p) for p in _NOISE_PATTERNS]

_CAT_ALIASES = {
    "个人信息": "personal", "个人": "personal", "偏好": "preference", "喜好": "preference",
    "计划": "plan", "旅行": "travel", "旅游": "travel", "健康": "health",
    "工作": "work", "其他": "general", "其他信息": "general",
}


def is_noise_fact(content: str) -> bool:
    c = (content or "").strip()
    if len(c) < 4 or len(c) > 80:
        return True
    # 瞬时 GPS / 过细地址
    if any(k in c for k in ("街道", "号附近", "经纬度", "殡仪馆", "烈士")):
        return True
    # 模糊空话
    if c in ("你是罗定人",) or c.endswith("的需求"):
        return True
    return any(p.search(c) for p in _NOISE_RE)


def is_real_city(name: str) -> bool:
    """通过和风 Geo API 验证是否为真实城市"""
    if not QWEATHER_API_KEY:
        print("[警告] 未配置 QWEATHER_API_KEY，城市校验跳过（全部保留）")
        return True
    try:
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/geo/v2/city/lookup?location={name}&key={QWEATHER_API_KEY}"
        res = requests.get(url, timeout=10).json()
        return res.get("code") == "200" and bool(res.get("location"))
    except Exception as e:
        print(f"[警告] 城市校验请求失败 ({name}): {e}，保守保留")
        return True


def clean_favorite_cities(memory: dict) -> list:
    profile = memory.get("user_profile", {})
    old = profile.get("favorite_cities", [])
    kept, dropped = [], []
    junk_words = ("我", "你", "帮", "想", "去", "说", "规划", "怎么", "什么", "刚才", "知道",
                  "大学", "读书", "体育", "中心", "校区", "附近", "天气", "攻略")
    for name in old:
        name = (name or "").strip().rstrip("市")
        # 本地初筛：真实城市通常 2-4 字，不含动词/机构词
        if not name or len(name) < 2 or len(name) > 4 or any(w in name for w in junk_words):
            dropped.append(name)
            continue
        if is_real_city(name):
            if name not in kept:
                kept.append(name)
        else:
            dropped.append(name)
    profile["favorite_cities"] = kept
    memory["user_profile"] = profile
    return dropped


def dedup_facts(memory: dict) -> tuple:
    """噪声过滤 + 精确去重 + 语义去重。返回 (删除噪声数, 合并重复数)。"""
    facts = memory.get("facts", [])
    if not facts:
        return 0, 0

    # 0. 噪声过滤 + 分类归一
    cleaned, noise_n = [], 0
    for f in facts:
        if is_noise_fact(f.get("content", "")):
            noise_n += 1
            print(f"  [噪声] #{f.get('id')} '{f.get('content', '')[:36]}'")
            continue
        cat = f.get("category", "general")
        f["category"] = _CAT_ALIASES.get(cat, cat)
        cleaned.append(f)
    facts = cleaned
    before_dedup = len(facts)

    # 1. 精确去重（内容完全相同的保留访问数最高的）
    seen = {}
    for f in facts:
        key = f["content"].strip()
        if key not in seen or f.get("access_count", 0) > seen[key].get("access_count", 0):
            seen[key] = f
    facts = list(seen.values())

    # 2. 语义去重
    if memory_rag.RAG_READY:
        clusters = memory_rag.find_duplicate_clusters(facts, threshold=DUP_THRESHOLD)
        drop_ids = set()
        for cluster in clusters:
            # 保留访问次数最多、创建最早的；其余合并后删除
            cluster.sort(key=lambda f: (-f.get("access_count", 0), f.get("created", "")))
            keeper = cluster[0]
            for dup in cluster[1:]:
                keeper["access_count"] = keeper.get("access_count", 0) + dup.get("access_count", 0)
                # 保留更短更清晰的表述
                if len(dup["content"]) < len(keeper["content"]) and len(dup["content"]) >= 6:
                    keeper["content"] = dup["content"]
                drop_ids.add(dup["id"])
                print(f"  [合并] #{dup['id']} '{dup['content'][:24]}' → #{keeper['id']} '{keeper['content'][:24]}'")
        facts = [f for f in facts if f["id"] not in drop_ids]
    else:
        print("[警告] RAG 未就绪，只做精确去重")

    memory["facts"] = facts
    return noise_n, before_dedup - len(facts)


def rebuild_profile_from_facts(memory: dict):
    """从清洗后的事实反哺画像：家乡、体质、偏好"""
    profile = memory.setdefault("user_profile", {})
    for f in memory.get("facts", []):
        c = f.get("content", "")
        if not profile.get("home_city"):
            m = re.search(r"(?:老家|家乡|住在|居住在|来自)(?:是|在)?([\u4e00-\u9fff]{2,6})", c)
            if m:
                city = m.group(1).rstrip("的人市")
                if len(city) >= 2 and is_real_city(city):
                    profile["home_city"] = city
                    print(f"  [画像] home_city ← {city}")
        if "怕热" in c:
            profile["clothing_preference"] = "heat_sensitive"
        elif "怕冷" in c:
            profile["clothing_preference"] = "cold_sensitive"
        if "喜欢下雨" in c or "喜欢雨" in c:
            # 不放 disliked；可写入 personality_notes
            notes = profile.get("personality_notes") or ""
            if "喜欢下雨天" not in notes:
                profile["personality_notes"] = (notes + "；喜欢下雨天").strip("；")
    # 城市列表去重截断
    favs = []
    for name in profile.get("favorite_cities", []):
        if name not in favs and len(name) <= 5:
            favs.append(name)
    profile["favorite_cities"] = favs[:15]
    memory["user_profile"] = profile


def main():
    from backend import db as user_db

    user_id = None
    for a in sys.argv[1:]:
        if a.startswith("--user="):
            user_id = a.split("=", 1)[1].strip()

    user_db.init_db()
    memory = None
    source = "json"

    if os.path.exists(MEMORY_JSON):
        with open(MEMORY_JSON, "r", encoding="utf-8") as f:
            memory = json.load(f)
    else:
        source = "sqlite"
        if not user_id:
            # 取最近有事实的用户，或任意用户
            with user_db.get_conn() as conn:
                row = conn.execute(
                    """SELECT user_id FROM facts GROUP BY user_id
                       ORDER BY COUNT(*) DESC LIMIT 1"""
                ).fetchone()
                if not row:
                    row = conn.execute("SELECT id AS user_id FROM users LIMIT 1").fetchone()
                user_id = row["user_id"] if row else None
        if not user_id:
            print("未找到 agent_memory.json，且 SQLite 中无用户")
            return
        memory = user_db.load_memory(user_id)
        print(f"[SQLite] 清洗用户 {user_id[:12]}…")

    print("=" * 50)
    print(f"清洗前: {len(memory.get('facts', []))} 条事实, "
          f"{len(memory.get('user_profile', {}).get('favorite_cities', []))} 个'城市'")
    print("=" * 50)

    # 初始化 RAG（语义去重需要 embedding 模型）
    print("[RAG] 初始化 embedding 模型...")
    memory_rag.init_rag()

    dropped_cities = clean_favorite_cities(memory)
    print(f"\n[城市清洗] 丢弃 {len(dropped_cities)} 条垃圾: {dropped_cities}")
    print(f"[城市清洗] 保留: {memory['user_profile']['favorite_cities']}")

    noise_n, dup_n = dedup_facts(memory)
    print(f"\n[事实清洗] 噪声删除 {noise_n} 条, 合并重复 {dup_n} 条")
    print(f"清洗后: {len(memory.get('facts', []))} 条事实")

    print("\n[画像重建]")
    rebuild_profile_from_facts(memory)
    print(f"  home_city={memory['user_profile'].get('home_city')!r}")
    print(f"  clothing={memory['user_profile'].get('clothing_preference')!r}")
    print(f"  favorite_cities={memory['user_profile'].get('favorite_cities')}")

    if DRY_RUN:
        print("\n[dry-run] 不写盘，未做任何修改")
        return

    memory["version"] = 2
    if source == "json":
        shutil.copy2(MEMORY_JSON, BACKUP_JSON)
        print(f"\n[备份] 原记忆库已备份到 {BACKUP_JSON}")
        with open(MEMORY_JSON, "w", encoding="utf-8") as f:
            json.dump(memory, f, ensure_ascii=False, indent=2)
        print(f"[完成] 已写入清洗后的记忆库 ({datetime.now().strftime('%H:%M:%S')})")
        uid_for_rag = "default"
    else:
        with user_db.get_user_lock(user_id):
            user_db.save_memory(user_id, memory)
        print(f"[完成] 已写回 SQLite 用户 {user_id[:12]}… ({datetime.now().strftime('%H:%M:%S')})")
        uid_for_rag = user_id

    # 重建向量索引
    if memory_rag.RAG_READY:
        memory_rag.rebuild_index(memory.get("facts", []), user_id=uid_for_rag)
        print("[完成] FAISS 索引已重建")


if __name__ == "__main__":
    main()
