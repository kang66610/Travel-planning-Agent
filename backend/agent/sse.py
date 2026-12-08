"""SSE 流式回调。"""
from __future__ import annotations

import json
import queue

from backend.tools.registry import TOOL_EMOJIS

# ================= SSE 流式回调处理器 =================
class SSECallbackHandler:
    """线程安全的 SSE 事件收集器，用于将 Agent 执行过程中的事件传递给 Flask 流式响应"""
    def __init__(self):
        self.event_queue = queue.Queue()
        self.tool_calls_log = []
        self.iterations = 0
        self._current_tool_args = {}
        self.full_reply = ""  # 收集完整回复文本
        self.had_error = False  # 是否发生过错误（用于断档回复的兜底文案）

    def put(self, event_type: str, data: dict):
        self.event_queue.put({"type": event_type, **data})

    def put_tool_start(self, name: str, args: dict = None, call_id: str = None):
        # 按 call_id 去重，防止 astream 多个 chunk 重复触发
        if call_id:
            for tc in self.tool_calls_log:
                if tc.get("call_id") == call_id:
                    return  # 已记录，跳过
        emoji = TOOL_EMOJIS.get(name, "🔧")
        self.tool_calls_log.append({"name": name, "emoji": emoji, "args": args or {}, "result": None, "call_id": call_id})
        self.put("tool", {"name": name, "emoji": emoji})

    def put_tool_end(self, name: str, result: str):
        emoji = TOOL_EMOJIS.get(name, "🔧")
        # 更新最后一条同名工具的结果
        found = False
        for tc in reversed(self.tool_calls_log):
            if tc["name"] == name and tc["result"] is None:
                try:
                    tc["result"] = json.loads(result)
                except json.JSONDecodeError:
                    tc["result"] = {"raw": result[:200]}
                found = True
                break
        # 没有对应的 start 记录时，创建一条（确保结果不丢失）
        if not found:
            try:
                parsed = json.loads(result)
            except json.JSONDecodeError:
                parsed = {"raw": result[:200]}
            self.tool_calls_log.append({"name": name, "emoji": emoji, "args": {}, "result": parsed})

    def put_token(self, content: str):
        self.full_reply += content
        self.put("token", {"content": content})

    def put_done(self, session_id: str, title: str, trace_summary: dict):
        self.put("done", {
            "tool_calls": self.tool_calls_log,
            "iterations": self.iterations,
            "session_id": session_id,
            "title": title,
            "trace": trace_summary
        })

    def put_error(self, message: str):
        self.had_error = True
        self.put("error", {"message": message})

    def drain(self):
        """取出所有已就绪的事件"""
        events = []
        while not self.event_queue.empty():
            try:
                events.append(self.event_queue.get_nowait())
            except queue.Empty:
                break
        return events
