"""认证与头像。"""
from __future__ import annotations

import os

from flask import request, jsonify, g, make_response, send_from_directory
from werkzeug.utils import secure_filename

from backend import db as user_db
from backend import memory_rag
from backend.context import _ctx_user_id
from backend.routes.hooks import _set_uid_cookie

AVATAR_DIR = os.path.join(user_db.DATA_DIR, "avatars")
AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
os.makedirs(AVATAR_DIR, exist_ok=True)


def register(app):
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
