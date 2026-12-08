"""路线规划与地理解析。"""
from __future__ import annotations

import json
import re

from langchain_core.tools import tool

from backend.config import GAODE_API_KEY
from backend.http_client import _http_get
from backend.tools.geo import _COORD_RE

# 常见城市名（用于从「佛山祖庙」这类 POI 名里抽城市偏置；无「市」后缀也能命中）
_KNOWN_CITY_NAMES = (
    "北京", "上海", "天津", "重庆", "广州", "深圳", "佛山", "东莞", "中山", "珠海",
    "惠州", "江门", "肇庆", "汕头", "湛江", "茂名", "揭阳", "韶关", "河源", "清远",
    "梅州", "汕尾", "潮州", "云浮", "阳江", "杭州", "南京", "苏州", "成都", "武汉",
    "西安", "长沙", "郑州", "青岛", "大连", "厦门", "福州", "昆明", "贵阳", "南宁",
    "海口", "三亚", "哈尔滨", "沈阳", "长春", "济南", "合肥", "南昌", "石家庄",
    "太原", "呼和浩特", "乌鲁木齐", "兰州", "西宁", "银川", "拉萨", "香港", "澳门",
)

_CITY_HINT_RE = re.compile(r"([\u4e00-\u9fff]{2,12}(?:市|州|盟|地区))")


def _normalize_city_name(name: str) -> str:
    if not name:
        return ""
    s = str(name).strip()
    for suf in ("省", "市", "地区", "盟", "壮族自治区", "回族自治区", "维吾尔自治区", "自治区"):
        if s.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    return s


def _cities_match(a: str, b: str) -> bool:
    na, nb = _normalize_city_name(a), _normalize_city_name(b)
    if not na or not nb:
        return False
    return na == nb or na in nb or nb in na


def _extract_city_hint(*texts) -> str:
    """从地址/景点名中提取城市偏置。『佛山祖庙』→ 佛山；『广东省佛山市…』→ 佛山。"""
    for text in texts:
        if not text or _COORD_RE.match(str(text)):
            continue
        t = str(text).strip()
        # 优先匹配「…省XXX市」里的地级市
        m = re.search(r"(?:省|自治区)([\u4e00-\u9fff]{2,10}市)", t)
        if m:
            return _normalize_city_name(m.group(1))
        m = _CITY_HINT_RE.search(t)
        if m:
            cand = m.group(1)
            # 避免把「广东省佛山市」整段当成城市
            if "省" in cand:
                m2 = re.search(r"([\u4e00-\u9fff]{2,10}市)", cand)
                if m2:
                    cand = m2.group(1)
            return _normalize_city_name(cand) or cand
        # 前缀/短名命中：佛山祖庙、广州塔
        for city in _KNOWN_CITY_NAMES:
            if t.startswith(city) or (len(t) <= 12 and city in t):
                return city
    return ""


def _geocode(address: str, city: str = None) -> dict:
    """地理编码：地址 → {location, formatted_address, city, province, adcode}。可带 city 偏置。"""
    if not GAODE_API_KEY or not address:
        return {}
    try:
        url = "https://restapi.amap.com/v3/geocode/geo"
        params = {"key": GAODE_API_KEY, "address": address, "output": "json"}
        if city:
            params["city"] = city
        res = _http_get(url, params=params).json()
        if res.get("status") != "1" or not res.get("geocodes"):
            return {}
        geo = res["geocodes"][0]
        raw_city = geo.get("city") or ""
        if isinstance(raw_city, list):
            raw_city = raw_city[0] if raw_city else ""
        return {
            "location": geo.get("location", ""),
            "formatted_address": geo.get("formatted_address", ""),
            "city": raw_city or geo.get("province", ""),
            "province": geo.get("province", ""),
            "adcode": geo.get("adcode", ""),
            "level": geo.get("level", ""),
        }
    except Exception:
        return {}


def _place_search_coord(keyword: str, city: str) -> dict:
    """POI 检索（强制 citylimit），用于景点名解析，避免『佛山祖庙』落到深圳。"""
    if not GAODE_API_KEY or not keyword:
        return {}
    try:
        params = {
            "key": GAODE_API_KEY,
            "keywords": keyword,
            "output": "json",
            "offset": 1,
            "page": 1,
        }
        if city:
            params["city"] = city
            params["citylimit"] = "true"
        res = _http_get("https://restapi.amap.com/v3/place/text", params=params).json()
        if res.get("status") != "1" or not res.get("pois"):
            return {}
        poi = res["pois"][0]
        return {
            "location": poi.get("location", ""),
            "formatted_address": poi.get("address") or poi.get("name", ""),
            "city": poi.get("cityname") or city or "",
            "name": poi.get("name", ""),
            "adcode": poi.get("adcode", ""),
            "source": "place",
        }
    except Exception:
        return {}


def _resolve_place(place: str, city_hint: str = None) -> dict:
    """解析地名/地址为坐标，带城市偏置与校验。返回 {location, formatted_address, city, ...}。"""
    if not place:
        return {}
    place = str(place).strip()
    if _COORD_RE.match(place):
        return {"location": place, "formatted_address": place, "city": city_hint or "", "source": "coords"}

    hint = _normalize_city_name(city_hint) or _extract_city_hint(place)

    # 1) 有城市偏置时：先 POI 检索（景点名最稳），再带 city 的地理编码
    if hint:
        place_hit = _place_search_coord(place, hint)
        if place_hit.get("location") and _cities_match(place_hit.get("city", ""), hint):
            return place_hit
        # 去掉城市前缀再搜：佛山祖庙 → 祖庙
        stripped = place
        for c in (hint, hint + "市"):
            if stripped.startswith(c) and len(stripped) > len(c):
                stripped = stripped[len(c):].lstrip("市")
                break
        if stripped and stripped != place:
            place_hit = _place_search_coord(stripped, hint)
            if place_hit.get("location"):
                return place_hit
        geo = _geocode(place, hint)
        if geo.get("location") and (
            not geo.get("city") or _cities_match(geo.get("city", ""), hint)
        ):
            geo["source"] = "geocode"
            return geo

    # 2) 无偏置或偏置失败：普通地理编码，但若能抽出城市且结果串城则丢弃
    geo = _geocode(place)
    if geo.get("location"):
        inferred = hint or _extract_city_hint(place)
        if inferred and geo.get("city") and not _cities_match(geo.get("city", ""), inferred):
            # 串城（典型：佛山祖庙 → 深圳），强制按抽出的城市重试
            retry = _place_search_coord(place, inferred) or _geocode(place, inferred)
            if not retry.get("location") and place.startswith(inferred):
                retry = _place_search_coord(place[len(inferred):].lstrip("市"), inferred)
            if retry.get("location"):
                retry["source"] = retry.get("source") or "geocode_retry"
                return retry
            return {}
        geo["source"] = "geocode"
        return geo

    if hint:
        return _place_search_coord(place, hint)
    return {}


def _resolve_coords(place: str, city_hint: str = None):
    """把地名/地址解析为 'lon,lat'；已是坐标则原样返回。失败返回 None。"""
    return _resolve_place(place, city_hint).get("location") or None

def _parse_amap_polyline(raw: str) -> list:
    """高德 polyline 字符串 → [[lng,lat], ...]"""
    pts = []
    if not raw or not isinstance(raw, str):
        return pts
    for pair in raw.split(";"):
        pair = pair.strip()
        if not pair:
            continue
        parts = pair.split(",")
        if len(parts) < 2:
            continue
        try:
            pts.append([float(parts[0]), float(parts[1])])
        except ValueError:
            continue
    return pts


def _summarize_route_steps(steps: list, limit: int = 24) -> list:
    """压缩高德 steps 为前端可读分步导航。"""
    out = []
    for i, s in enumerate(steps[:limit]):
        if not isinstance(s, dict):
            continue
        dist_m = int(float(s.get("distance") or 0) or 0)
        dur_s = int(float(s.get("duration") or 0) or 0)
        instruction = (s.get("instruction") or "").strip()
        road = (s.get("road") or "").strip()
        if not instruction and road:
            instruction = f"沿{road}行驶"
        if not instruction:
            continue
        out.append({
            "index": i + 1,
            "instruction": instruction,
            "road": road,
            "distance": f"{dist_m / 1000:.1f}km" if dist_m >= 1000 else f"{dist_m}米",
            "duration": f"{max(1, dur_s // 60)}分钟" if dur_s else "",
            "polyline": _parse_amap_polyline(s.get("polyline") or ""),
        })
    return out


@tool
def get_travel_route(origin_city: str, dest_city: str, mode: str = "drive") -> str:
    """获取两地之间的出行路线（含分步导航与轨迹坐标，供地图绘制）。
    参数: origin_city - 出发地(城市/地址/坐标), dest_city - 目的地(城市/地址/坐标),
    mode - 出行方式(drive/transit/walk/bike)"""
    if not GAODE_API_KEY:
        return json.dumps({"error": "高德地图 API Key 未配置"}, ensure_ascii=False)
    try:
        # 互相提供城市偏置，避免「佛山祖庙」被解析到深圳等串城问题
        hint_o = _extract_city_hint(origin_city)
        hint_d = _extract_city_hint(dest_city)
        shared_hint = hint_o or hint_d
        origin_info = _resolve_place(origin_city, hint_o or shared_hint)
        dest_info = _resolve_place(dest_city, hint_d or shared_hint)
        if not hint_o and dest_info.get("city"):
            origin_info = _resolve_place(origin_city, _normalize_city_name(dest_info.get("city"))) or origin_info
        if not hint_d and origin_info.get("city"):
            dest_info = _resolve_place(dest_city, _normalize_city_name(origin_info.get("city"))) or dest_info

        origin = origin_info.get("location")
        dest = dest_info.get("location")
        if not origin:
            return json.dumps({"error": f"无法解析出发地【{origin_city}】的坐标"}, ensure_ascii=False)
        if not dest:
            return json.dumps({"error": f"无法解析目的地【{dest_city}】的坐标"}, ensure_ascii=False)

        city_o = _normalize_city_name(origin_info.get("city") or hint_o or shared_hint)
        city_d = _normalize_city_name(dest_info.get("city") or hint_d or shared_hint)

        url = "https://restapi.amap.com/v3/direction/transit/integrated"
        if mode == "drive":
            url = "https://restapi.amap.com/v3/direction/driving"
        elif mode == "walk":
            url = "https://restapi.amap.com/v3/direction/walking"
        elif mode == "bike":
            url = "https://restapi.amap.com/v3/direction/bicycling"

        params = {
            "key": GAODE_API_KEY,
            "origin": origin,
            "destination": dest,
            "output": "json",
            "extensions": "all",
        }
        if mode == "drive":
            # 0=速度优先（更省时间），减少绕远
            params["strategy"] = 0
        if mode == "transit":
            # 高德要求 city 为城市名，不能传整段地址
            params["city"] = city_o or city_d or shared_hint or "北京"
            if city_d and city_o and not _cities_match(city_o, city_d):
                params["cityd"] = city_d
            # 0=最快捷
            params["strategy"] = 0

        res = _http_get(url, params=params).json()
        if res.get("status") != "1":
            return json.dumps({"error": f"路线规划失败: {res.get('info', '未知错误')}"}, ensure_ascii=False)

        route = res.get("route", {})
        mode_label = {"drive": "驾车", "walk": "步行", "bike": "骑行", "transit": "公交"}.get(mode, mode)
        base = {
            "origin": origin_city,
            "destination": dest_city,
            "origin_resolved": origin_info.get("formatted_address") or origin_info.get("name") or origin_city,
            "dest_resolved": dest_info.get("formatted_address") or dest_info.get("name") or dest_city,
            "origin_city_resolved": city_o,
            "dest_city_resolved": city_d,
            "mode": mode,
            "mode_label": mode_label,
            "origin_coords": origin,
            "dest_coords": dest,
        }

        def _reject_if_cross_city(distance_m: int):
            same_intent = (
                (hint_o and hint_d and _cities_match(hint_o, hint_d))
                or (shared_hint and _cities_match(hint_o or shared_hint, hint_d or shared_hint))
                or (city_o and city_d and _cities_match(city_o, city_d))
            )
            if same_intent and distance_m > 80000:
                return {
                    "error": (
                        f"路线解析异常：出发/目的均指向【{shared_hint or city_o or city_d}】，"
                        f"但规划距离达 {distance_m/1000:.1f}km（疑似地名串城）。"
                        f"已解析为：{base['origin_resolved']} → {base['dest_resolved']}。"
                    ),
                    "origin_resolved": base["origin_resolved"],
                    "dest_resolved": base["dest_resolved"],
                }
            return None

        if mode in ("drive", "walk", "bike"):
            paths = route.get("paths", [])
            if not paths:
                return json.dumps({"error": "未找到路线"}, ensure_ascii=False)
            p = paths[0]
            dist_m = int(float(p.get("distance", 0) or 0))
            bad = _reject_if_cross_city(dist_m)
            if bad:
                return json.dumps(bad, ensure_ascii=False)
            steps_raw = p.get("steps") or []
            steps = _summarize_route_steps(steps_raw)
            polyline = []
            for st in steps:
                polyline.extend(st.get("polyline") or [])
            if not polyline:
                for s in steps_raw:
                    polyline.extend(_parse_amap_polyline((s or {}).get("polyline") or ""))
            result = {
                **base,
                "distance": f"{dist_m / 1000:.1f}km",
                "duration": f"{int(p.get('duration', 0)) / 60:.0f}分钟",
                "steps": steps,
                "step_count": len(steps),
                "polyline": polyline,
                "summary": f"{mode_label}约 {int(p.get('duration', 0)) / 60:.0f} 分钟，全程 {dist_m / 1000:.1f} km，共 {len(steps)} 个导航步骤。",
            }
            if mode == "drive":
                result["tolls"] = f"{p.get('tolls', 0)}元"
                result["strategy"] = p.get("strategy", "") or "速度优先"
                result["summary"] += f" 过路费约 {result['tolls']}（路径规划估算）。"
            for st in result["steps"]:
                st.pop("polyline", None)
            return json.dumps(result, ensure_ascii=False)

        if mode == "transit":
            paths = route.get("transits", [])
            if not paths:
                return json.dumps({"error": "未找到路线"}, ensure_ascii=False)
            p = paths[0]
            dist_m = int(float(p.get("distance", 0) or 0))
            bad = _reject_if_cross_city(dist_m)
            if bad:
                return json.dumps(bad, ensure_ascii=False)
            steps = []
            polyline = []
            for seg in (p.get("segments") or [])[:20]:
                if not isinstance(seg, dict):
                    continue
                walking = seg.get("walking") or {}
                if walking.get("distance"):
                    wdist = int(float(walking.get("distance") or 0))
                    steps.append({
                        "index": len(steps) + 1,
                        "instruction": f"步行约 {wdist} 米",
                        "road": "步行",
                        "distance": f"{wdist}米",
                        "duration": f"{max(1, int(float(walking.get('duration') or 0) // 60))}分钟",
                    })
                    for ws in walking.get("steps") or []:
                        polyline.extend(_parse_amap_polyline((ws or {}).get("polyline") or ""))
                bus = seg.get("bus") or {}
                for line in (bus.get("buslines") or [])[:2]:
                    if not isinstance(line, dict):
                        continue
                    name = line.get("name") or "公交"
                    dep = ((line.get("departure_stop") or {}) if isinstance(line.get("departure_stop"), dict) else {}).get("name", "")
                    arr = ((line.get("arrival_stop") or {}) if isinstance(line.get("arrival_stop"), dict) else {}).get("name", "")
                    via = f"{dep} → {arr}" if dep or arr else ""
                    steps.append({
                        "index": len(steps) + 1,
                        "instruction": f"乘坐 {name}" + (f"（{via}）" if via else ""),
                        "road": name,
                        "distance": f"{int(float(line.get('distance') or 0))}米" if line.get("distance") else "",
                        "duration": f"{max(1, int(float(line.get('duration') or 0) // 60))}分钟" if line.get("duration") else "",
                    })
                    polyline.extend(_parse_amap_polyline(line.get("polyline") or ""))
            return json.dumps({
                **base,
                "distance": f"{dist_m / 1000:.1f}km",
                "duration": f"{int(p.get('duration', 0)) / 60:.0f}分钟",
                "cost": f"{p.get('cost', 0)}元",
                "segments": len(p.get("segments", [])),
                "steps": steps,
                "step_count": len(steps),
                "polyline": polyline,
                "summary": f"公交约 {int(p.get('duration', 0)) / 60:.0f} 分钟，全程 {dist_m / 1000:.1f} km，费用约 {p.get('cost', 0)} 元（估算）。",
            }, ensure_ascii=False)

        return json.dumps({"error": "未找到路线"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"路线规划异常: {str(e)}"}, ensure_ascii=False)
