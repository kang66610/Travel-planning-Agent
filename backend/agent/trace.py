"""Agent 执行轨迹收集。"""
from __future__ import annotations

import time as _time
from datetime import datetime

# ================= Eval / Tracing =================
class TraceCollector:
    """收集 Agent 执行轨迹，用于调试和评估"""
    def __init__(self):
        self.steps = []
        self.start_time = None
        self.total_tokens = 0
        self.tool_calls_count = 0
        self.errors = []

    def start(self, query: str):
        self.steps = []
        self.start_time = _time.time()
        self.total_tokens = 0
        self.tool_calls_count = 0
        self.errors = []
        self.add("query", {"text": query})

    def add(self, step_type: str, data: dict):
        self.steps.append({
            "type": step_type,
            "time": datetime.now().isoformat(),
            "elapsed_ms": int((_time.time() - self.start_time) * 1000) if self.start_time else 0,
            **data
        })

    def add_tool_call(self, name: str, args: dict, result: str, success: bool):
        self.tool_calls_count += 1
        self.add("tool_call", {
            "tool": name, "args": args,
            "result_preview": str(result)[:200],
            "success": success
        })

    def add_error(self, error: str, context: str = ""):
        self.errors.append({"error": error, "context": context})
        self.add("error", {"message": error, "context": context})

    def finish(self) -> dict:
        elapsed = int((_time.time() - self.start_time) * 1000) if self.start_time else 0
        return {
            "trace_id": id(self),
            "duration_ms": elapsed,
            "steps": len(self.steps),
            "tool_calls": self.tool_calls_count,
            "errors": len(self.errors),
            "success": len(self.errors) == 0
        }

    def get_summary(self) -> str:
        result = self.finish()
        return (f"[Trace] {result['duration_ms']}ms, "
                f"{result['steps']} steps, "
                f"{result['tool_calls']} tool calls, "
                f"{result['errors']} errors")
