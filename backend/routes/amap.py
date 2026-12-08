"""高德 REST 代理。"""
from __future__ import annotations

from flask import request, jsonify

from backend.config import GAODE_API_KEY
from backend.http_client import _http_get
from backend.tools.geo import _COORD_RE

def register(app):
    @app.route("/api/amap/regeo", methods=["GET"])
    def api_amap_regeo():
        """逆地理编码代理：前端不得直连高德 REST（避免盗刷 Web Key）。"""
        if not GAODE_API_KEY:
            return jsonify({"error": "高德 Web 服务 Key 未配置"}), 503
        location = (request.args.get("location") or "").strip()
        if not _COORD_RE.match(location):
            return jsonify({"error": "location 格式应为 lng,lat"}), 400
        try:
            res = _http_get(
                "https://restapi.amap.com/v3/geocode/regeo",
                params={"key": GAODE_API_KEY, "location": location, "output": "json"},
            ).json()
            # 只回传必要字段
            out = {"status": res.get("status"), "info": res.get("info")}
            regeocode = res.get("regeocode") or {}
            out["regeocode"] = {
                "formatted_address": regeocode.get("formatted_address") or "",
                "addressComponent": regeocode.get("addressComponent") or {},
            }
            return jsonify(out)
        except Exception as e:
            return jsonify({"error": str(e)}), 502


    @app.route("/api/amap/geo", methods=["GET"])
    def api_amap_geo():
        """地理编码代理。"""
        if not GAODE_API_KEY:
            return jsonify({"error": "高德 Web 服务 Key 未配置"}), 503
        address = (request.args.get("address") or "").strip()[:200]
        city = (request.args.get("city") or "").strip()[:40]
        if not address:
            return jsonify({"error": "缺少 address"}), 400
        try:
            params = {"key": GAODE_API_KEY, "address": address, "output": "json"}
            if city:
                params["city"] = city
            res = _http_get("https://restapi.amap.com/v3/geocode/geo", params=params).json()
            geos = res.get("geocodes") or []
            slim = []
            for geo in geos[:3]:
                slim.append({
                    "formatted_address": geo.get("formatted_address"),
                    "location": geo.get("location"),
                    "city": geo.get("city"),
                    "province": geo.get("province"),
                })
            return jsonify({"status": res.get("status"), "info": res.get("info"), "geocodes": slim})
        except Exception as e:
            return jsonify({"error": str(e)}), 502
