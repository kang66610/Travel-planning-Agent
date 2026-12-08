"""后端配置：全部从项目根目录 .env 读取，代码内不设默认值。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def _env(key: str, *, allow_empty: bool = False) -> str:
    if key not in os.environ:
        raise RuntimeError(f"缺少环境变量 {key}，请在 .env 中配置")
    val = os.environ[key].strip()
    if not allow_empty and not val:
        raise RuntimeError(f"环境变量 {key} 不能为空，请在 .env 中配置")
    return val


DEEPSEEK_API_KEY = _env("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = _env("DEEPSEEK_BASE_URL")
MODEL_NAME = _env("MODEL_NAME")
LLM_TEMPERATURE = float(_env("LLM_TEMPERATURE"))
LLM_TIMEOUT = int(_env("LLM_TIMEOUT"))
LLM_FAST_TIMEOUT = int(_env("LLM_FAST_TIMEOUT"))
QWEATHER_API_KEY = _env("QWEATHER_API_KEY")
QWEATHER_HOST = _env("QWEATHER_HOST")
AQICN_TOKEN = _env("AQICN_TOKEN")
GAODE_API_KEY = _env("GAODE_API_KEY")
GAODE_JS_KEY = _env("GAODE_JS_KEY", allow_empty=True)
FLASK_HOST = _env("FLASK_HOST")
FLASK_PORT = int(_env("FLASK_PORT"))
ENABLE_HOT_RELOAD = _env("ENABLE_HOT_RELOAD") == "1"
MIN_ITERATIONS = int(_env("MIN_ITERATIONS"))
MAX_ITERATIONS = int(_env("MAX_ITERATIONS"))

COOKIE_UID = "uid"
COOKIE_MAX_AGE = 365 * 24 * 3600
