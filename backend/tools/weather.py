"""天气/穿衣/预警工具。"""
from __future__ import annotations

import json

from langchain_core.tools import tool

from backend.config import AQICN_TOKEN, QWEATHER_API_KEY, QWEATHER_HOST
from backend.http_client import _http_get
from backend.tools.cache import _cache_get, _cache_set
from backend.tools.geo import _get_location_id

@tool
def get_weather(city: str) -> str:
    """获取指定城市的当前实时天气。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_weather:{city}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/weather/now?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"天气API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        now = res["now"]
        data = {
            "country": loc["country"], "city": loc["name"],
            "weather": now["text"], "temperature": f"{now['temp']}°C",
            "feels_like": f"{now['feelsLike']}°C", "wind_direction": now["windDir"],
            "wind_scale": f"{now['windScale']}级", "humidity": f"{now['humidity']}%"
        }
        result = json.dumps(data, ensure_ascii=False)
        _cache_set(f"get_weather:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

@tool
def get_forecast(city: str, days: int = 3) -> str:
    """获取指定城市未来天气预报（固定返回未来3天，便于行程安排）。参数: city - 城市名称, days - 保留兼容，实际始终返回3天"""
    try:
        # 和风 3d 接口；无论上游传 1 还是更大，统一至少返回 3 天
        days = 3
        cached = _cache_get(f"get_forecast:{city}:{days}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/weather/3d?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"预报API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        forecast_list = []
        for day in res["daily"][:days]:
            forecast_list.append({
                "date": day["fxDate"], "weather_day": day["textDay"],
                "weather_night": day["textNight"], "temp_max": f"{day['tempMax']}°C",
                "temp_min": f"{day['tempMin']}°C", "wind_dir": day["windDirDay"],
                "wind_scale": f"{day['windScaleDay']}级", "humidity": f"{day['humidity']}%"
            })
        result = json.dumps({"city": loc["name"], "days": len(forecast_list), "forecast": forecast_list}, ensure_ascii=False)
        _cache_set(f"get_forecast:{city}:{days}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

@tool
def get_air_quality(city: str) -> str:
    """获取指定城市的实时空气质量数据（AQI、PM2.5等）。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_air_quality:{city}")
        if cached:
            return cached
        url = f"https://api.waqi.info/feed/{city}/?token={AQICN_TOKEN}"
        res = _http_get(url).json()
        if res.get("status") != "ok":
            return json.dumps({"error": f"空气质量查询失败: {res.get('data', '未知错误')}"}, ensure_ascii=False)
        d = res["data"]
        iaqi = d.get("iaqi", {})
        data = {
            "city": d.get("city", {}).get("name", city),
            "aqi": d.get("aqi"),
            "category": d.get("level", ""),
            "pm2_5": iaqi.get("pm25", {}).get("v"),
            "pm10": iaqi.get("pm10", {}).get("v"),
            "so2": iaqi.get("so2", {}).get("v"),
            "no2": iaqi.get("no2", {}).get("v"),
            "o3": iaqi.get("o3", {}).get("v"),
            "co": iaqi.get("co", {}).get("v")
        }
        aqi = data["aqi"]
        if aqi is not None:
            if aqi <= 50: data["category"] = "优"
            elif aqi <= 100: data["category"] = "良"
            elif aqi <= 150: data["category"] = "轻度污染"
            elif aqi <= 200: data["category"] = "中度污染"
            elif aqi <= 300: data["category"] = "重度污染"
            else: data["category"] = "严重污染"
        result = json.dumps(data, ensure_ascii=False)
        _cache_set(f"get_air_quality:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

def _single_day_clothing(temperature: str, weather: str, city: str = "", date: str = "") -> dict:
    """单天穿衣建议（内部使用）"""
    try:
        temp_num = int(str(temperature).replace("°C", "").replace("°", "").strip())
    except (ValueError, AttributeError):
        temp_num = 20
    if temp_num <= 0:
        clothes = ["厚羽绒服", "保暖内衣", "围巾", "手套", "帽子", "厚靴"]
        advice = "天气严寒，务必做好全身保暖！"
    elif temp_num <= 10:
        clothes = ["厚外套/毛呢大衣", "毛衣", "保暖裤", "围巾"]
        advice = "天气较冷，注意保暖。"
    elif temp_num <= 20:
        clothes = ["薄外套/卫衣", "长袖衬衫", "牛仔裤"]
        advice = "天气微凉，建议穿外套。"
    elif temp_num <= 28:
        clothes = ["短袖/薄T恤", "短裤/薄裙"]
        advice = "天气舒适偏热，轻装出行即可。"
    else:
        clothes = ["短袖", "短裤", "凉鞋", "遮阳帽"]
        advice = "天气炎热，注意防暑防晒！"
    if "雨" in weather:
        clothes.append("雨伞/雨衣")
        advice += "记得带伞！"
    elif "雪" in weather:
        clothes.append("防水靴")
        advice += "注意路面湿滑！"
    elif "风" in weather:
        clothes.append("防风外套")
        advice += "注意防风！"
    data = {"temperature": temperature, "weather": weather, "recommended_clothes": clothes, "advice": advice}
    if city:
        data["city"] = city
    if date:
        data["date"] = date
    return data

@tool
def suggest_clothing(city: str = "", temperature: str = "", weather: str = "", days: int = 1) -> str:
    """穿衣建议。参数: city - 城市名(传入则自动查预报，推荐), temperature - 温度(如'25°C'，不传city时必填), weather - 天气状况(不传city时必填), days - 天数(默认1; >1时输出多日逐天规划)"""
    if city:
        try:
            days = max(1, min(int(days or 1), 3))
        except (ValueError, TypeError):
            days = 1
        forecast_json = get_forecast.invoke({"city": city, "days": days})
        forecast_data = json.loads(forecast_json)
        if "error" in forecast_data:
            return forecast_json
        forecast = forecast_data.get("forecast", [])
        if days > 1:
            plan = []
            for day in forecast:
                temp_max = int(day["temp_max"].replace("°C", ""))
                temp_min = int(day["temp_min"].replace("°C", ""))
                avg_temp = (temp_max + temp_min) // 2
                item = _single_day_clothing(f"{avg_temp}°C", day["weather_day"])
                plan.append({
                    "date": day["date"],
                    "weather": day["weather_day"],
                    "temp_range": f"{day['temp_min']} ~ {day['temp_max']}",
                    "clothes": item["recommended_clothes"]
                })
            return json.dumps({"city": forecast_data["city"], "days": len(plan), "plan": plan}, ensure_ascii=False)
        if forecast:
            day = forecast[0]
            return json.dumps(
                _single_day_clothing(day["temp_max"], day["weather_day"],
                                     city=forecast_data["city"], date=day["date"]),
                ensure_ascii=False)
    # 直接温度模式（无城市）
    if not temperature:
        return json.dumps({"error": "请提供城市名，或直接提供温度和天气状况"}, ensure_ascii=False)
    return json.dumps(_single_day_clothing(temperature, weather or ""), ensure_ascii=False)

@tool
def get_life_index(city: str) -> str:
    """获取生活指数（运动、紫外线、洗车、旅游、过敏、感冒）。参数: city - 城市名称"""
    try:
        cached = _cache_get(f"get_life_index:{city}")
        if cached:
            return cached
        loc = _get_location_id(city)
        if not loc:
            return json.dumps({"error": f"未找到城市【{city}】"}, ensure_ascii=False)
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/indices/1d?type=1,2,3,4,5,9&location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return json.dumps({"error": f"生活指数API异常，状态码: {res.get('code')}"}, ensure_ascii=False)
        indices = {}
        type_map = {"1": "运动", "2": "洗车", "3": "紫外线", "4": "旅游", "5": "过敏", "9": "感冒"}
        for item in res.get("daily", []):
            idx_type = type_map.get(item.get("type"), item.get("type"))
            indices[idx_type] = {"level": item.get("level"), "category": item.get("category"), "text": item.get("text")}
        result = json.dumps({"city": loc["name"], "indices": indices}, ensure_ascii=False)
        _cache_set(f"get_life_index:{city}", result)
        return result
    except Exception as e:
        return json.dumps({"error": f"请求异常: {str(e)}"}, ensure_ascii=False)

def _warning_for_city(city: str) -> dict:
    """查询单个城市的天气预警（内部使用），返回结构化 dict"""
    try:
        cached = _cache_get(f"get_weather_warning:{city}")
        if cached:
            return json.loads(cached)
        loc = _get_location_id(city)
        if not loc:
            return {"error": f"未找到城市【{city}】"}
        host = QWEATHER_HOST.replace("https://", "").replace("http://", "").strip(" /[]")
        url = f"https://{host}/v7/warning/now?location={loc['id']}&key={QWEATHER_API_KEY}"
        res = _http_get(url).json()
        if res.get("code") != "200":
            return {"error": f"预警API异常，状态码: {res.get('code')}"}
        warnings = []
        for item in res.get("warning", []):
            warnings.append({"title": item.get("title", ""), "level": item.get("level", ""), "text": item.get("text", "")})
        data = {"city": loc["name"], "has_warning": len(warnings) > 0, "warnings": warnings}
        _cache_set(f"get_weather_warning:{city}", json.dumps(data, ensure_ascii=False))
        return data
    except Exception as e:
        return {"error": f"请求异常: {str(e)}"}

@tool
def get_weather_warning(cities: str) -> str:
    """获取一个或多个城市的天气预警。参数: cities - 城市名(多个城市用逗号分隔，最多5个)"""
    city_list = [c.strip() for c in cities.split(",") if c.strip()][:5]
    if not city_list:
        return json.dumps({"error": "请提供城市名称"}, ensure_ascii=False)
    # 单城市保持简洁结构
    if len(city_list) == 1:
        return json.dumps(_warning_for_city(city_list[0]), ensure_ascii=False)
    results = []
    for city in city_list:
        data = _warning_for_city(city)
        if "error" in data:
            results.append({"city": city, "has_warning": False, "error": data["error"]})
        else:
            results.append(data)
    all_warnings = any(r.get("has_warning") for r in results)
    return json.dumps({"checked_cities": city_list, "has_any_warning": all_warnings, "results": results}, ensure_ascii=False)
