"""聊天 SSE。"""
from __future__ import annotations

import json
import queue
import re
import threading
from datetime import datetime

from flask import request, jsonify, Response, g

from backend import db as user_db
from backend import memory_rag
from backend.config import MIN_ITERATIONS
from backend.context import (
    bind_user_context, _ctx_user_location,
)
from backend.services.memory import (
    update_query_history, save_memory, get_relevant_memories, post_process_conversation,
)
from backend.agent.trace import TraceCollector
from backend.agent.fastpath import estimate_iterations, detect_fast_path, _is_trip_plan_query
from backend.agent.prompt import SYSTEM_PROMPT
from backend.agent.sse import SSECallbackHandler
from backend.agent.runner import (
    session_to_langchain_history, _strip_internal_tool_echo,
    auto_title_session, run_fastpath_in_thread, run_agent_in_thread,
)
from backend.routes.hooks import _get_session_lock

def register(app):
    @app.route("/api/chat", methods=["POST"])
    def chat():
        """处理用户消息，SSE 流式返回 Agent 回复（LangChain 版）"""
        data = request.json or {}
        user_query = data.get("message", "").strip()
        session_id = data.get("session_id", "")
        if not user_query:
            return jsonify({"error": "消息不能为空"}), 400

        uid = g.user_id
        memory = user_db.load_memory(uid)
        bind_user_context(uid, memory)

        # 前端实时定位（行程规划时优先注入）
        raw_loc = data.get("user_location") or {}
        user_location = {}
        if isinstance(raw_loc, dict):
            addr = str(raw_loc.get("address") or "").strip()
            coords = str(raw_loc.get("location") or "").strip()
            if addr or coords:
                user_location = {"address": addr, "location": coords}
                _ctx_user_location.set(user_location)
                if addr:
                    try:
                        user_db.save_location(uid, addr)
                    except Exception:
                        pass
        if memory_rag.RAG_READY:
            memory_rag.ensure_user_index(uid, memory.get("facts", []))

        # 初始化追踪
        trace = TraceCollector()
        trace.start(user_query)

        max_iter = estimate_iterations(user_query)
        trace.add("config", {"max_iterations": max_iter, "trip_plan": _is_trip_plan_query(user_query)})
        fast_path = detect_fast_path(user_query)

        # 按请求加载会话，不使用全局 current_session
        sess = None
        if session_id:
            try:
                sess = user_db.load_session(uid, session_id)
            except Exception as e:
                trace.add_error(f"加载会话失败: {e}", "session_load")
        if not sess:
            sess = user_db.create_session(uid)

        lock = _get_session_lock(sess["id"])
        if not lock.acquire(blocking=False):
            return jsonify({"error": "上一条回复还在生成中，请稍候再发"}), 409

        is_first = len(sess.get("messages", [])) == 0

        cities_found = re.findall(r'[一-龥]{2,6}|[A-Z][a-z]+(?:\s[A-Z][a-z]+)*', user_query)
        update_query_history(memory, user_query, cities_found)
        save_memory(memory)

        memory_query = "__profile_only__" if max_iter == MIN_ITERATIONS else user_query
        memory_context = get_relevant_memories(memory, memory_query)
        system_content = SYSTEM_PROMPT
        if memory_context and memory_context != "暂无相关记忆":
            system_content += f"\n\n{memory_context}"
        if user_location:
            loc_lines = ["## 用户当前实时位置（前端提供，按需使用）"]
            if user_location.get("address"):
                loc_lines.append(f"- 地址：{user_location['address']}")
            if user_location.get("location"):
                loc_lines.append(f"- 坐标：{user_location['location']}（若调用 get_travel_route，origin_city 可直接传此坐标）")
            loc_lines.append("- 仅在需要规划「从我所在地出发」的路线时用作起点；用户不需要交通信息时不必强行调 get_travel_route")
            system_content += "\n\n" + "\n".join(loc_lines)

        sess.setdefault("messages", []).append({
            "role": "user", "content": user_query, "time": datetime.now().isoformat()
        })
        user_db.save_session(uid, sess)

        chat_history = session_to_langchain_history(sess["messages"])
        handler = SSECallbackHandler()
        finalize_state = {"done": False}

        def _finalize():
            if finalize_state["done"]:
                return
            finalize_state["done"] = True
            try:
                bind_user_context(uid, user_db.load_memory(uid))
                final_reply = _strip_internal_tool_echo(handler.full_reply.strip())
                if not final_reply and handler.had_error:
                    final_reply = "⚠️ 回复生成中断，请重试"
                if final_reply or handler.tool_calls_log:
                    if is_first:
                        auto_title_session(sess, user_query)
                    sess["messages"].append({
                        "role": "assistant", "content": final_reply,
                        "tool_calls": handler.tool_calls_log,
                        "time": datetime.now().isoformat()
                    })
                    user_db.save_session(uid, sess)

                if final_reply:
                    def _post_process():
                        try:
                            mem = user_db.load_memory(uid)
                            bind_user_context(uid, mem)
                            post_process_conversation(mem, user_query, final_reply)
                        except Exception as e:
                            print(f"[PostProcess] 后处理异常: {e}")
                    threading.Thread(target=_post_process, daemon=True).start()
            finally:
                lock.release()

        if fast_path:
            thread = threading.Thread(
                target=run_fastpath_in_thread,
                args=(user_query, fast_path[0], fast_path[1], handler, trace, _finalize, uid),
                daemon=True
            )
        else:
            thread = threading.Thread(
                target=run_agent_in_thread,
                args=(user_query, system_content, chat_history, handler, trace, max_iter, _finalize, uid, user_location),
                daemon=True
            )
        try:
            thread.start()
        except Exception:
            lock.release()
            raise

        def generate():
            try:
                while True:
                    try:
                        event = handler.event_queue.get(timeout=300)
                    except queue.Empty:
                        handler.put_error("生成时间过长，请稍后刷新会话查看结果")
                        event = handler.event_queue.get_nowait()

                    event_type = event.get("type", "")
                    if event_type == "_done_signal":
                        break
                    if event_type == "error":
                        yield f"data: {json.dumps({'type': 'error', 'message': event.get('message', '未知错误')}, ensure_ascii=False)}\n\n"
                        continue
                    if event_type == "tool":
                        yield f"data: {json.dumps({'type': 'tool', 'name': event.get('name', ''), 'emoji': event.get('emoji', '🔧')}, ensure_ascii=False)}\n\n"
                        continue
                    if event_type == "token":
                        yield f"data: {json.dumps({'type': 'token', 'content': event.get('content', '')}, ensure_ascii=False)}\n\n"
                        continue

                trace_summary = trace.finish()
                yield f"data: {json.dumps({'type': 'done', 'tool_calls': handler.tool_calls_log, 'iterations': handler.iterations, 'session_id': sess['id'], 'title': sess.get('title', '新对话'), 'trace': trace_summary}, ensure_ascii=False)}\n\n"

            except GeneratorExit:
                print(f"[Chat] 客户端断开连接，生成线程继续后台完成 (session={sess['id']})")
                raise
            except Exception as e:
                trace.add_error(f"流式响应异常: {e}", "generate")
                yield f"data: {json.dumps({'type': 'error', 'message': f'系统异常: {str(e)[:100]}'}, ensure_ascii=False)}\n\n"

        return Response(generate(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
