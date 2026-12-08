"""兼容门面：保持 `import backend.runtime as ws` 与旧符号可用。"""
from __future__ import annotations

# 配置常量（eval / mcp 会读到）
from backend.config import *  # noqa: F401,F403
from backend.config import (  # noqa: F401
    ROOT_DIR, ENABLE_HOT_RELOAD, FLASK_HOST, FLASK_PORT,
    MODEL_NAME, MAX_ITERATIONS, MIN_ITERATIONS,
)

from backend.context import (  # noqa: F401
    current_user_id, current_memory, bind_user_context, current_user_location,
    _ctx_user_id, _ctx_memory, _ctx_user_location,
)
from backend.http_client import _http_get  # noqa: F401
from backend.llm import llm, llm_fast  # noqa: F401

from backend.services.memory import (  # noqa: F401
    _default_memory, load_memory, save_memory, add_fact, search_memory,
    get_relevant_memories, post_process_conversation, update_query_history,
    _export_memory_md,
)

from backend.tools.cache import _cache_get, _cache_set, CACHE_TTL  # noqa: F401
from backend.tools.geo import _get_location_id, _COORD_RE  # noqa: F401
from backend.tools.weather import (  # noqa: F401
    get_weather, get_forecast, get_air_quality, suggest_clothing,
    get_life_index, get_weather_warning,
)
from backend.tools.places import search_places, get_nearby  # noqa: F401
from backend.tools.route import get_travel_route  # noqa: F401
from backend.tools.budget import estimate_budget  # noqa: F401
from backend.tools.user_tools import (  # noqa: F401
    get_my_location, get_current_time, save_my_location,
    save_memory_fact, search_memory_facts,
)
from backend.tools.registry import TOOLS, TOOL_EMOJIS  # noqa: F401

from backend.agent.trace import TraceCollector  # noqa: F401
from backend.agent.fastpath import (  # noqa: F401
    COMPLEX_KEYWORDS, LIGHT_TRAVEL_KEYWORDS, SIMPLE_KEYWORDS,
    estimate_iterations, detect_fast_path, FASTPATH_PROMPT, _is_trip_plan_query,
)
from backend.agent.prompt import SYSTEM_PROMPT  # noqa: F401
from backend.agent.graph import agent_graph  # noqa: F401
from backend.agent.sse import SSECallbackHandler  # noqa: F401
from backend.agent.runner import (  # noqa: F401
    auto_title_session, run_fastpath_in_thread, run_agent_in_thread,
    session_to_langchain_history, _compact_tool_result, _strip_internal_tool_echo,
)

from backend.app_factory import app  # noqa: F401
