"""
memory_rag.py — 基于 LangChain FAISS + ONNX 小模型的 RAG 记忆检索引擎
语义向量检索 + 关键词匹配混合检索；按 user_id 分桶索引

嵌入走 fastembed（ONNX int8），不再在启动时加载 PyTorch BERT。
"""
import os
import re
import threading
import shutil
import tempfile
import time

import numpy as np
from langchain_community.vectorstores import FAISS

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))


def _env(key: str) -> str:
    if key not in os.environ:
        raise RuntimeError(f"缺少环境变量 {key}，请在 .env 中配置")
    val = os.environ[key].strip()
    if not val:
        raise RuntimeError(f"环境变量 {key} 不能为空，请在 .env 中配置")
    return val


RAG_READY = False
_embeddings = None
_stores: dict = {}  # user_id -> FAISS
_stores_lock = threading.Lock()
MODEL_NAME = _env("EMBEDDING_MODEL_NAME")
HF_MIRROR = _env("HF_MIRROR")

MEMORY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".memory")
os.makedirs(MEMORY_DIR, exist_ok=True)


_ONNX_MODEL = "BAAI/bge-small-zh-v1.5"
_ONNX_REPO = "Qdrant/bge-small-zh-v1.5"
_ONNX_FILES = (
    "model_optimized.onnx",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
)


def _onnx_model_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    path = os.path.join(base, "TravelAgentModels", "bge-small-zh-v1.5")
    os.makedirs(path, exist_ok=True)
    return path


def _ensure_onnx_files() -> str:
    """镜像站的文件接口可用，但 huggingface_hub 的校验头在这里会失败，所以直接下载。"""
    dest = _onnx_model_dir()
    missing = []
    for name in _ONNX_FILES:
        path = os.path.join(dest, name)
        if not os.path.isfile(path) or os.path.getsize(path) < 64:
            missing.append(name)
    if not missing:
        return dest
    import requests

    mirror = HF_MIRROR.rstrip("/")
    for name in missing:
        url = f"{mirror}/{_ONNX_REPO}/resolve/main/{name}"
        print(f"[RAG] 下载 {name} ...")
        tmp = os.path.join(dest, name + ".part")
        with requests.get(url, stream=True, timeout=120) as resp:
            resp.raise_for_status()
            with open(tmp, "wb") as handle:
                for chunk in resp.iter_content(1024 * 256):
                    if chunk:
                        handle.write(chunk)
        if os.path.getsize(tmp) < 64:
            os.remove(tmp)
            raise RuntimeError(f"下载 {name} 失败，文件过小")
        os.replace(tmp, os.path.join(dest, name))
    return dest


class _OnnxEmbeddings:
    """fastembed 的薄封装，接口与 LangChain Embeddings 的两处调用对齐。"""

    def __init__(self, model_name: str):
        from fastembed import TextEmbedding

        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        kwargs = {"threads": 2, "cuda": False}
        if model_name == _ONNX_MODEL:
            kwargs["specific_model_path"] = _ensure_onnx_files()
            kwargs["local_files_only"] = True
        self._model = TextEmbedding(model_name=model_name, **kwargs)
        probe = self.embed_query("测")
        self.dim = len(probe)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out = []
        for vec in self._model.embed(list(texts)):
            arr = np.asarray(vec, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr = arr / norm
            out.append(arr.tolist())
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def init_rag():
    """初始化嵌入模型（全局一份）；索引按用户懒加载。"""
    global _embeddings, RAG_READY
    if RAG_READY:
        return True
    try:
        print(f"[RAG] 加载嵌入模型 {MODEL_NAME} ...")
        started = time.perf_counter()
        _embeddings = _OnnxEmbeddings(MODEL_NAME)
        RAG_READY = True
        elapsed = time.perf_counter() - started
        print(f"[RAG] 引擎就绪 dim={_embeddings.dim} {elapsed:.2f}s")
        return True
    except ImportError as e:
        print(f"[RAG] 依赖未安装，降级为关键词模式: {e}")
        return False
    except Exception as e:
        print(f"[RAG] 初始化失败: {e}")
        return False


def _safe_uid(user_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", user_id or "default")[:64] or "default"


def _faiss_root() -> str:
    """FAISS C++ 在 Windows 上无法可靠打开含非 ASCII 的路径，故落在 LOCALAPPDATA。"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    root = os.path.join(base, "TravelAgentFAISS")
    os.makedirs(root, exist_ok=True)
    return root


def _faiss_dir(user_id: str) -> str:
    d = os.path.join(_faiss_root(), _safe_uid(user_id))
    os.makedirs(d, exist_ok=True)
    return d


def _legacy_project_faiss_dir(user_id: str) -> str:
    """旧版：项目 .memory 下（中文路径时 FAISS 常写失败，仅作迁移源）。"""
    return os.path.join(MEMORY_DIR, "users", _safe_uid(user_id), "faiss")


def _backup_dir(user_id: str) -> str:
    return os.path.join(MEMORY_DIR, "users", _safe_uid(user_id))


_save_locks_guard = threading.Lock()
_save_locks: dict[str, threading.Lock] = {}
_dirty_save: dict = {}


def _user_save_lock(user_id: str) -> threading.Lock:
    with _save_locks_guard:
        lock = _save_locks.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _save_locks[user_id] = lock
        return lock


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
    for d in (_faiss_dir(user_id), _legacy_project_faiss_dir(user_id)):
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
        with _user_save_lock(user_id):
            store = FAISS.from_texts(texts, _embeddings, metadatas=metadatas)
            _set_store(user_id, store)
            _save_index_unlocked(user_id)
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
        import time as _t
        with _user_save_lock(user_id):
            store = _get_store(user_id)
            if store is None:
                store = FAISS.from_texts([text], _embeddings, metadatas=[metadata])
            else:
                store.add_texts([text], metadatas=[metadata])
            _set_store(user_id, store)
            now = _t.time()
            last = _dirty_save.get(user_id, 0)
            if now - last >= 2.0:
                _save_index_unlocked(user_id)
            else:
                _dirty_save[f"{user_id}__pending"] = 1
    except Exception as e:
        print(f"[RAG] 增量添加失败: {e}")


def rebuild_index(facts: list, user_id: str = "default"):
    build_index(facts, user_id=user_id)


def _save_index_unlocked(user_id: str):
    store = _get_store(user_id)
    if store is None:
        return
    try:
        import time as _t
        target = _faiss_dir(user_id)
        os.makedirs(target, exist_ok=True)
        store.save_local(target)
        _dirty_save.pop(f"{user_id}__pending", None)
        _dirty_save[user_id] = _t.time()
    except Exception as e:
        print(f"[RAG] 保存索引失败: {e}")


def _save_index(user_id: str):
    with _user_save_lock(user_id):
        _save_index_unlocked(user_id)


def _restore_backup(user_id: str) -> bool:
    candidates = [
        _legacy_project_faiss_dir(user_id),
        _backup_dir(user_id),
    ]
    if user_id in ("default",):
        candidates.append(os.path.join(MEMORY_DIR, "faiss_backup"))
    dest = _faiss_dir(user_id)
    for backup in candidates:
        if not backup or not os.path.isdir(backup):
            continue
        files = [
            f for f in os.listdir(backup)
            if f.endswith((".faiss", ".pkl")) and os.path.isfile(os.path.join(backup, f))
        ]
        if not files:
            continue
        try:
            for fname in files:
                shutil.copy2(os.path.join(backup, fname), os.path.join(dest, fname))
            print(f"[RAG] 从旧备份恢复索引 user={_safe_uid(user_id)[:8]}…")
            return True
        except Exception as e:
            print(f"[RAG] 恢复索引失败: {e}")
    return False


def load_index(user_id: str = "default") -> bool:
    if not RAG_READY or not _embeddings:
        return False
    faiss_dir = _faiss_dir(user_id)
    has_index = any(f.endswith(".faiss") for f in os.listdir(faiss_dir)) if os.path.isdir(faiss_dir) else False
    if not has_index:
        if not _restore_backup(user_id):
            return False
    try:
        store = FAISS.load_local(faiss_dir, _embeddings, allow_dangerous_deserialization=True)
        if _embeddings is not None and getattr(_embeddings, "dim", None) and store.index.d != _embeddings.dim:
            print(f"[RAG] 索引维度 {store.index.d} 与模型 {_embeddings.dim} 不一致，丢弃后重建")
            _remove_saved_index(user_id)
            return False
        _set_store(user_id, store)
        print(f"[RAG] 加载索引成功 user={_safe_uid(user_id)[:8]}…: {store.index.ntotal} 条")
        return True
    except Exception as e:
        print(f"[RAG] 加载索引失败: {e}")
        return False


def ensure_user_index(user_id: str, facts: list):
    if not RAG_READY:
        return
    if _get_store(user_id) is None:
        if not load_index(user_id) and facts:
            rebuild_index(facts, user_id=user_id)
    ensure_consistent(user_id, facts)


def ensure_consistent(user_id: str, facts: list):
    if not RAG_READY:
        return
    facts = facts or []
    if _dirty_save.get(f"{user_id}__pending"):
        with _user_save_lock(user_id):
            _save_index_unlocked(user_id)
    store = _get_store(user_id)
    try:
        ntotal = store.index.ntotal if store else 0
    except Exception:
        ntotal = -1
    if ntotal != len(facts):
        print(f"[RAG] 索引({ntotal})与 facts({len(facts)}) 不一致，重建")
        rebuild_index(facts, user_id=user_id)


def index_size(user_id: str = "default") -> int:
    store = _get_store(user_id)
    try:
        return store.index.ntotal if store else 0
    except Exception:
        return 0


def search_by_embedding(query: str, facts: list, top_k: int = 10, user_id: str = "default") -> list:
    ensure_consistent(user_id, facts)
    store = _get_store(user_id)
    if store is None or not facts:
        return []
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
