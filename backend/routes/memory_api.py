"""记忆 API。"""
from __future__ import annotations

from flask import request, jsonify, g

from backend import db as user_db
from backend import memory_rag
from backend.context import bind_user_context
from backend.services.memory import (
    _default_memory, save_memory, _export_memory_md,
)
from backend.tools.geo import _get_location_id

def register(app):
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
        with user_db.get_user_lock(uid):
            mem = user_db.load_memory(uid)
            facts = mem.get("facts", [])
            before = len(facts)
            mem["facts"] = [f for f in facts if f.get("id") != fact_id]
            if len(mem["facts"]) == before:
                return jsonify({"error": "事实不存在"}), 404
            mem["_deleted_fact_ids"] = [fact_id]
            bind_user_context(uid, mem)
            # 在锁外 save 会再取锁；此处直接写库避免重入
            user_db.save_memory(uid, mem, delete_fact_ids={fact_id})
            mem.pop("_deleted_fact_ids", None)
        if memory_rag.RAG_READY:
            memory_rag.rebuild_index(mem.get("facts", []), user_id=uid)
        try:
            _export_memory_md(mem, user_id=uid)
        except Exception:
            pass
        return jsonify({"status": "ok", "remaining": len(mem["facts"])})
