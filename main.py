"""
小九 · 智能出行规划 Agent
启动：python main.py

实现位于 backend/，前端位于 frontend/。
"""
from backend.runtime import *  # noqa: F401,F403
from backend.runtime import app  # noqa: F401
from backend.app import main as run_server

if __name__ == "__main__":
    run_server()
