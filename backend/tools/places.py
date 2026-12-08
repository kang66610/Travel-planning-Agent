"""POI 搜索与周边设施。"""
from __future__ import annotations

import json
import math
import re

from langchain_core.tools import tool

from backend.config import GAODE_API_KEY
from backend.http_client import _http_get
from backend.tools.geo import _COORD_RE
from backend.tools.route import _geocode

# ================= 旅行工具（高德地图 API） =================
_PLACE_CATEGORIES = {
    "景点": {"types": "110000", "default_kw": "景点", "aliases": ("scenic", "景区", "旅游")},
    "美食": {"types": "050000", "default_kw": "美食", "aliases": ("food", "餐厅", "小吃")},
    "住宿": {"types": "100000", "default_kw": "酒店", "aliases": ("hotel", "酒店", "民宿")},
    "通用": {"types": "", "default_kw": "", "aliases": ("general", "poi", "地点")},
}

def _amap_str(val) -> str:
    """高德常把空字段写成 []，统一成干净字符串。"""
    if val is None or val == [] or val == {} or val == "[]":
        return ""
    if isinstance(val, list):
        return str(val[0]).strip() if val else ""
    return str(val).strip()


# 高德 Web 搜索对中国大陆以外城市支持很弱；这些名称若直接搜常会误返回国内结果（如北京）
_OVERSEAS_CITY_HINTS = (
    "东京", "大阪", "京都", "名古屋", "福冈", "札幌", "冲绳",
    "首尔", "釜山", "济州",
    "纽约", "洛杉矶", "旧金山", "芝加哥", "西雅图", "华盛顿", "波士顿",
    "伦敦", "巴黎", "柏林", "罗马", "米兰", "马德里", "巴塞罗那", "阿姆斯特丹",
    "新加坡", "曼谷", "清迈", "吉隆坡", "雅加达", "马尼拉", "河内", "胡志明",
    "悉尼", "墨尔本", "奥克兰", "迪拜", "莫斯科", "温哥华", "多伦多",
    "tokyo", "osaka", "kyoto", "seoul", "new york", "london", "paris", "singapore",
)


def _normalize_city_token(name: str) -> str:
    s = (name or "").strip().lower()
    for suf in ("特别行政区", "自治区", "自治州", "地区", "市", "区", "县", "省", "都", "府", "县"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    s = s.replace("日本", "").replace("韩国", "").replace("美国", "").replace("英国", "").replace("法国", "")
    return s.strip()


def _is_overseas_city(city: str) -> bool:
    c = (city or "").strip().lower()
    if not c:
        return False
    return any(h in c for h in _OVERSEAS_CITY_HINTS)


def _poi_belongs_to_city(poi_city: str, requested_city: str) -> bool:
    """判断 POI 所属城市是否与请求城市一致，防止高德把海外城市解析成国内结果。"""
    req = _normalize_city_token(requested_city)
    pc = _normalize_city_token(poi_city)
    if not req:
        return True
    if not pc:
        return False
    if req == pc:
        return True
    if len(req) >= 2 and len(pc) >= 2 and (req in pc or pc in req):
        return True
    return False


def _extract_poi_photos(poi: dict, limit: int = 3) -> list:
    """从高德 POI 的 photos 字段提取可用图片 URL。"""
    urls = []
    for ph in poi.get("photos") or []:
        if not isinstance(ph, dict):
            continue
        u = (ph.get("url") or "").strip()
        if not u:
            continue
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("http://"):
            u = "https://" + u[len("http://"):]
        if u.startswith("https://") and u not in urls:
            urls.append(u)
        if len(urls) >= limit:
            break
    return urls


def _normalize_poi(p: dict, extra: dict | None = None) -> dict:
    """把高德 POI 压成前端可用结构（含图片与开放时间等）。"""
    biz = p.get("biz_ext") or {}
    if not isinstance(biz, dict):
        biz = {}
    photos = _extract_poi_photos(p)
    item = {
        "id": _amap_str(p.get("id")),
        "name": _amap_str(p.get("name")),
        "type": _amap_str(p.get("type")),
        "address": _amap_str(p.get("address")),
        "tel": _amap_str(p.get("tel")),
        "location": _amap_str(p.get("location")),
        "cityname": _amap_str(p.get("cityname")),
        "adname": _amap_str(p.get("adname")),
        "keytag": _amap_str(p.get("keytag")),
        "tag": _amap_str(p.get("tag")),
        "alias": _amap_str(p.get("alias")),
        "business_area": _amap_str(p.get("business_area")),
        "website": _amap_str(p.get("website")),
        "rating": _amap_str(biz.get("rating")),
        "cost": _amap_str(biz.get("cost")),
        "open_time": _amap_str(biz.get("opentime2") or biz.get("open_time")),
        "photos": photos,
        "photo": photos[0] if photos else "",
    }
    if extra:
        item.update(extra)
    return item


def _poi_lnglat(poi) -> tuple | None:
    loc = (poi or {}).get("location") if isinstance(poi, dict) else poi
    if not loc:
        return None
    if isinstance(loc, (list, tuple)) and len(loc) >= 2:
        try:
            return float(loc[0]), float(loc[1])
        except (TypeError, ValueError):
            return None
    parts = str(loc).split(",")
    if len(parts) < 2:
        return None
    try:
        return float(parts[0]), float(parts[1])
    except ValueError:
        return None


def _haversine_km(a: tuple, b: tuple) -> float:
    """两点球面距离（km）。a/b = (lng, lat)"""
    import math
    lng1, lat1 = a
    lng2, lat2 = b
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def _tour_path_length(coords: list) -> float:
    if len(coords) < 2:
        return 0.0
    return sum(_haversine_km(coords[i], coords[i + 1]) for i in range(len(coords) - 1))


def _optimize_tour_order(pois: list, start_loc: str | None = None) -> list:
    """按最短游玩路径重排景点：最近邻起步 + 2-opt 消交叉，减少绕路/折返。"""
    indexed = []
    for p in pois or []:
        if not isinstance(p, dict):
            continue
        ll = _poi_lnglat(p)
        if ll:
            indexed.append((p, ll))
    if len(indexed) <= 2:
        return list(pois or [])

    start_ll = _poi_lnglat({"location": start_loc}) if start_loc else None
    # 无起点时：从最西侧开始，利于形成单向扫描，少折返
    if start_ll is None:
        start_idx = min(range(len(indexed)), key=lambda i: (indexed[i][1][0], indexed[i][1][1]))
    else:
        start_idx = min(range(len(indexed)), key=lambda i: _haversine_km(start_ll, indexed[i][1]))

    remaining = set(range(len(indexed)))
    order = [start_idx]
    remaining.remove(start_idx)
    while remaining:
        last = indexed[order[-1]][1]
        nxt = min(remaining, key=lambda i: _haversine_km(last, indexed[i][1]))
        order.append(nxt)
        remaining.remove(nxt)

    # 2-opt：消除交叉边
    improved = True
    guard = 0
    while improved and guard < 40:
        improved = False
        guard += 1
        coords = [indexed[i][1] for i in order]
        best = _tour_path_length(coords)
        for i in range(len(order) - 2):
            for k in range(i + 2, len(order)):
                # 不翻转包含固定起点的前缀之外：开放路径可翻转任意中间段
                new_order = order[: i + 1] + list(reversed(order[i + 1: k + 1])) + order[k + 1:]
                new_len = _tour_path_length([indexed[j][1] for j in new_order])
                if new_len + 1e-9 < best:
                    order = new_order
                    best = new_len
                    improved = True
                    break
            if improved:
                break

    optimized = []
    for seq, idx in enumerate(order, 1):
        p = dict(indexed[idx][0])
        p["tour_order"] = seq
        optimized.append(p)
    have = {(p.get("name"), p.get("location")) for p in optimized}
    for p in pois:
        if not isinstance(p, dict):
            continue
        key = (p.get("name"), p.get("location"))
        if key in have:
            continue
        if not _poi_lnglat(p):
            optimized.append(p)
            have.add(key)
    return optimized


@tool
def search_places(city: str, category: str = "通用", keyword: str = "") -> str:
    """搜索城市中的地点。参数: city - 城市名(如'深圳'/'东京'), category - 类别('景点'/'美食'/'住宿'/'通用'), keyword - 搜索关键词(可选，如'火锅'/'民宿'/'西湖')。
    注意：高德主要覆盖中国大陆；海外城市若不可用会返回 error，不要换城市名反复重试。"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    city = (city or "").strip()
    if not city:
        return json.dumps({"error": "缺少城市参数 city"}, ensure_ascii=False)

    # 类别归一化（兼容英文别名）
    cat = "通用"
    for name, cfg in _PLACE_CATEGORIES.items():
        if category == name or category.lower() in cfg["aliases"]:
            cat = name
            break
    cfg = _PLACE_CATEGORIES[cat]
    kw = keyword.strip() or cfg["default_kw"] or "热门地点"

    # 海外城市：高德常误返回国内 POI（如把东京解析成北京），直接拒绝避免脏数据
    if _is_overseas_city(city):
        return json.dumps({
            "error": f"高德地图对中国大陆以外城市【{city}】的 POI 支持有限，无法可靠检索景点/美食/住宿。"
                     f"请如实告知用户，不要改用其它城市名重试，也不要用国内结果替代。",
            "city": city,
            "category": cat,
            "keyword": kw,
            "unsupported_region": True,
            "pois": [],
            "count": 0,
        }, ensure_ascii=False)

    try:
        url = "https://restapi.amap.com/v3/place/text"
        params = {
            "key": GAODE_API_KEY,
            "keywords": kw,
            "city": city,
            "citylimit": "true",
            "output": "json",
            "offset": 20,
            "extensions": "all",
        }
        if cfg["types"]:
            params["types"] = cfg["types"]
        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"搜索失败: {res.get('info', '未知错误')}",
                               "city": city, "category": cat, "keyword": kw}, ensure_ascii=False)

        raw_pois = res.get("pois") or []
        matched = []
        for p in raw_pois[:20]:
            poi = _normalize_poi(p)
            poi_city = poi.get("cityname") or _amap_str(p.get("pname"))
            if _poi_belongs_to_city(poi_city, city):
                matched.append(poi)
            if len(matched) >= 12:
                break

        if not matched:
            # 全部错城或空结果：宁可报错，也不把北京结果挂到其它城市下
            sample = [_amap_str((raw_pois[0] or {}).get("cityname")) if raw_pois else ""]
            return json.dumps({
                "error": f"未在【{city}】找到可靠的{cat}结果"
                         + (f"（接口误返回了【{sample[0]}】等地，已丢弃）" if sample[0] else ""),
                "city": city,
                "category": cat,
                "keyword": kw,
                "pois": [],
                "count": 0,
            }, ensure_ascii=False)

        tour_optimized = False
        tour_distance_km = None
        # 景点：按最短游玩路径重排，减少绕路折返（美食同理，便于顺路吃）
        if cat in ("景点", "美食") and len(matched) >= 3:
            matched = _optimize_tour_order(matched)
            tour_optimized = True
            coords = [_poi_lnglat(p) for p in matched]
            coords = [c for c in coords if c]
            tour_distance_km = round(_tour_path_length(coords), 1) if len(coords) >= 2 else None

        payload = {
            "city": city, "category": cat, "keyword": kw,
            "count": len(matched), "pois": matched,
            "tour_optimized": tour_optimized,
        }
        if tour_optimized:
            payload["tour_note"] = "pois 已按最短游玩路径排序（就近串联、减少折返），请按此顺序安排行程"
            if tour_distance_km is not None:
                payload["tour_distance_km"] = tour_distance_km
        return json.dumps(payload, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"搜索异常: {str(e)}", "city": city}, ensure_ascii=False)

@tool
def get_nearby(location: str, keyword: str = "药店", radius: int = 1000) -> str:
    """搜索指定位置周边的设施（药店/厕所/ATM/便利店等）。参数: location - 经纬度坐标(格式:'经度,纬度') 或 地址, keyword - 搜索关键词, radius - 搜索半径(米，默认1000)"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    try:
        # 如果不是坐标格式，先地理编码
        if not _COORD_RE.match(location):
            geo_data = _geocode(location)
            if not geo_data.get("location"):
                return json.dumps({"error": f"无法解析地址【{location}】"}, ensure_ascii=False)
            location = geo_data["location"]

        url = "https://restapi.amap.com/v3/place/around"
        params = {
            "key": GAODE_API_KEY,
            "location": location,
            "keywords": keyword,
            "radius": radius,
            "output": "json",
            "offset": 20,
            "extensions": "all"
        }
        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"搜索失败: {res.get('info', '未知错误')}"}, ensure_ascii=False)
        pois = []
        for p in res.get("pois", [])[:12]:
            dist = _amap_str(p.get("distance"))
            pois.append(_normalize_poi(p, {"distance": f"{dist}米" if dist else ""}))
        return json.dumps({"keyword": keyword, "radius": f"{radius}米", "count": len(pois), "pois": pois}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"搜索异常: {str(e)}"}, ensure_ascii=False)
