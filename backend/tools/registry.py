"""工具注册表。"""
from __future__ import annotations

from backend.tools.weather import (
    get_weather, get_forecast, get_air_quality, get_life_index,
    get_weather_warning, suggest_clothing,
)
from backend.tools.places import search_places, get_nearby
from backend.tools.route import get_travel_route
from backend.tools.budget import estimate_budget
from backend.tools.user_tools import (
    get_my_location, get_current_time, save_my_location,
    save_memory_fact, search_memory_facts,
)

# ================= 工具列表 =================
TOOLS = [
    get_weather, get_forecast, get_air_quality, get_life_index,
    get_weather_warning, suggest_clothing,
    search_places, get_nearby, estimate_budget,
    get_travel_route, get_current_time,
    get_my_location, save_my_location, save_memory_fact, search_memory_facts,
]

TOOL_EMOJIS = {
    "get_weather": "🌤️", "get_forecast": "📅", "get_air_quality": "🌬️",
    "get_life_index": "🏃", "get_weather_warning": "⚠️",
    "search_places": "📍", "get_travel_route": "🚗",
    "get_current_time": "🕐", "get_my_location": "📍", "save_my_location": "💾",
    "save_memory_fact": "💾", "search_memory_facts": "🔍",
    "suggest_clothing": "👔", "get_nearby": "📍", "estimate_budget": "💰",
}
