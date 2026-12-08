"""旅行预算估算。"""
from __future__ import annotations

import json
import re

from langchain_core.tools import tool

from backend.tools.places import search_places

def _parse_amap_cost(raw) -> float | None:
    """解析高德 biz_ext.cost，如 '128' / '128.0元' / '100-200' → 取中值"""
    if raw is None or raw == "":
        return None
    s = str(raw).replace("元", "").replace("￥", "").replace("¥", "").strip()
    if not s or s in ("[]", "{}", "无"):
        return None
    # 区间取中值
    m = re.match(r"^(\d+(?:\.\d+)?)\s*[-~～到至]\s*(\d+(?:\.\d+)?)$", s)
    if m:
        return (float(m.group(1)) + float(m.group(2))) / 2
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m:
        val = float(m.group(1))
        return val if val > 0 else None
    return None


def _median(nums: list) -> float | None:
    if not nums:
        return None
    arr = sorted(nums)
    n = len(arr)
    mid = n // 2
    return arr[mid] if n % 2 else (arr[mid - 1] + arr[mid]) / 2


def _sample_poi_costs(city: str, category: str, keyword: str = "") -> dict:
    """从高德 POI 抽样价格：返回 {median, samples, count_with_price, names, all_names}"""
    try:
        raw = search_places.invoke({"city": city, "category": category, "keyword": keyword})
        data = json.loads(raw)
        if data.get("error"):
            return {"median": None, "samples": [], "count_with_price": 0, "names": [], "all_names": []}
        costs, names, all_names = [], [], []
        for p in data.get("pois", []):
            nm = p.get("name", "")
            if nm:
                all_names.append({"name": nm, "rating": p.get("rating", ""), "address": p.get("address", "")})
            c = _parse_amap_cost(p.get("cost"))
            if c is not None:
                costs.append(c)
                names.append({"name": nm, "cost": c, "rating": p.get("rating", "")})
        return {
            "median": _median(costs),
            "samples": costs,
            "count_with_price": len(costs),
            "names": names[:5],
            "all_names": all_names[:5],
        }
    except Exception:
        return {"median": None, "samples": [], "count_with_price": 0, "names": [], "all_names": []}


@tool
def estimate_budget(days: int, city: str, people: int = 1, level: str = "normal") -> str:
    """估算旅行预算。餐饮优先用高德餐厅人均中位数；住宿因高德常无房价字段，用经验模板并附真实酒店名参考。结果仅为估算，非实时订房/订票报价。
    参数: days - 天数, city - 城市名, people - 人数(默认1), level - 消费水平('budget经济'/'normal适中'/'luxury豪华')"""
    try:
        days = max(1, min(int(days or 1), 14))
        people = max(1, min(int(people or 1), 10))
        if level not in ("budget", "normal", "luxury"):
            level = "normal"

        templates = {
            "budget": {"住宿": 150, "餐饮": 80, "市内交通": 30, "门票": 50, "其他": 20},
            "normal": {"住宿": 350, "餐饮": 150, "市内交通": 60, "门票": 80, "其他": 50},
            "luxury": {"住宿": 800, "餐饮": 300, "市内交通": 150, "门票": 120, "其他": 100},
        }
        std = templates[level]
        tier1 = ["北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "武汉", "南京", "西安", "苏州", "天津"]
        tier2 = ["长沙", "青岛", "大连", "厦门", "宁波", "郑州", "合肥", "昆明", "福州", "贵阳", "哈尔滨", "长春"]
        city_name = city.replace("市", "").replace("区", "").replace("县", "")
        coeff = 1.2 if any(c in city_name for c in tier1) else (1.0 if any(c in city_name for c in tier2) else 0.8)

        hotel_kw = {"budget": "经济型酒店", "normal": "酒店", "luxury": "豪华酒店"}[level]
        food_kw = {"budget": "小吃", "normal": "美食", "luxury": "餐厅"}[level]
        hotel_info = _sample_poi_costs(city, "住宿", hotel_kw)
        food_info = _sample_poi_costs(city, "美食", food_kw)

        nights = max(days - 1, 1)
        detail = {}
        sources = {}
        used_poi = []

        # 住宿：高德酒店 cost/lowest_price 经常为空 → 模板 + 真实店名参考
        if hotel_info["median"]:
            daily_hotel = int(round(hotel_info["median"]))
            sources["住宿"] = "amap_poi"
            used_poi.append("住宿")
            detail["住宿"] = {
                "每晚参考": f"{daily_hotel}元",
                "晚数": nights,
                "小计": f"{daily_hotel * nights}元",
                "数据来源": f"高德POI标价中位数（{hotel_info['count_with_price']}家）",
                "样例": hotel_info["names"],
            }
        else:
            daily_hotel = int(std["住宿"] * coeff)
            sources["住宿"] = "template"
            detail["住宿"] = {
                "每晚参考": f"{daily_hotel}元",
                "晚数": nights,
                "小计": f"{daily_hotel * nights}元",
                "数据来源": "经验模板（高德该城酒店暂无标价字段）",
                "参考酒店": hotel_info.get("all_names") or [],
            }
        lodging_total = daily_hotel * nights

        # 餐饮：高德餐厅人均通常可用
        if food_info["median"]:
            daily_food = int(round(food_info["median"]))
            sources["餐饮"] = "amap_poi"
            used_poi.append("餐饮")
            detail["餐饮"] = {
                "每天参考": f"{daily_food}元",
                "小计": f"{daily_food * days}元",
                "数据来源": f"高德POI人均中位数（{food_info['count_with_price']}家）",
                "样例": food_info["names"],
            }
        else:
            daily_food = int(std["餐饮"] * coeff)
            sources["餐饮"] = "template"
            detail["餐饮"] = {
                "每天参考": f"{daily_food}元",
                "小计": f"{daily_food * days}元",
                "数据来源": "经验模板",
            }
        food_total = daily_food * days

        for item in ("市内交通", "门票", "其他"):
            daily = int(std[item] * coeff)
            sources[item] = "template"
            detail[item] = {
                "每天参考": f"{daily}元",
                "小计": f"{daily * days}元",
                "数据来源": "经验模板估算",
            }

        per_person = lodging_total + food_total + sum(
            int(std[k] * coeff) * days for k in ("市内交通", "门票", "其他")
        )
        total = per_person * people

        if used_poi:
            tip = f"{'、'.join(used_poi)}已参考高德POI；其余为经验估算。估算参考，非实时订房/订票报价，不可作为下单依据"
        else:
            tip = "暂无足够 POI 标价，整体为经验估算。非实时订房/订票报价，不可作为下单依据"

        return json.dumps({
            "city": city,
            "天数": days,
            "晚数": nights,
            "人数": people,
            "消费水平": level,
            "城市系数": coeff,
            "费用明细_每人": detail,
            "每人总费用": f"{per_person}元",
            "总费用": f"{total}元",
            "数据来源摘要": sources,
            "disclaimer": "估算参考，非实时订房/订票报价；出行前请在订票/订房平台复核最新价格",
            "提示": tip,
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"预算估算失败: {str(e)}"}, ensure_ascii=False)
