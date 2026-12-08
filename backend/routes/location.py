"""定位保存 API。"""
from __future__ import annotations

import json

from flask import request, jsonify, g

from backend.context import bind_user_context
from backend.tools.user_tools import save_my_location

def register(app):
    @app.route("/api/save-location", methods=["POST"])
    def api_save_location():
        data = request.json or {}
        address = data.get("address", "")
        bind_user_context(g.user_id)
        result = save_my_location.invoke({"address": address})
        return jsonify(json.loads(result))
