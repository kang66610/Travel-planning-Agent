"""POI 简介 API。"""
from __future__ import annotations

import json
import re
import threading

from flask import request, jsonify

from backend.llm import llm

def register(app):
    # 景点介绍缓存（进程内）：高德不提供长简介，按名称生成
    _poi_intro_cache: dict[str, dict] = {}
    _poi_intro_lock = threading.Lock()


    @app.route("/api/poi/intro", methods=["POST"])
    def api_poi_intro():
        """根据景点名称生成简介/历史（LLM），供卡片点击弹层使用。"""
        data = request.json or {}
        name = str(data.get("name") or "").strip()[:80]
        if not name:
            return jsonify({"error": "缺少景点名称"}), 400
        city = str(data.get("city") or data.get("cityname") or "").strip()[:40]
        ptype = str(data.get("type") or "").strip()[:80]
        address = str(data.get("address") or "").strip()[:120]
        keytag = str(data.get("keytag") or "").strip()[:40]
        cache_key = f"{city}|{name}".lower()

        with _poi_intro_lock:
            cached = _poi_intro_cache.get(cache_key)
        if cached:
            return jsonify({"status": "ok", "cached": True, **cached})

        prompt = f"""你是旅游向导。请根据下列地点信息，写一段简洁的中文介绍（偏历史与文化背景，可含看点建议）。

    地点名称：{name}
    所在城市：{city or "未知"}
    类型：{ptype or "未知"}
    标签：{keytag or "无"}
    地址：{address or "未知"}

    要求：
    1. 严格输出一个 JSON 对象，不要 markdown 代码块，不要其它文字
    2. 格式：{{"summary":"2-3句总览","history":"历史或由来（没有可靠信息则写常见公开认知并标明多为民间/公开资料说法）","highlights":["看点1","看点2","看点3"],"tips":"一句实用游览提示"}}
    3. 总字数控制在 280 字以内；不要编造具体门票价格或虚假开放时间；不确定就写得保守"""

        try:
            resp = llm.invoke(prompt)
            text = (resp.content or "").strip()
            text = re.sub(r"```(?:json)?", "", text).strip()
            match = re.search(r"\{[\s\S]*\}", text)
            if not match:
                return jsonify({"error": "简介生成失败"}), 502
            payload = json.loads(match.group(0))
            if not isinstance(payload, dict):
                return jsonify({"error": "简介格式错误"}), 502
            result = {
                "name": name,
                "city": city,
                "summary": str(payload.get("summary") or "").strip()[:400],
                "history": str(payload.get("history") or "").strip()[:500],
                "highlights": [str(x).strip() for x in (payload.get("highlights") or []) if str(x).strip()][:5],
                "tips": str(payload.get("tips") or "").strip()[:200],
            }
            if not result["summary"] and not result["history"]:
                return jsonify({"error": "简介内容为空"}), 502
            with _poi_intro_lock:
                if len(_poi_intro_cache) > 200:
                    _poi_intro_cache.clear()
                _poi_intro_cache[cache_key] = result
            return jsonify({"status": "ok", "cached": False, **result})
        except Exception as e:
            print(f"[POI Intro] 失败: {e}")
            return jsonify({"error": f"简介生成异常: {e}"}), 500
