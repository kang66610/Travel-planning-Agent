"""Agent / Fast-Path 线程执行器。"""
from __future__ import annotations

import json
import re

from langchain_core.messages import HumanMessage, AIMessage, AIMessageChunk, SystemMessage, ToolMessage

from backend.config import MAX_ITERATIONS
from backend.context import bind_user_context, current_memory
from backend.llm import llm_fast
from backend.services.memory import get_relevant_memories
from backend.agent.fastpath import FASTPATH_PROMPT
from backend.agent.graph import agent_graph
from backend.agent.sse import SSECallbackHandler
from backend.agent.trace import TraceCollector
from backend.tools.registry import TOOLS, TOOL_EMOJIS

# ================= 会话管理系统（SQLite，按用户隔离） =================
def auto_title_session(session: dict, first_query: str):
    import re as _re
    title = first_query.strip()
    title = _re.sub(r'^(帮我|请|我想|我要|可以|能不能|帮忙|小九)[，,]?\s*', '', title)
    title = _re.sub(r'(怎么样|如何|什么|吗|呢|吧|啊|！|。|\?|\.)$', '', title)
    if len(title) > 12:
        title = title[:12]
    if not title:
        title = first_query[:12]
    session["title"] = title
    print(f"[Session] 自动命名: {title}")


def _compact_tool_result(result, limit: int = 400) -> str:
    """把工具结果压成短文本，注入多轮历史，避免 Agent 忘记已查数据。"""
    try:
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                text = result
                return text if len(text) <= limit else text[: limit - 1] + "…"
        if not isinstance(result, dict):
            text = str(result)
            return text if len(text) <= limit else text[: limit - 1] + "…"
        if result.get("error"):
            return f"error: {result.get('error')}"
        # 只保留决策必要字段，去掉 photos/polyline 等大字段
        slim = {}
        for k, v in result.items():
            if k in ("polyline", "photos", "raw", "steps"):
                continue
            if k == "pois" and isinstance(v, list):
                slim["pois"] = [
                    {
                        "name": p.get("name"),
                        "address": p.get("address"),
                        "rating": p.get("rating"),
                    }
                    for p in v[:6]
                    if isinstance(p, dict)
                ]
                slim["count"] = result.get("count") or len(v)
            elif k == "forecast" and isinstance(v, list):
                slim[k] = [
                    {"date": d.get("date"), "text": d.get("text") or d.get("weather_day"), "temp": d.get("temp") or d.get("tempMax")}
                    for d in v[:3]
                    if isinstance(d, dict)
                ]
            elif k in (
                "city", "category", "keyword", "weather", "temperature", "aqi",
                "origin", "destination", "distance", "duration", "mode", "mode_label",
                "count", "address", "location",
            ):
                slim[k] = v
        text = json.dumps(slim, ensure_ascii=False)
        return text if len(text) <= limit else text[: limit - 1] + "…"
    except Exception:
        return ""


_INTERNAL_TOOL_MARKERS = (
    "【本轮已查工具数据",
    "【内部】上轮已查工具",
    "勿重复调用相同工具",
)


def _strip_internal_tool_echo(text: str) -> str:
    """去掉误流入用户可见回复的工具缓存注记。"""
    if not text:
        return ""
    cut = len(text)
    for marker in _INTERNAL_TOOL_MARKERS:
        i = text.find(marker)
        if i >= 0:
            cut = min(cut, i)
    # 也裁掉模型复读的大段 search_places JSON
    for needle in ('\n- search_places:', '\n- get_travel_route:', '\n- get_weather:'):
        i = text.find(needle)
        if i >= 0 and i < cut:
            cut = i
    return text[:cut].rstrip()


def session_to_langchain_history(session_messages: list) -> list:
    """将持久化消息转为 LangChain 历史。

    工具结果摘要放进独立 SystemMessage，绝不拼进 AIMessage，
    避免流式回放/模型复读时把原始 JSON 露给用户。
    """
    history = []
    for msg in session_messages[-101:-1]:
        role = msg.get("role")
        if role == "user":
            history.append(HumanMessage(content=msg.get("content") or ""))
        elif role == "assistant":
            content = _strip_internal_tool_echo(msg.get("content") or "")
            history.append(AIMessage(content=content))
            tcs = msg.get("tool_calls") or []
            if tcs:
                lines = []
                for tc in tcs:
                    name = (tc or {}).get("name") or "tool"
                    args = (tc or {}).get("args") or {}
                    compact = _compact_tool_result((tc or {}).get("result"))
                    if not compact:
                        continue
                    arg_hint = ""
                    if isinstance(args, dict) and args:
                        bits = [f"{k}={args[k]}" for k in ("city", "category", "keyword", "origin_city", "dest_city") if args.get(k)]
                        if bits:
                            arg_hint = "(" + ", ".join(bits) + ")"
                    lines.append(f"- {name}{arg_hint}: {compact}")
                if lines:
                    history.append(SystemMessage(
                        content=(
                            "【内部】上轮已查工具结果（禁止向用户展示原始 JSON；"
                            "直接基于下列摘要回答；除非用户要求刷新，否则勿重复调用相同工具）：\n"
                            + "\n".join(lines)
                        )
                    ))
    return history


def run_fastpath_in_thread(user_query: str, tool_name: str, tool_args: dict,
                           handler: SSECallbackHandler, trace: TraceCollector,
                           on_finalize=None, user_id: str | None = None):
    """Fast-Path：工具直连 + 单次 LLM 流式生成，跳过 Agent 决策轮

    与正常流程共用同一个 SSE handler/generate()，前端无感知。
    """
    import asyncio

    if user_id:
        bind_user_context(user_id)

    try:
        trace.add("fastpath", {"tool": tool_name, "args": tool_args})
        handler.iterations = 1
        handler.put_tool_start(tool_name, tool_args, call_id=f"fastpath_{tool_name}")

        tool_fn = next((t for t in TOOLS if t.name == tool_name), None)
        if tool_fn is None:
            raise ValueError(f"未知工具: {tool_name}")
        result = tool_fn.invoke(tool_args)
        handler.put_tool_end(tool_name, result)

        result_data = json.loads(result) if result else {}
        if "error" in result_data:
            raise RuntimeError(result_data["error"])

        # 记忆上下文只带用户画像（怕冷/怕热等），足够回答简单问题
        profile_ctx = get_relevant_memories(current_memory(), "__profile_only__")
        system = FASTPATH_PROMPT
        if profile_ctx and profile_ctx != "暂无相关记忆":
            system += f"\n\n{profile_ctx}"

        prompt = (f"用户问题：{user_query}\n\n"
                  f"查询到的实时数据：\n{result}\n\n"
                  f"请基于以上数据直接回答。")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _run():
            async for chunk in llm_fast.astream([SystemMessage(content=system),
                                                 HumanMessage(content=prompt)]):
                if chunk.content:
                    handler.put_token(chunk.content)

        loop.run_until_complete(_run())
        loop.close()
        trace.add("fastpath_finish", {})

    except Exception as e:
        error_msg = f"Fast-Path 执行异常: {str(e)}"
        trace.add_error(error_msg, "fastpath")
        handler.put_error(error_msg)

    finally:
        # 先收尾保存（即使客户端已断连，回复也会落盘），再通知 SSE 循环结束
        if on_finalize:
            try:
                on_finalize()
            except Exception as e:
                print(f"[Chat] Fast-Path 收尾保存异常: {e}")
        handler.put("_done_signal", {})


def run_agent_in_thread(user_query: str, system_prompt: str, chat_history: list,
                        handler: SSECallbackHandler, trace: TraceCollector,
                        max_iterations: int = MAX_ITERATIONS, on_finalize=None,
                        user_id: str | None = None, user_location: dict | None = None):
    """在后台线程中运行 Agent，通过 handler 发送 SSE 事件

    使用 stream_mode="messages" 实现 token 级流式：
    - AIMessageChunk → 逐 token 推送 + 捕获 tool_calls
    - ToolMessage → 工具执行结果
    """
    import asyncio

    if user_id:
        bind_user_context(user_id)
    from backend.context import _ctx_user_location
    if user_location:
        _ctx_user_location.set(user_location)
    else:
        _ctx_user_location.set({})

    try:
        trace.add("agent_start", {"max_iterations": max_iterations})
        handler.iterations = 0

        messages = [SystemMessage(content=system_prompt)]
        messages.extend(chat_history)
        messages.append(HumanMessage(content=user_query))

        # LangGraph：每轮「模型决策 + 工具执行」约占 2 步；额外留余量避免误触 GRAPH_RECURSION_LIMIT
        recursion_limit = max(28, max_iterations * 4 + 4)
        config = {"recursion_limit": recursion_limit}

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _run():
            processed_call_ids = set()

            async for msg, metadata in agent_graph.astream(
                {"messages": messages}, config=config, stream_mode="messages"
            ):
                meta = metadata or {}
                node = str(meta.get("langgraph_node") or "")

                # LLM token 流式输出（仅模型节点；并过滤内部工具注记回放）
                if isinstance(msg, AIMessageChunk) and msg.content:
                    if node and node not in ("model", "agent"):
                        continue
                    chunk = str(msg.content)
                    if any(m in chunk for m in _INTERNAL_TOOL_MARKERS):
                        continue
                    handler.put_token(chunk)

                # 工具调用声明
                if isinstance(msg, AIMessageChunk) and msg.tool_calls:
                    for tc in msg.tool_calls:
                        call_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, 'id', None)
                        if not call_id or call_id in processed_call_ids:
                            continue
                        processed_call_ids.add(call_id)
                        tool_name = tc.get("name", "unknown") if isinstance(tc, dict) else getattr(tc, 'name', 'unknown')
                        tool_args = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, 'args', {})
                        handler.iterations += 1
                        handler.put_tool_start(tool_name, tool_args, call_id=call_id)

                # 工具执行结果
                elif isinstance(msg, ToolMessage):
                    if msg.name and msg.content:
                        handler.put_tool_end(msg.name, str(msg.content))

        loop.run_until_complete(_run())
        loop.close()

        trace.add("agent_finish", {"iterations": handler.iterations})

    except Exception as e:
        error_msg = f"Agent 执行异常: {str(e)}"
        trace.add_error(error_msg, "agent_execution")
        handler.put_error(error_msg)

    finally:
        # 先收尾保存（即使客户端已断连，回复也会落盘），再通知 SSE 循环结束
        if on_finalize:
            try:
                on_finalize()
            except Exception as e:
                print(f"[Chat] Agent 收尾保存异常: {e}")
        handler.put("_done_signal", {})
