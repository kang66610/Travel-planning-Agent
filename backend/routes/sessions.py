"""会话管理 API。"""
from __future__ import annotations

from flask import request, jsonify, g

from backend import db as user_db

def register(app):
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
