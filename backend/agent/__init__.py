"""Agent 编排。"""
from backend.agent.prompt import SYSTEM_PROMPT
from backend.llm import llm, llm_fast
from backend.agent.graph import agent_graph
from backend.agent.runner import run_agent_in_thread, run_fastpath_in_thread, auto_title_session
from backend.agent.fastpath import detect_fast_path, estimate_iterations
from backend.agent.trace import TraceCollector

__all__ = [
    "SYSTEM_PROMPT", "llm", "llm_fast", "agent_graph",
    "run_agent_in_thread", "run_fastpath_in_thread", "auto_title_session",
    "detect_fast_path", "estimate_iterations", "TraceCollector",
]
