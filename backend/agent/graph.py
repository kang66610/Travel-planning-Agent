"""LangChain Agent 图。"""
from __future__ import annotations

from langchain.agents import create_agent

from backend.llm import llm
from backend.tools.registry import TOOLS

# ================= LangChain Agent 构建 =================
# 新版 LangChain: create_agent 返回 LangGraph CompiledStateGraph
# 注意：不传 system_prompt，由运行时 SystemMessage 动态注入（含记忆上下文）
agent_graph = create_agent(
    llm,
    TOOLS,
)
