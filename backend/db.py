"""
db.py — 多用户 SQLite 存储层
用户 / 会话 / 消息 / 画像 / 事实 / 定位 / 查询历史
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "app.db")

_local = threading.local()
_init_lock = threading.Lock()
_user_locks_guard = threading.Lock()
_user_locks: dict[str, threading.Lock] = {}

PBKDF2_ITERATIONS = 120_000


def _now() -> str:
    return datetime.now().isoformat()


def get_user_lock(user_id: str) -> threading.Lock:
    with _user_locks_guard:
        lock = _user_locks.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _user_locks[user_id] = lock
        return lock


def _connect() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_conn():
    """每线程复用连接；写操作外层自行 commit。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise


def init_db():
    with _init_lock:
        with get_conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE,
                    password_hash TEXT,
                    salt TEXT,
                    created_at TEXT NOT NULL,
                    is_anonymous INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL DEFAULT '新对话',
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, updated DESC);

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    tool_calls TEXT,
                    time TEXT NOT NULL,
                    seq INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, seq);

                CREATE TABLE IF NOT EXISTS user_profiles (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL DEFAULT '',
                    home_city TEXT NOT NULL DEFAULT '',
                    favorite_cities TEXT NOT NULL DEFAULT '[]',
                    clothing_preference TEXT NOT NULL DEFAULT 'normal',
                    disliked_weather TEXT NOT NULL DEFAULT '[]',
                    activities TEXT NOT NULL DEFAULT '[]',
                    personality_notes TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    importance TEXT NOT NULL DEFAULT 'medium',
                    source TEXT NOT NULL DEFAULT 'conversation',
                    created TEXT NOT NULL,
                    last_accessed TEXT NOT NULL,
                    access_count INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_facts_user ON facts(user_id);

                CREATE TABLE IF NOT EXISTS query_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    query TEXT NOT NULL,
                    cities TEXT NOT NULL DEFAULT '[]',
                    time TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_qh_user ON query_history(user_id, id DESC);

                CREATE TABLE IF NOT EXISTS locations (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    address TEXT NOT NULL DEFAULT '',
                    updated TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            # 用户名大小写不敏感唯一（允许多个 NULL = 多个匿名用户）
            try:
                conn.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase
                    ON users(username COLLATE NOCASE)
                    """
                )
            except sqlite3.IntegrityError as e:
                print(f"[DB] 创建用户名 NOCASE 唯一索引失败（可能已有大小写冲突）: {e}")
            # 头像字段（存量库用 ALTER 补齐）
            cols = {r[1] for r in conn.execute("PRAGMA table_info(user_profiles)").fetchall()}
            if "avatar" not in cols:
                conn.execute(
                    "ALTER TABLE user_profiles ADD COLUMN avatar TEXT NOT NULL DEFAULT ''"
                )
            conn.commit()


# ─── 密码 ───

def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS
    ).hex()
    return digest, salt


def verify_password(password: str, password_hash: str, salt: str) -> bool:
    digest, _ = hash_password(password, salt)
    return secrets.compare_digest(digest, password_hash)


# ─── 用户 ───

def create_anonymous_user() -> str:
    uid = secrets.token_hex(16)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, created_at, is_anonymous) VALUES (?,?,?,?,?,1)",
            (uid, None, None, None, _now()),
        )
        conn.execute(
            "INSERT INTO user_profiles (user_id) VALUES (?)",
            (uid,),
        )
        conn.commit()
    return uid


def get_user(user_id: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def get_user_by_username(username: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username.strip(),)
        ).fetchone()
        return dict(row) if row else None


def register_user(user_id: str, username: str, password: str) -> tuple[bool, str]:
    """在当前匿名用户上绑定账号；成功返回 (True, '')。"""
    username = (username or "").strip()
    if len(username) < 2 or len(username) > 32:
        return False, "用户名长度需 2–32 字符"
    if username.lower().startswith("__sys_"):
        return False, "该用户名不可用"
    if not password or len(password) < 6:
        return False, "密码至少 6 位"
    if get_user_by_username(username):
        return False, "用户名已被占用"
    user = get_user(user_id)
    if not user:
        return False, "用户不存在"
    if (user.get("username") or "").lower().startswith("__sys_"):
        return False, "系统账号不可注册绑定"
    if user.get("username") and not user.get("is_anonymous"):
        return False, "当前账号已登录，请先退出"
    digest, salt = hash_password(password)
    with get_conn() as conn:
        try:
            conn.execute(
                "UPDATE users SET username=?, password_hash=?, salt=?, is_anonymous=0 WHERE id=?",
                (username, digest, salt, user_id),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            return False, "用户名已被占用"
    return True, ""


def login_user(username: str, password: str) -> tuple[Optional[str], str]:
    user = get_user_by_username(username)
    if not user or not user.get("password_hash") or not user.get("salt"):
        return None, "用户名或密码错误"
    if not verify_password(password, user["password_hash"], user["salt"]):
        return None, "用户名或密码错误"
    return user["id"], ""


def change_password(user_id: str, old_password: str, new_password: str) -> tuple[bool, str]:
    user = get_user(user_id)
    if not user or user.get("is_anonymous") or not user.get("password_hash"):
        return False, "请先登录账号"
    if not old_password or not verify_password(old_password, user["password_hash"], user["salt"]):
        return False, "原密码错误"
    if not new_password or len(new_password) < 6:
        return False, "新密码至少 6 位"
    if old_password == new_password:
        return False, "新密码不能与原密码相同"
    digest, salt = hash_password(new_password)
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET password_hash=?, salt=? WHERE id=?",
            (digest, salt, user_id),
        )
        conn.commit()
    return True, ""


def get_avatar_filename(user_id: str) -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT avatar FROM user_profiles WHERE user_id=?", (user_id,)
        ).fetchone()
        return (row["avatar"] if row else "") or ""


def avatar_file_exists(user_id: str, base_dir: str | None = None) -> bool:
    """DB 有记录且磁盘文件存在才算有效头像。"""
    fname = get_avatar_filename(user_id)
    if not fname:
        return False
    root = base_dir or os.path.join(DATA_DIR, "avatars")
    path = os.path.join(root, fname)
    # 防路径穿越：只允许文件名
    if os.path.basename(fname) != fname:
        return False
    return os.path.isfile(path)


def set_avatar_filename(user_id: str, filename: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO user_profiles (user_id, avatar) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET avatar=excluded.avatar",
            (user_id, filename or ""),
        )
        conn.commit()


def get_public_profile(user_id: str, avatar_dir: str | None = None) -> dict:
    """供个人信息弹窗展示：账号 + 画像摘要。"""
    user = get_user(user_id) or {}
    mem = load_memory(user_id)
    profile = mem.get("user_profile") or default_profile()
    pref_map = {"normal": "正常", "cold_sensitive": "怕冷", "heat_sensitive": "怕热"}
    clothing = profile.get("clothing_preference") or "normal"
    avatar = get_avatar_filename(user_id)
    if avatar and not avatar_file_exists(user_id, avatar_dir):
        avatar = ""
    return {
        "user_id": user_id,
        "username": user.get("username"),
        "is_anonymous": bool(user.get("is_anonymous", 1)),
        "name": profile.get("name") or "",
        "home_city": profile.get("home_city") or "",
        "clothing_preference": clothing,
        "clothing_label": pref_map.get(clothing, clothing),
        "favorite_cities": profile.get("favorite_cities") or [],
        "personality_notes": profile.get("personality_notes") or "",
        "avatar": avatar,
        "avatar_url": f"/api/auth/avatar?v={avatar}" if avatar else "",
        "created_at": user.get("created_at") or "",
    }


def guest_has_data(user_id: str) -> bool:
    """访客是否有值得合并的会话/记忆/定位/画像。"""
    with get_conn() as conn:
        if conn.execute(
            "SELECT 1 FROM messages m JOIN sessions s ON s.id=m.session_id WHERE s.user_id=? LIMIT 1",
            (user_id,),
        ).fetchone():
            return True
        if conn.execute(
            "SELECT 1 FROM facts WHERE user_id=? LIMIT 1", (user_id,)
        ).fetchone():
            return True
        if conn.execute(
            "SELECT 1 FROM locations WHERE user_id=? AND address!='' LIMIT 1", (user_id,)
        ).fetchone():
            return True
        if conn.execute(
            "SELECT 1 FROM query_history WHERE user_id=? LIMIT 1", (user_id,)
        ).fetchone():
            return True
        # 访客改过画像（姓名/城市/体质/备注等）也应提示合并
        row = conn.execute(
            "SELECT name, home_city, clothing_preference, personality_notes, "
            "favorite_cities, disliked_weather, activities, avatar "
            "FROM user_profiles WHERE user_id=?",
            (user_id,),
        ).fetchone()
        if row:
            if (row["name"] or "").strip():
                return True
            if (row["home_city"] or "").strip():
                return True
            if (row["personality_notes"] or "").strip():
                return True
            if (row["avatar"] or "").strip():
                return True
            if (row["clothing_preference"] or "normal") != "normal":
                return True
            for col in ("favorite_cities", "disliked_weather", "activities"):
                try:
                    arr = json.loads(row[col] or "[]")
                    if isinstance(arr, list) and len(arr) > 0:
                        return True
                except json.JSONDecodeError:
                    pass
    return False


def delete_user(user_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        conn.commit()
        return cur.rowcount > 0


def merge_user_data(from_uid: str, to_uid: str) -> dict:
    """
    把 from_uid（通常是匿名访客）的会话/记忆/定位合并到 to_uid，然后删除 from_uid。
    """
    if not from_uid or not to_uid or from_uid == to_uid:
        return {"merged": False, "reason": "same_or_empty"}
    if not get_user(from_uid) or not get_user(to_uid):
        return {"merged": False, "reason": "user_missing"}

    stats = {"sessions": 0, "facts": 0, "queries": 0, "location": False, "merged": True}

    first, second = sorted([from_uid, to_uid])
    lock_a, lock_b = get_user_lock(first), get_user_lock(second)
    with lock_a:
        with lock_b:
            with get_conn() as conn:
                cur = conn.execute(
                    "UPDATE sessions SET user_id=? WHERE user_id=?", (to_uid, from_uid)
                )
                stats["sessions"] = cur.rowcount

                conn.execute(
                    "UPDATE facts SET user_id=? WHERE user_id=?", (to_uid, from_uid)
                )
                dups = conn.execute(
                    """
                    SELECT content, GROUP_CONCAT(id) AS ids, COUNT(*) AS c
                    FROM facts WHERE user_id=?
                    GROUP BY content HAVING c > 1
                    """,
                    (to_uid,),
                ).fetchall()
                removed = 0
                for d in dups:
                    ids = [int(x) for x in (d["ids"] or "").split(",") if x]
                    if len(ids) < 2:
                        continue
                    placeholders = ",".join("?" * len(ids))
                    rows = conn.execute(
                        f"SELECT id, access_count, created FROM facts WHERE id IN ({placeholders})",
                        ids,
                    ).fetchall()
                    rows = sorted(
                        rows,
                        key=lambda r: (-(r["access_count"] or 0), r["created"] or ""),
                    )
                    keep = rows[0]["id"]
                    for r in rows[1:]:
                        conn.execute("DELETE FROM facts WHERE id=?", (r["id"],))
                        removed += 1
                    extra = sum((r["access_count"] or 0) for r in rows[1:])
                    if extra:
                        conn.execute(
                            "UPDATE facts SET access_count = access_count + ? WHERE id=?",
                            (extra, keep),
                        )
                stats["facts"] = conn.execute(
                    "SELECT COUNT(*) c FROM facts WHERE user_id=?", (to_uid,)
                ).fetchone()["c"]
                stats["facts_dedup_removed"] = removed

                cur = conn.execute(
                    "UPDATE query_history SET user_id=? WHERE user_id=?", (to_uid, from_uid)
                )
                stats["queries"] = cur.rowcount
                conn.execute(
                    """
                    DELETE FROM query_history WHERE user_id=? AND id NOT IN (
                      SELECT id FROM query_history WHERE user_id=? ORDER BY id DESC LIMIT 50
                    )
                    """,
                    (to_uid, to_uid),
                )

                src_loc = conn.execute(
                    "SELECT address FROM locations WHERE user_id=?", (from_uid,)
                ).fetchone()
                dst_loc = conn.execute(
                    "SELECT address FROM locations WHERE user_id=?", (to_uid,)
                ).fetchone()
                if src_loc and (src_loc["address"] or "").strip():
                    if not dst_loc or not (dst_loc["address"] or "").strip():
                        conn.execute(
                            """
                            INSERT INTO locations (user_id, address, updated) VALUES (?,?,?)
                            ON CONFLICT(user_id) DO UPDATE SET address=excluded.address, updated=excluded.updated
                            """,
                            (to_uid, src_loc["address"], _now()),
                        )
                        stats["location"] = True
                conn.execute("DELETE FROM locations WHERE user_id=?", (from_uid,))

                src_p = conn.execute(
                    "SELECT * FROM user_profiles WHERE user_id=?", (from_uid,)
                ).fetchone()
                dst_p = conn.execute(
                    "SELECT * FROM user_profiles WHERE user_id=?", (to_uid,)
                ).fetchone()
                src_avatar = ""
                dst_avatar = ""
                try:
                    src_avatar = (src_p["avatar"] if src_p else "") or ""
                    dst_avatar = (dst_p["avatar"] if dst_p else "") or ""
                except (KeyError, IndexError, TypeError):
                    pass

                if src_p:
                    if not dst_p:
                        conn.execute(
                            "UPDATE user_profiles SET user_id=? WHERE user_id=?",
                            (to_uid, from_uid),
                        )
                    else:
                        sp, dp = _row_profile(src_p), _row_profile(dst_p)
                        name = dp["name"] or sp["name"]
                        home = dp["home_city"] or sp["home_city"]
                        clothing = dp["clothing_preference"]
                        if clothing == "normal" and sp["clothing_preference"] != "normal":
                            clothing = sp["clothing_preference"]
                        notes = dp["personality_notes"] or sp["personality_notes"]
                        favs = []
                        for x in (dp["favorite_cities"] or []) + (sp["favorite_cities"] or []):
                            if x and x not in favs:
                                favs.append(x)
                        dis = []
                        for x in (dp["disliked_weather"] or []) + (sp["disliked_weather"] or []):
                            if x and x not in dis:
                                dis.append(x)
                        acts = []
                        for x in (dp["activities"] or []) + (sp["activities"] or []):
                            if x and x not in acts:
                                acts.append(x)
                        conn.execute(
                            """UPDATE user_profiles SET name=?, home_city=?, favorite_cities=?,
                               clothing_preference=?, disliked_weather=?, activities=?, personality_notes=?
                               WHERE user_id=?""",
                            (
                                name, home,
                                json.dumps(favs[:15], ensure_ascii=False),
                                clothing,
                                json.dumps(dis[:10], ensure_ascii=False),
                                json.dumps(acts[:10], ensure_ascii=False),
                                notes, to_uid,
                            ),
                        )

                # 头像：目标为空则接管源文件并改名为目标 user_id
                if src_avatar and not dst_avatar:
                    avatar_root = os.path.join(DATA_DIR, "avatars")
                    src_path = os.path.join(avatar_root, os.path.basename(src_avatar))
                    if os.path.isfile(src_path):
                        ext = os.path.splitext(src_avatar)[1] or ".jpg"
                        new_name = f"{to_uid}{ext}"
                        dst_path = os.path.join(avatar_root, new_name)
                        try:
                            os.makedirs(avatar_root, exist_ok=True)
                            if os.path.abspath(src_path) != os.path.abspath(dst_path):
                                import shutil
                                shutil.move(src_path, dst_path)
                            conn.execute(
                                "UPDATE user_profiles SET avatar=? WHERE user_id=?",
                                (new_name, to_uid),
                            )
                            stats["avatar"] = True
                        except OSError as e:
                            print(f"[DB] 合并头像失败: {e}")
                elif src_avatar:
                    # 目标已有头像，丢掉源文件
                    try:
                        p = os.path.join(DATA_DIR, "avatars", os.path.basename(src_avatar))
                        if os.path.isfile(p):
                            os.remove(p)
                    except OSError:
                        pass

                conn.execute("DELETE FROM users WHERE id=?", (from_uid,))
                conn.commit()

    return stats


def ensure_system_user(key: str) -> str:
    """
    为 eval / MCP 等服务创建稳定的系统用户，id 记在 meta 表。
    key 例: 'eval' / 'mcp'
    """
    meta_key = f"sys_user_{key}"
    existing = _meta_get(meta_key)
    if existing and get_user(existing):
        return existing
    uid = create_anonymous_user()
    # 打上可识别用户名（无密码，不可交互登录）
    uname = f"__sys_{key}__"
    with get_conn() as conn:
        # 若用户名被占则加后缀
        base = uname
        n = 0
        while True:
            try:
                conn.execute(
                    "UPDATE users SET username=?, is_anonymous=1 WHERE id=?",
                    (uname, uid),
                )
                conn.commit()
                break
            except sqlite3.IntegrityError:
                n += 1
                uname = f"{base}{n}"
    _meta_set(meta_key, uid)
    print(f"[DB] 系统用户就绪 key={key} id={uid[:12]}…")
    return uid


def default_profile() -> dict:
    return {
        "name": "",
        "home_city": "",
        "favorite_cities": [],
        "clothing_preference": "normal",
        "disliked_weather": [],
        "activities": [],
        "personality_notes": "",
    }


def _row_profile(row: sqlite3.Row) -> dict:
    if not row:
        return default_profile()
    return {
        "name": row["name"] or "",
        "home_city": row["home_city"] or "",
        "favorite_cities": json.loads(row["favorite_cities"] or "[]"),
        "clothing_preference": row["clothing_preference"] or "normal",
        "disliked_weather": json.loads(row["disliked_weather"] or "[]"),
        "activities": json.loads(row["activities"] or "[]"),
        "personality_notes": row["personality_notes"] or "",
    }


# ─── 记忆（画像 + 事实 + 查询历史） ───

def load_memory(user_id: str) -> dict:
    with get_conn() as conn:
        prof = conn.execute(
            "SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not prof:
            conn.execute("INSERT OR IGNORE INTO user_profiles (user_id) VALUES (?)", (user_id,))
            conn.commit()
            profile = default_profile()
        else:
            profile = _row_profile(prof)

        fact_rows = conn.execute(
            "SELECT * FROM facts WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()
        facts = [
            {
                "id": r["id"],
                "content": r["content"],
                "category": r["category"],
                "importance": r["importance"],
                "source": r["source"],
                "created": r["created"],
                "last_accessed": r["last_accessed"],
                "access_count": r["access_count"],
            }
            for r in fact_rows
        ]

        qh_rows = conn.execute(
            "SELECT query, cities, time FROM query_history WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (user_id,),
        ).fetchall()
        query_history = [
            {"query": r["query"], "cities": json.loads(r["cities"] or "[]"), "time": r["time"]}
            for r in reversed(qh_rows)
        ]

    return {
        "version": 2,
        "user_id": user_id,
        "user_profile": profile,
        "facts": facts,
        "query_history": query_history,
    }


def save_memory(user_id: str, memory: dict, delete_fact_ids: set | None = None):
    """写回画像 + upsert 事实。默认不删除「快照中没有」的事实（防并发丢写）；
    仅删除 delete_fact_ids 中明确指定的 id。查询历史请用 append_query_history。
    调用方应持有 get_user_lock。"""
    profile = memory.get("user_profile") or default_profile()
    facts = memory.get("facts") or []
    delete_fact_ids = set(delete_fact_ids or memory.get("_deleted_fact_ids") or [])
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO user_profiles
              (user_id, name, home_city, favorite_cities, clothing_preference,
               disliked_weather, activities, personality_notes)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
              name=excluded.name,
              home_city=excluded.home_city,
              favorite_cities=excluded.favorite_cities,
              clothing_preference=excluded.clothing_preference,
              disliked_weather=excluded.disliked_weather,
              activities=excluded.activities,
              personality_notes=excluded.personality_notes
            """,
            (
                user_id,
                profile.get("name", ""),
                profile.get("home_city", ""),
                json.dumps(profile.get("favorite_cities") or [], ensure_ascii=False),
                profile.get("clothing_preference") or "normal",
                json.dumps(profile.get("disliked_weather") or [], ensure_ascii=False),
                json.dumps(profile.get("activities") or [], ensure_ascii=False),
                profile.get("personality_notes") or "",
            ),
        )

        existing = {
            r["id"]
            for r in conn.execute(
                "SELECT id FROM facts WHERE user_id = ?", (user_id,)
            ).fetchall()
        }
        for f in facts:
            fid = f.get("id")
            content = f.get("content") or ""
            if not content:
                continue
            # 合并产生的临时键（new:xxx）视为新插入
            if isinstance(fid, str) and str(fid).startswith("new:"):
                fid = None
            payload = (
                f.get("category") or "general",
                f.get("importance") or "medium",
                f.get("source") or "conversation",
                f.get("created") or _now(),
                f.get("last_accessed") or _now(),
                int(f.get("access_count") or 1),
                content,
            )
            if fid and fid in existing:
                conn.execute(
                    """UPDATE facts SET category=?, importance=?, source=?,
                       created=?, last_accessed=?, access_count=?, content=?
                       WHERE id=? AND user_id=?""",
                    (*payload, fid, user_id),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO facts
                       (user_id, content, category, importance, source, created, last_accessed, access_count)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (user_id, content, *payload[:6]),
                )
                f["id"] = cur.lastrowid

        for old_id in delete_fact_ids:
            try:
                oid = int(old_id)
            except (TypeError, ValueError):
                continue
            conn.execute("DELETE FROM facts WHERE id=? AND user_id=?", (oid, user_id))

        conn.commit()


def append_query_history(user_id: str, item: dict, keep: int = 50):
    """追加一条查询历史并裁剪，避免全表 DELETE 重写造成并发覆盖。"""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO query_history (user_id, query, cities, time) VALUES (?,?,?,?)",
            (
                user_id,
                (item or {}).get("query") or "",
                json.dumps((item or {}).get("cities") or [], ensure_ascii=False),
                (item or {}).get("time") or _now(),
            ),
        )
        # 删除超出保留数量的旧记录
        conn.execute(
            """
            DELETE FROM query_history
            WHERE user_id = ?
              AND id NOT IN (
                SELECT id FROM query_history WHERE user_id = ?
                ORDER BY id DESC LIMIT ?
              )
            """,
            (user_id, user_id, keep),
        )
        conn.commit()


# ─── 定位 ───

def get_location(user_id: str) -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT address FROM locations WHERE user_id = ?", (user_id,)
        ).fetchone()
        return (row["address"] if row else "") or ""


def save_location(user_id: str, address: str):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO locations (user_id, address, updated) VALUES (?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET address=excluded.address, updated=excluded.updated
            """,
            (user_id, address, _now()),
        )
        conn.commit()


# ─── 会话 ───

def _gen_session_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + secrets.token_hex(3)


def create_session(user_id: str) -> dict:
    sid = _gen_session_id()
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, title, created, updated) VALUES (?,?,?,?,?)",
            (sid, user_id, "新对话", now, now),
        )
        conn.commit()
    return {"id": sid, "user_id": user_id, "title": "新对话", "created": now, "updated": now, "messages": []}


def load_session(user_id: str, session_id: str) -> Optional[dict]:
    with get_conn() as conn:
        s = conn.execute(
            "SELECT * FROM sessions WHERE id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
        if not s:
            return None
        msgs = conn.execute(
            "SELECT role, content, tool_calls, time FROM messages WHERE session_id = ? ORDER BY seq, id",
            (session_id,),
        ).fetchall()
    messages = []
    for m in msgs:
        item = {"role": m["role"], "content": m["content"] or "", "time": m["time"]}
        if m["tool_calls"]:
            try:
                item["tool_calls"] = json.loads(m["tool_calls"])
            except json.JSONDecodeError:
                item["tool_calls"] = []
        messages.append(item)
    return {
        "id": s["id"],
        "user_id": s["user_id"],
        "title": s["title"],
        "created": s["created"],
        "updated": s["updated"],
        "messages": messages,
    }


def save_session(user_id: str, session: dict, force: bool = False):
    """保存会话。持用户锁；拒绝用更短的消息列表覆盖（防流式并发丢消息）。
    force=True 时允许缩短（清空等场景）。"""
    sid = session["id"]
    lock = get_user_lock(user_id)
    with lock:
        with get_conn() as conn:
            owned = conn.execute(
                "SELECT id FROM sessions WHERE id = ? AND user_id = ?", (sid, user_id)
            ).fetchone()
            if not owned:
                raise PermissionError("会话不属于当前用户")
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM messages WHERE session_id = ?", (sid,)
            ).fetchone()
            db_count = int(row["c"] if row else 0)
            new_msgs = list(session.get("messages") or [])
            if not force and db_count > 0 and len(new_msgs) < db_count:
                # 过期快照：合并为「DB 已有 + 调用方多出来的尾部」
                existing = conn.execute(
                    "SELECT role, content, tool_calls, time FROM messages WHERE session_id = ? ORDER BY seq, id",
                    (sid,),
                ).fetchall()
                merged = []
                for m in existing:
                    item = {"role": m["role"], "content": m["content"] or "", "time": m["time"]}
                    if m["tool_calls"]:
                        try:
                            item["tool_calls"] = json.loads(m["tool_calls"])
                        except json.JSONDecodeError:
                            item["tool_calls"] = []
                    merged.append(item)
                # 追加调用方比 DB 更多的后缀（按内容+role 简单对齐）
                if len(new_msgs) > len(merged):
                    merged.extend(new_msgs[len(merged):])
                elif new_msgs:
                    # 同长度或更短：用新列表中最后几条更新尾部（例如补全 assistant）
                    for i, msg in enumerate(new_msgs):
                        if i < len(merged):
                            if (msg.get("content") or "") and len(msg.get("content") or "") >= len(merged[i].get("content") or ""):
                                merged[i] = msg
                            elif msg.get("tool_calls") and not merged[i].get("tool_calls"):
                                merged[i] = {**merged[i], **{k: v for k, v in msg.items() if v}}
                        else:
                            merged.append(msg)
                new_msgs = merged
                session["messages"] = new_msgs

            now = _now()
            session["updated"] = now
            conn.execute(
                "UPDATE sessions SET title=?, updated=? WHERE id=? AND user_id=?",
                (session.get("title") or "新对话", now, sid, user_id),
            )
            # 单事务内替换，避免先删后插窗口被并发读到空列表
            conn.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            for i, msg in enumerate(new_msgs):
                tc = msg.get("tool_calls")
                conn.execute(
                    """INSERT INTO messages (session_id, role, content, tool_calls, time, seq)
                       VALUES (?,?,?,?,?,?)""",
                    (
                        sid,
                        msg.get("role") or "user",
                        msg.get("content") or "",
                        json.dumps(tc, ensure_ascii=False) if tc else None,
                        msg.get("time") or now,
                        i,
                    ),
                )
            conn.commit()


def list_sessions(user_id: str) -> list:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.title, s.created, s.updated,
                   (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS msg_count
            FROM sessions s
            WHERE s.user_id = ?
            ORDER BY s.updated DESC
            """,
            (user_id,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "created": r["created"],
                "updated": r["updated"],
                "msg_count": r["msg_count"] or 0,
            }
            for r in rows
        ]


def delete_session(user_id: str, session_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id)
        )
        conn.commit()
        return cur.rowcount > 0


def rename_session(user_id: str, session_id: str, title: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE sessions SET title=?, updated=? WHERE id=? AND user_id=?",
            (title, _now(), session_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def get_or_create_empty_session(user_id: str) -> dict:
    """若已有 0 消息会话则复用，否则新建。"""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT s.id FROM sessions s
            WHERE s.user_id = ?
              AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.session_id = s.id)
            ORDER BY s.created DESC LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    if row:
        sess = load_session(user_id, row["id"])
        if sess:
            return sess
    return create_session(user_id)


# ─── 迁移 ───

def _meta_get(key: str) -> Optional[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None


def _meta_set(key: str, value: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        conn.commit()


def migrate_legacy_if_needed(target_user_id: str) -> bool:
    """
    把旧 JSON 文件迁入 target_user_id（仅一次）。
    返回是否执行了迁移。
    """
    if _meta_get("legacy_migrated") == "1":
        return False

    memory_json = os.path.join(BASE_DIR, "agent_memory.json")
    sessions_dir = os.path.join(BASE_DIR, "sessions")
    loc_file = os.path.join(BASE_DIR, ".user_location.json")

    has_any = (
        os.path.isfile(memory_json)
        or (os.path.isdir(sessions_dir) and any(f.endswith(".json") for f in os.listdir(sessions_dir)))
        or os.path.isfile(loc_file)
    )
    if not has_any:
        _meta_set("legacy_migrated", "1")
        return False

    lock = get_user_lock(target_user_id)
    with lock:
        # 记忆
        if os.path.isfile(memory_json):
            try:
                with open(memory_json, "r", encoding="utf-8") as f:
                    mem = json.load(f)
                if mem.get("version") != 2:
                    mem = {
                        "version": 2,
                        "user_profile": {
                            **default_profile(),
                            "favorite_cities": mem.get("favorite_cities", []),
                            "clothing_preference": mem.get("clothing_preference", "normal"),
                        },
                        "facts": [],
                        "query_history": mem.get("query_history", [])[-50:],
                    }
                save_memory(target_user_id, mem)
                os.rename(memory_json, memory_json + ".migrated")
            except Exception as e:
                print(f"[DB] 迁移记忆失败: {e}")

        # 定位
        if os.path.isfile(loc_file):
            try:
                with open(loc_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                addr = data.get("address") or ""
                if addr:
                    save_location(target_user_id, addr)
                os.rename(loc_file, loc_file + ".migrated")
            except Exception as e:
                print(f"[DB] 迁移定位失败: {e}")

        # 会话
        if os.path.isdir(sessions_dir):
            for fname in os.listdir(sessions_dir):
                if not fname.endswith(".json"):
                    continue
                path = os.path.join(sessions_dir, fname)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        s = json.load(f)
                    msgs = s.get("messages") or []
                    if not msgs:
                        continue
                    sid = s.get("id") or _gen_session_id()
                    now = _now()
                    with get_conn() as conn:
                        conn.execute(
                            """INSERT OR IGNORE INTO sessions (id, user_id, title, created, updated)
                               VALUES (?,?,?,?,?)""",
                            (
                                sid,
                                target_user_id,
                                s.get("title") or "新对话",
                                s.get("created") or now,
                                s.get("updated") or now,
                            ),
                        )
                        conn.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
                        for i, msg in enumerate(msgs):
                            tc = msg.get("tool_calls")
                            conn.execute(
                                """INSERT INTO messages (session_id, role, content, tool_calls, time, seq)
                                   VALUES (?,?,?,?,?,?)""",
                                (
                                    sid,
                                    msg.get("role") or "user",
                                    msg.get("content") or "",
                                    json.dumps(tc, ensure_ascii=False) if tc else None,
                                    msg.get("time") or now,
                                    i,
                                ),
                            )
                        conn.commit()
                    os.rename(path, path + ".migrated")
                except Exception as e:
                    print(f"[DB] 迁移会话 {fname} 失败: {e}")

    _meta_set("legacy_migrated", "1")
    print(f"[DB] 旧数据已迁移到用户 {target_user_id[:8]}…")
    return True
