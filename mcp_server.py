"""
mcp_server.py — 小九出行工具箱 · MCP Server

把出行 Agent 的天气/地图/规划工具能力以 MCP 协议暴露出去，
可被 Cursor、Claude Desktop 等任意 MCP 客户端直接调用。

运行：
    python mcp_server.py            # stdio 模式（MCP 客户端拉起）

Cursor 配置示例（.cursor/mcp.json）：
    {
      "mcpServers": {
        "travel-tools": {
          "command": "python",
          "args": ["d:/智能出行规划Agent/mcp_server.py"],
          "env": {}
        }
      }
    }
"""
from mcp.server.fastmcp import FastMCP

from backend import db as user_db
from backend.context import bind_user_context
from backend.tools.budget import estimate_budget as _estimate_budget
from backend.tools.places import get_nearby as _get_nearby, search_places as _search_places
from backend.tools.route import get_travel_route as _get_travel_route
from backend.tools.user_tools import get_current_time as _get_current_time
from backend.tools.weather import (
    get_air_quality as _get_air_quality,
    get_forecast as _get_forecast,
    get_life_index as _get_life_index,
    get_weather as _get_weather,
    get_weather_warning as _get_weather_warning,
    suggest_clothing as _suggest_clothing,
)

# MCP 工具跑在独立进程，绑定稳定系统用户，避免读写落到随机访客
user_db.init_db()
_MCP_UID = user_db.ensure_system_user("mcp")
bind_user_context(_MCP_UID)

mcp = FastMCP("小九出行工具箱")


def _call(tool, **kwargs):
    """调用 LangChain 工具并原样返回 JSON 字符串"""
    bind_user_context(_MCP_UID)
    return tool.invoke(kwargs)


# ================= 天气类 =================

@mcp.tool()
def get_weather(city: str) -> str:
    """获取指定城市的当前实时天气（温度、体感、风向风力、湿度）"""
    return _call(_get_weather, city=city)


@mcp.tool()
def get_forecast(city: str, days: int = 3) -> str:
    """获取指定城市未来1-3天的天气预报"""
    return _call(_get_forecast, city=city, days=days)


@mcp.tool()
def get_air_quality(city: str) -> str:
    """获取指定城市的实时空气质量（AQI、PM2.5、PM10 等）"""
    return _call(_get_air_quality, city=city)


@mcp.tool()
def get_life_index(city: str) -> str:
    """获取生活指数（运动、洗车、紫外线、旅游、过敏、感冒）"""
    return _call(_get_life_index, city=city)


@mcp.tool()
def get_weather_warning(cities: str) -> str:
    """获取一个或多个城市当前生效中的天气预警。cities: 逗号分隔，如"北京,上海" """
    return _call(_get_weather_warning, cities=cities)


@mcp.tool()
def suggest_clothing(city: str = "", temperature: str = "", weather: str = "", days: int = 1) -> str:
    """穿衣建议。传 city 自动查预报（days>1 输出多日规划）；或直接传 temperature/weather"""
    return _call(_suggest_clothing, city=city, temperature=temperature, weather=weather, days=days)


# ================= 地图/旅行类 =================

@mcp.tool()
def search_places(city: str, category: str = "通用", keyword: str = "") -> str:
    """搜索城市中的地点。category: 景点/美食/住宿/通用；keyword 可选，如"火锅"/"民宿"/"西湖" """
    return _call(_search_places, city=city, category=category, keyword=keyword)


@mcp.tool()
def get_nearby(location: str, keyword: str = "药店", radius: int = 1000) -> str:
    """搜索位置周边设施（药店/厕所/ATM/便利店等）。location 支持 "经度,纬度" 坐标或地址"""
    return _call(_get_nearby, location=location, keyword=keyword, radius=radius)


@mcp.tool()
def get_travel_route(origin_city: str, dest_city: str, mode: str = "drive") -> str:
    """规划两地之间的出行路线。mode: drive/transit/walk/bike"""
    return _call(_get_travel_route, origin_city=origin_city, dest_city=dest_city, mode=mode)


@mcp.tool()
def estimate_budget(days: int, city: str, people: int = 1, level: str = "normal") -> str:
    """估算旅行预算（餐饮优先高德人均，住宿多为经验估算）。level: budget/normal/luxury。结果非实时报价。"""
    return _call(_estimate_budget, days=days, city=city, people=people, level=level)


@mcp.tool()
def get_current_time() -> str:
    """获取当前日期、时间和星期"""
    return _call(_get_current_time)


if __name__ == "__main__":
    mcp.run()
