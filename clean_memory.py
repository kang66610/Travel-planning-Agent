"""
clean_memory.py — 记忆库清洗脚本

按用户清洗 SQLite 里的记忆：丢掉噪声事实、合并重复，并用和风地理接口核对城市。
旧的 agent_memory.json 由服务启动时的一次性迁移处理，这里不再读写。

用法：
    python clean_memory.py            # 清洗事实最多的用户
    python clean_memory.py --user=ID  # 指定用户
    python clean_memory.py --dry-run  # 只打印，不写盘
"""
import re
import sys
from datetime import datetime

from backend import db as user_db
from backend import memory_rag
from backend.services.memory import _is_noise_fact, _normalize_category
from backend.tools.geo import _get_location_id

DUP_THRESHOLD = 0.85
DRY_RUN = "--dry-run" in sys.argv
_JUNK_WORDS = (
    "我", "你", "帮", "想", "去", "说", "规划", "怎么", "什么", "刚才", "知道",
    "大学", "读书", "体育", "中心", "校区", "附近", "天气", "攻略",
)


def is_real_city(name: str) -> bool:
    try:
        return bool(_get_location_id(name))
    except Exception as e:
        print(f"[警告] 城市校验请求失败 ({name}): {e}，保守保留")
        return True


def clean_favorite_cities(memory: dict) -> list:
    profile = memory.get("user_profile", {})
    kept, dropped = [], []
    for name in profile.get("favorite_cities", []):
        name = (name or "").strip().rstrip("市")
        if not name or len(name) < 2 or len(name) > 4 or any(w in name for w in _JUNK_WORDS):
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

    cleaned, noise_n = [], 0
    for fact in facts:
        content = fact.get("content", "")
        if _is_noise_fact(content):
            noise_n += 1
            print(f"  [噪声] #{fact.get('id')} '{content[:36]}'")
            continue
        fact["category"] = _normalize_category(fact.get("category", "general"))
        cleaned.append(fact)
    facts = cleaned
    before_dedup = len(facts)

    seen = {}
    for fact in facts:
        key = fact["content"].strip()
        if key not in seen or fact.get("access_count", 0) > seen[key].get("access_count", 0):
            seen[key] = fact
    facts = list(seen.values())

    if memory_rag.RAG_READY:
        clusters = memory_rag.find_duplicate_clusters(facts, threshold=DUP_THRESHOLD)
        drop_ids = set()
        for cluster in clusters:
            cluster.sort(key=lambda f: (-f.get("access_count", 0), f.get("created", "")))
            keeper = cluster[0]
            for dup in cluster[1:]:
                keeper["access_count"] = keeper.get("access_count", 0) + dup.get("access_count", 0)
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
    profile = memory.setdefault("user_profile", {})
    for fact in memory.get("facts", []):
        content = fact.get("content", "")
        if not profile.get("home_city"):
            match = re.search(r"(?:老家|家乡|住在|居住在|来自)(?:是|在)?([\u4e00-\u9fff]{2,6})", content)
            if match:
                city = match.group(1).rstrip("的人市")
                if len(city) >= 2 and is_real_city(city):
                    profile["home_city"] = city
                    print(f"  [画像] home_city ← {city}")
        if "怕热" in content:
            profile["clothing_preference"] = "heat_sensitive"
        elif "怕冷" in content:
            profile["clothing_preference"] = "cold_sensitive"
        if "喜欢下雨" in content or "喜欢雨" in content:
            notes = profile.get("personality_notes") or ""
            if "喜欢下雨天" not in notes:
                profile["personality_notes"] = (notes + "；喜欢下雨天").strip("；")
    favs = []
    for name in profile.get("favorite_cities", []):
        if name not in favs and len(name) <= 5:
            favs.append(name)
    profile["favorite_cities"] = favs[:15]
    memory["user_profile"] = profile


def _pick_user(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    with user_db.get_conn() as conn:
        row = conn.execute(
            """SELECT user_id FROM facts GROUP BY user_id
               ORDER BY COUNT(*) DESC LIMIT 1"""
        ).fetchone()
        if not row:
            row = conn.execute("SELECT id AS user_id FROM users LIMIT 1").fetchone()
        return row["user_id"] if row else None


def main():
    user_id = None
    for arg in sys.argv[1:]:
        if arg.startswith("--user="):
            user_id = arg.split("=", 1)[1].strip()

    user_db.init_db()
    user_id = _pick_user(user_id)
    if not user_id:
        print("SQLite 中没有用户")
        return
    memory = user_db.load_memory(user_id)
    print(f"[SQLite] 清洗用户 {user_id[:12]}…")

    print("=" * 50)
    print(f"清洗前: {len(memory.get('facts', []))} 条事实, "
          f"{len(memory.get('user_profile', {}).get('favorite_cities', []))} 个城市")
    print("=" * 50)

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
    with user_db.get_user_lock(user_id):
        user_db.save_memory(user_id, memory)
    print(f"[完成] 已写回 SQLite 用户 {user_id[:12]}… ({datetime.now().strftime('%H:%M:%S')})")

    if memory_rag.RAG_READY:
        memory_rag.rebuild_index(memory.get("facts", []), user_id=user_id)
        print("[完成] FAISS 索引已重建")


if __name__ == "__main__":
    main()
