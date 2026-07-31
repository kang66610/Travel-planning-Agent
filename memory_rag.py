"""
memory_rag.py — 基于 LangChain FAISS + HuggingFaceEmbeddings 的 RAG 记忆检索引擎
语义向量检索 + 关键词匹配混合检索
"""
import os
import re
import json

# LangChain 组件
from langchain_community.vectorstores import FAISS
from langchain_community.embeddings import HuggingFaceEmbeddings

RAG_READY = False
_vectorstore = None  # FAISS 向量库实例
_embeddings = None   # 嵌入模型实例
MODEL_NAME = "shibing624/text2vec-base-chinese"
HF_MIRROR = "https://hf-mirror.com"

MEMORY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".memory")
os.makedirs(MEMORY_DIR, exist_ok=True)
# FAISS 的 C++ 文件读写不支持中文路径，索引进出都走英文临时目录；
# 为跨重启保留索引，保存后在 .memory/faiss_backup 留一份纯 Python 拷贝
import tempfile
import shutil
FAISS_DIR = os.path.join(tempfile.gettempdir(), "travel_agent_faiss")
BACKUP_DIR = os.path.join(MEMORY_DIR, "faiss_backup")
os.makedirs(FAISS_DIR, exist_ok=True)


def _is_model_cached():
    """检查模型是否已缓存到本地（避免联网验证）"""
    cache_dir = os.path.expanduser("~/.cache/huggingface/hub")
    model_dir = os.path.join(cache_dir, "models--shibing624--text2vec-base-chinese")
    if not os.path.isdir(model_dir):
        return False
    # 检查 snapshots 下是否有实际模型文件
    snapshots = os.path.join(model_dir, "snapshots")
    if os.path.isdir(snapshots):
        for snap in os.listdir(snapshots):
            snap_path = os.path.join(snapshots, snap)
            if os.path.isdir(snap_path) and os.listdir(snap_path):
                return True
    return False


def init_rag():
    """初始化 RAG 引擎：加载嵌入模型 + 尝试加载已有索引"""
    global _embeddings, _vectorstore, RAG_READY
    if RAG_READY:
        return True
    try:
        print("[RAG] 加载嵌入模型...")
        cached = _is_model_cached()

        if cached:
            # 本地已有缓存，强制离线加载，不联网
            print("[RAG] 检测到本地缓存，离线加载中...")
            _embeddings = HuggingFaceEmbeddings(
                model_name=MODEL_NAME,
                model_kwargs={"device": "cpu", "local_files_only": True},
                encode_kwargs={"normalize_embeddings": True}
            )
        else:
            # 首次下载，使用国内镜像
            print("[RAG] 首次需下载约400MB，使用 hf-mirror.com 镜像...")
            os.environ["HF_ENDPOINT"] = HF_MIRROR
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
            _embeddings = HuggingFaceEmbeddings(
                model_name=MODEL_NAME,
                model_kwargs={"device": "cpu"},
                encode_kwargs={"normalize_embeddings": True}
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


def _remove_saved_index():
    """删除 temp 与备份目录中的索引文件（facts 清空时调用，防止重启后旧向量复活）"""
    for d in (FAISS_DIR, BACKUP_DIR):
        try:
            if not os.path.isdir(d):
                continue
            for fname in os.listdir(d):
                if fname.endswith((".faiss", ".pkl")):
                    os.remove(os.path.join(d, fname))
        except Exception as e:
            print(f"[RAG] 清理索引文件失败({d}): {e}")


def build_index(facts: list):
    """从 facts 列表构建 FAISS 索引"""
    global _vectorstore
    if not facts or not RAG_READY:
        _vectorstore = None
        if not facts:
            _remove_saved_index()
        return
    texts = [f["content"] for f in facts]
    metadatas = [{"fact_id": f["id"], "category": f.get("category", ""), "importance": f.get("importance", "")} for f in facts]
    try:
        _vectorstore = FAISS.from_texts(texts, _embeddings, metadatas=metadatas)
        _save_index()
        print(f"[RAG] 索引构建完成: {len(facts)} 条")
    except Exception as e:
        print(f"[RAG] 构建索引失败: {e}")
        _vectorstore = None


def add_to_index(fact: dict):
    """增量添加一条 fact 到索引"""
    global _vectorstore
    if not RAG_READY:
        return
    text = fact["content"]
    metadata = {"fact_id": fact["id"], "category": fact.get("category", ""), "importance": fact.get("importance", "")}
    try:
        if _vectorstore is None:
            _vectorstore = FAISS.from_texts([text], _embeddings, metadatas=[metadata])
        else:
            _vectorstore.add_texts([text], metadatas=[metadata])
        _save_index()
    except Exception as e:
        print(f"[RAG] 增量添加失败: {e}")


def remove_from_index(fact_id: int):
    """从索引中移除一条 fact（标记删除，下次 rebuild 时生效）"""
    # LangChain FAISS 不直接支持删除，需要 rebuild
    # 调用方负责传入正确的 facts 列表调用 rebuild_index
    pass


def rebuild_index(facts: list):
    """完全重建索引"""
    build_index(facts)


def _save_index():
    """保存索引到磁盘，并在项目目录留备份（跨重启可恢复）"""
    global _vectorstore
    if _vectorstore is None:
        return
    try:
        os.makedirs(FAISS_DIR, exist_ok=True)
        _vectorstore.save_local(FAISS_DIR)
        _backup_index()
    except Exception as e:
        print(f"[RAG] 保存索引失败: {e}")


def _backup_index():
    """把 temp 下的索引文件复制到项目 .memory/faiss_backup（shutil 不受中文路径限制）"""
    try:
        files = [f for f in os.listdir(FAISS_DIR) if f.endswith((".faiss", ".pkl"))]
        if not files:
            return
        os.makedirs(BACKUP_DIR, exist_ok=True)
        for fname in files:
            shutil.copy2(os.path.join(FAISS_DIR, fname), os.path.join(BACKUP_DIR, fname))
    except Exception as e:
        print(f"[RAG] 备份索引失败: {e}")


def _restore_backup() -> bool:
    """temp 索引丢失（重启/清理）时，从 .memory/faiss_backup 恢复"""
    if not os.path.isdir(BACKUP_DIR):
        return False
    files = [f for f in os.listdir(BACKUP_DIR) if f.endswith((".faiss", ".pkl"))]
    if not files:
        return False
    try:
        os.makedirs(FAISS_DIR, exist_ok=True)
        for fname in files:
            shutil.copy2(os.path.join(BACKUP_DIR, fname), os.path.join(FAISS_DIR, fname))
        print(f"[RAG] 从备份恢复索引: {len(files)} 个文件")
        return True
    except Exception as e:
        print(f"[RAG] 恢复索引失败: {e}")
        return False


def load_index() -> bool:
    """从磁盘加载索引（temp 目录没有时先尝试从备份恢复）"""
    global _vectorstore
    if not RAG_READY or not _embeddings:
        return False
    has_index = os.path.exists(FAISS_DIR) and any(
        f.endswith(".faiss") for f in os.listdir(FAISS_DIR))
    if not has_index:
        if not _restore_backup():
            return False
    try:
        _vectorstore = FAISS.load_local(FAISS_DIR, _embeddings, allow_dangerous_deserialization=True)
        print(f"[RAG] 加载索引成功: {_vectorstore.index.ntotal} 条向量")
        return True
    except Exception as e:
        print(f"[RAG] 加载索引失败: {e}")
        return False


def search_by_embedding(query: str, facts: list, top_k: int = 10) -> list:
    """用向量相似度搜索最相关的 facts"""
    global _vectorstore
    if _vectorstore is None or not facts:
        return []
    # 向量数与 facts 数不一致（增删后未重建）时自动重建，避免长期检索过期数据
    try:
        ntotal = _vectorstore.index.ntotal
        if ntotal != len(facts):
            print(f"[RAG] 索引向量数({ntotal})与 facts({len(facts)}) 不一致，自动重建")
            build_index(facts)
            if _vectorstore is None:
                return []
    except Exception as e:
        print(f"[RAG] 索引一致性检查失败: {e}")
    try:
        results_with_scores = _vectorstore.similarity_search_with_score(query, k=min(top_k, len(facts)))
        fact_map = {f["id"]: f for f in facts}
        results = []
        for doc, score in results_with_scores:
            fact_id = doc.metadata.get("fact_id")
            fact = fact_map.get(fact_id)
            if fact:
                # FAISS L2 距离越小越相似，转换为相似度分数
                similarity = 1.0 / (1.0 + score)
                results.append({**fact, "_score": similarity})
        return results
    except Exception as e:
        print(f"[RAG] 向量搜索失败: {e}")
        return []


def hybrid_search(query: str, facts: list, top_k: int = 10) -> list:
    """
    混合检索：向量语义 + 关键词匹配，融合排序
    """
    results_map = {}  # fact_id → {fact, vec_score, kw_score}

    # 1. 向量语义检索
    if RAG_READY and _vectorstore is not None:
        vec_results = search_by_embedding(query, facts, top_k=top_k * 2)
        for r in vec_results:
            fid = r["id"]
            results_map[fid] = {"fact": r, "vec_score": r.get("_score", 0), "kw_score": 0}

    # 2. 关键词匹配（作为补充）
    query_lower = query.lower()
    keywords = set(re.findall(r'[一-鿿]+|[a-zA-Z]{2,}', query_lower))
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

    # 3. 融合排序：向量 * 0.6 + 关键词 * 0.4
    scored = []
    for fid, data in results_map.items():
        vec = data.get("vec_score", 0)
        kw = min(data.get("kw_score", 0), 10) / 10  # 归一化到 0-1
        combined = vec * 0.6 + kw * 0.4
        fact = data["fact"]
        scored.append({**fact, "_score": combined, "_vec": vec, "_kw": data.get("kw_score", 0)})

    scored.sort(key=lambda x: -x["_score"])
    return scored[:top_k]


def find_similar_fact(content: str, threshold: float = 0.85):
    """
    在向量库中查找与 content 语义高度重复的事实。
    返回 {"fact_id", "similarity", "content"} 或 None。
    """
    global _vectorstore
    if not RAG_READY or _vectorstore is None or not content:
        return None
    try:
        results = _vectorstore.similarity_search_with_score(content, k=1)
        if not results:
            return None
        doc, l2_dist = results[0]
        # 嵌入已归一化：cosine_similarity = 1 - L2² / 2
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
    """
    对全部 facts 做语义聚类（并查集），返回重复组列表（每组 >= 2 条）。
    供清洗脚本批量去重使用。
    """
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
