"""城市地理编码（和风）。"""
from __future__ import annotations

import re

from backend.config import QWEATHER_API_KEY, QWEATHER_HOST
from backend.http_client import _http_get
from backend.tools.cache import _cache_get, _cache_set

# 经纬度坐标格式（支持负值，覆盖境外坐标）
_COORD_RE = re.compile(r"^\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*$")

def _get_location_id(city: str) -> dict:
    cached = _cache_get(f"geo:{city}")
    if cached:
        return cached
    host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
    geo_url = f"https://{host}/geo/v2/city/lookup?location={city}&key={QWEATHER_API_KEY}"
    geo_res = _http_get(geo_url).json()
    if geo_res.get("code") != "200":
        return None
    locations = geo_res.get("location", [])
    if not locations:
        return None
    loc = locations[0]
    result = {"id": loc["id"], "name": loc["name"], "country": loc["country"]}
    _cache_set(f"geo:{city}", result)
    return result
