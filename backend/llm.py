"""LangChain LLM 实例。"""
from __future__ import annotations

from langchain_openai import ChatOpenAI

from backend.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    MODEL_NAME,
    LLM_TEMPERATURE,
    LLM_TIMEOUT,
    LLM_FAST_TIMEOUT,
)

# ================= LangChain LLM =================
# request_timeout：端点偶发挂起（连接开着但永不返回数据），
# 不设超时会永久阻塞生成线程；超时后报错走兜底逻辑
llm = ChatOpenAI(
    model=MODEL_NAME,
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL,
    temperature=LLM_TEMPERATURE,
    streaming=True,
    request_timeout=LLM_TIMEOUT,
)

# Fast-Path 专用 LLM：关闭 reasoning（部分模型默认先生成长"思考"，
# 用户干等近20秒才见第一个字；实测 enable_thinking=false 首字明显更快）。
# 复杂 Agent 规划仍用带思考的 llm，保证工具决策质量。
llm_fast = ChatOpenAI(
    model=MODEL_NAME,
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL,
    temperature=LLM_TEMPERATURE,
    streaming=True,
    request_timeout=LLM_FAST_TIMEOUT,
    # 关闭 thinking，加快简单问题首字；复杂规划仍用 llm
    extra_body={"enable_thinking": False},
)
