"""
memory_rag.py — 基于 LangChain FAISS + HuggingFaceEmbeddings 的 RAG 记忆检索引擎
语义向量检索 + 关键词匹配混合检索；按 user_id 分桶索引
"""
import os
import re
import threading
import tempfile
import shutil

from langchain_community.vectorstores import FAISS
from langchain_community.embeddings import HuggingFaceEmbeddings

RAG_READY = False
_embeddings = None
_stores: dict = {}  # user_id -> FAISS
_stores_lock = threading.Lock()
MODEL_NAME = "shibing624/text2vec-base-chinese"
HF_MIRROR = "https://hf-mirror.com"

MEMORY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".memory")
os.makedirs(MEMORY_DIR, exist_ok=True)


def _safe_uid(user_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", user_id or "default")[:64] or "default"


def _faiss_dir(user_id: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"travel_agent_faiss_{_safe_uid(user_id)}")


def _backup_dir(user_id: str) -> str:
    return os.path.join(MEMORY_DIR, "users", _safe_uid(user_id))


def _is_model_cached():
    cache_dir = os.path.expanduser("~/.cache/huggingface/hub")
    model_dir = os.path.join(cache_dir, "models--shibing624--text2vec-base-chinese")
    if not os.path.isdir(model_dir):
        return False
    snapshots = os.path.join(model_dir, "snapshots")
    if os.path.isdir(snapshots):
        for snap in os.listdir(snapshots):
            snap_path = os.path.join(snapshots, snap)
            if os.path.isdir(snap_path) and os.listdir(snap_path):
                return True
    return False


def init_rag():
    """初始化嵌入模型（全局一份）；索引按用户懒加载。"""
    global _embeddings, RAG_READY
    if RAG_READY:
        return True
    try:
        print("[RAG] 加载嵌入模型...")
        cached = _is_model_cached()
        if cached:
            print("[RAG] 检测到本地缓存，离线加载中...")
            _embeddings = HuggingFaceEmbeddings(
                model_name=MODEL_NAME,
                model_kwargs={"device": "cpu", "local_files_only": True},
                encode_kwargs={"normalize_embeddings": True},
            )
        else:
            print("[RAG] 首次需下载约400MB，使用 hf-mirror.com 镜像...")
            os.environ["HF_ENDPOINT"] = HF_MIRROR
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
            _embeddings = HuggingFaceEmbeddings(
                model_name=MODEL_NAME,
                model_kwargs={"device": "cpu"},
                encode_kwargs={"normalize_embeddings": True},
            )
        RAG_READY = True
        print("[RAG] 引擎就绪")
        return True
    except ImportError as e:
        print(f"[RAG] 依赖未安装，降级为关键词模式: {e}")
        return False
    except Exception as e:
        print(f"[RAG] 初始化失败: {e}")
        return False


def _get_store(user_id: str):
    with _stores_lock:
        return _stores.get(user_id)


def _set_store(user_id: str, store):
    with _stores_lock:
        if store is None:
            _stores.pop(user_id, None)
        else:
            _stores[user_id] = store


def _remove_saved_index(user_id: str):
    for d in (_faiss_dir(user_id), _backup_dir(user_id)):
        try:
            if not os.path.isdir(d):
                continue
            for fname in os.listdir(d):
                if fname.endswith((".faiss", ".pkl")):
                    os.remove(os.path.join(d, fname))
        except Exception as e:
            print(f"[RAG] 清理索引失败({d}): {e}")


def build_index(facts: list, user_id: str = "default"):
    if not facts or not RAG_READY:
        _set_store(user_id, None)
        if not facts:
            _remove_saved_index(user_id)
        return
    texts = [f["content"] for f in facts]
    metadatas = [
        {"fact_id": f["id"], "category": f.get("category", ""), "importance": f.get("importance", "")}
        for f in facts
    ]
    try:
        store = FAISS.from_texts(texts, _embeddings, metadatas=metadatas)
        _set_store(user_id, store)
        _save_index(user_id)
        print(f"[RAG] 索引构建完成 user={_safe_uid(user_id)[:8]}…: {len(facts)} 条")
    except Exception as e:
        print(f"[RAG] 构建索引失败: {e}")
        _set_store(user_id, None)


def add_to_index(fact: dict, user_id: str = "default"):
    if not RAG_READY:
        return
    text = fact["content"]
    metadata = {
        "fact_id": fact["id"],
        "category": fact.get("category", ""),
        "importance": fact.get("importance", ""),
    }
    try:
        store = _get_store(user_id)
        if store is None:
            store = FAISS.from_texts([text], _embeddings, metadatas=[metadata])
        else:
            store.add_texts([text], metadatas=[metadata])
        _set_store(user_id, store)
        _save_index(user_id)
    except Exception as e:
        print(f"[RAG] 增量添加失败: {e}")


def rebuild_index(facts: list, user_id: str = "default"):
    build_index(facts, user_id=user_id)


def _save_index(user_id: str):
    store = _get_store(user_id)
    if store is None:
        return
    try:
        faiss_dir = _faiss_dir(user_id)
        os.makedirs(faiss_dir, exist_ok=True)
        store.save_local(faiss_dir)
        _backup_index(user_id)
    except Exception as e:
        print(f"[RAG] 保存索引失败: {e}")


def _backup_index(user_id: str):
    faiss_dir = _faiss_dir(user_id)
    backup = _backup_dir(user_id)
    try:
        files = [f for f in os.listdir(faiss_dir) if f.endswith((".faiss", ".pkl"))]
        if not files:
            return
        os.makedirs(backup, exist_ok=True)
        for fname in files:
            shutil.copy2(os.path.join(faiss_dir, fname), os.path.join(backup, fname))
    except Exception as e:
        print(f"[RAG] 备份索引失败: {e}")


def _restore_backup(user_id: str) -> bool:
    backup = _backup_dir(user_id)
    if not os.path.isdir(backup):
        # 兼容旧全局备份
        legacy = os.path.join(MEMORY_DIR, "faiss_backup")
        if user_id in ("default",) and os.path.isdir(legacy):
            backup = legacy
        else:
            return False
    files = [f for f in os.listdir(backup) if f.endswith((".faiss", ".pkl"))]
    if not files:
        return False
    try:
        faiss_dir = _faiss_dir(user_id)
        os.makedirs(faiss_dir, exist_ok=True)
        for fname in files:
            shutil.copy2(os.path.join(backup, fname), os.path.join(faiss_dir, fname))
        print(f"[RAG] 从备份恢复索引 user={_safe_uid(user_id)[:8]}…")
        return True
    except Exception as e:
        print(f"[RAG] 恢复索引失败: {e}")
        return False


def load_index(user_id: str = "default") -> bool:
    if not RAG_READY or not _embeddings:
        return False
    faiss_dir = _faiss_dir(user_id)
    has_index = os.path.isdir(faiss_dir) and any(
        f.endswith(".faiss") for f in os.listdir(faiss_dir)
    )
    if not has_index:
        if not _restore_backup(user_id):
            return False
    try:
        store = FAISS.load_local(faiss_dir, _embeddings, allow_dangerous_deserialization=True)
        _set_store(user_id, store)
        print(f"[RAG] 加载索引成功 user={_safe_uid(user_id)[:8]}…: {store.index.ntotal} 条")
        return True
    except Exception as e:
        print(f"[RAG] 加载索引失败: {e}")
        return False


def ensure_user_index(user_id: str, facts: list):
    """请求路径：确保该用户索引可用。"""
    if not RAG_READY:
        return
    if _get_store(user_id) is not None:
        return
    if load_index(user_id):
        return
    if facts:
        rebuild_index(facts, user_id=user_id)


def index_size(user_id: str = "default") -> int:
    store = _get_store(user_id)
    try:
        return store.index.ntotal if store else 0
    except Exception:
        return 0


def search_by_embedding(query: str, facts: list, top_k: int = 10, user_id: str = "default") -> list:
    store = _get_store(user_id)
    if store is None or not facts:
        return []
    try:
        ntotal = store.index.ntotal
        if ntotal != len(facts):
            print(f"[RAG] 索引向量数({ntotal})与 facts({len(facts)}) 不一致，自动重建")
            build_index(facts, user_id=user_id)
            store = _get_store(user_id)
            if store is None:
                return []
    except Exception as e:
        print(f"[RAG] 索引一致性检查失败: {e}")
    try:
        results_with_scores = store.similarity_search_with_score(query, k=min(top_k, len(facts)))
        fact_map = {f["id"]: f for f in facts}
        results = []
        for doc, score in results_with_scores:
            fact_id = doc.metadata.get("fact_id")
            fact = fact_map.get(fact_id)
            if fact:
                similarity = 1.0 / (1.0 + score)
                results.append({**fact, "_score": similarity})
        return results
    except Exception as e:
        print(f"[RAG] 向量搜索失败: {e}")
        return []


def hybrid_search(query: str, facts: list, top_k: int = 10, user_id: str = "default") -> list:
    results_map = {}
    store = _get_store(user_id)
    if RAG_READY and store is not None:
        vec_results = search_by_embedding(query, facts, top_k=top_k * 2, user_id=user_id)
        for r in vec_results:
            fid = r["id"]
            results_map[fid] = {"fact": r, "vec_score": r.get("_score", 0), "kw_score": 0}

    query_lower = query.lower()
    keywords = set(re.findall(r"[一-鿿]+|[a-zA-Z]{2,}", query_lower))
    keywords = {kw for kw in keywords if len(kw) >= 2}

    for fact in facts:
        fid = fact["id"]
        content_lower = fact["content"].lower()
        kw_score = 0
        for kw in keywords:
            if kw in content_lower:
                kw_score += 2
        if fid in results_map:
            results_map[fid]["kw_score"] = kw_score
        elif kw_score > 0:
            results_map[fid] = {"fact": fact, "vec_score": 0, "kw_score": kw_score}

    scored = []
    for fid, data in results_map.items():
        vec = data.get("vec_score", 0)
        kw = min(data.get("kw_score", 0), 10) / 10
        combined = vec * 0.6 + kw * 0.4
        fact = data["fact"]
        scored.append({**fact, "_score": combined, "_vec": vec, "_kw": data.get("kw_score", 0)})

    scored.sort(key=lambda x: -x["_score"])
    return scored[:top_k]


def find_similar_fact(content: str, threshold: float = 0.85, user_id: str = "default"):
    store = _get_store(user_id)
    if not RAG_READY or store is None or not content:
        return None
    try:
        results = store.similarity_search_with_score(content, k=1)
        if not results:
            return None
        doc, l2_dist = results[0]
        similarity = max(0.0, 1.0 - (l2_dist ** 2) / 2)
        if similarity >= threshold:
            return {
                "fact_id": doc.metadata.get("fact_id"),
                "similarity": round(similarity, 4),
                "content": doc.page_content,
            }
    except Exception as e:
        print(f"[RAG] 语义去重检查失败: {e}")
    return None


def find_duplicate_clusters(facts: list, threshold: float = 0.85) -> list:
    if not RAG_READY or not _embeddings or len(facts) < 2:
        return []
    try:
        import numpy as np
    except ImportError:
        print("[RAG] numpy 不可用，跳过语义聚类")
        return []

    texts = [f["content"] for f in facts]
    vecs = np.array(_embeddings.embed_documents(texts), dtype=np.float32)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-10
    vecs = vecs / norms
    sim_matrix = vecs @ vecs.T

    n = len(facts)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(n):
        for j in range(i + 1, n):
            if sim_matrix[i, j] >= threshold:
                union(i, j)

    clusters = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(facts[i])
    return [c for c in clusters.values() if len(c) >= 2]
