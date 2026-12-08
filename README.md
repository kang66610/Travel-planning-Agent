# 🗺️ 小九 · 智能出行规划 Agent

基于 ReAct 架构的 AI 出行规划助手，集成天气感知、景点搜索、美食推荐、路线规划、RAG 长期记忆等能力，通过一次对话即可生成完整的天气驱动型出行方案。

## ✨ 核心特性

- 🤖 **Agent 架构** — LangChain/LangGraph ReAct 循环，多工具动态调度，按查询复杂度自动调整迭代上限
- 🧠 **RAG 记忆** — bge-small-zh（ONNX）+ FAISS 向量检索，语义去重，按用户隔离；保存时合并快照避免并发丢写
- 🌤️ **天气感知** — 实时天气 + 3日预报 + 空气质量 + 预警检查
- 📍 **地图可视化** — 高德 JS API 标注 + 浏览器定位（逆地理走服务端代理）
- 🍜 **美食景点** — 高德 POI 搜索，评分/价格/地址展示
- 🚗 **路线规划** — 地理编码纠偏、最短游玩顺序、驾车/公交等
- 🎤 **语音输入** — Web Speech API
- 📈 **温度趋势图** — Canvas 双线温度曲线
- 💰 **预算估算** — 按天数/人数估算
- 📥 **攻略导出** — Markdown / 微信文本等
- 🌙 **亮暗主题** — 一键切换
- 💾 **多会话管理** — SQLite 持久化，会话锁防并发覆盖
- 👥 **多用户隔离** — 匿名 Cookie + 注册登录
- 🔌 **MCP 工具服务** — 可挂载到 Cursor / Claude Desktop
- 📊 **评估体系** — golden set + LLM judge

## 🛠️ 技术栈

| 模块 | 技术 |
|------|------|
| 后端 | Python / Flask / LangChain (LangGraph) / SQLite |
| AI | DeepSeek 兼容接口 |
| RAG | fastembed（ONNX）/ FAISS（按用户持久化） |
| 天气 | 和风天气 API / AQICN |
| 地图 | 高德 Web 服务（服务端）+ JS API（前端，可回退同一 Key） |
| 前端 | 原生 HTML/CSS/JS / Canvas |

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
cp .env.example .env
# 编辑 .env
```

主要配置项见 `.env.example`，常用：

| 变量 | 用途 |
|------|------|
| `MODEL_NAME` / `DEEPSEEK_*` | 对话模型与 API |
| `GAODE_API_KEY` / `GAODE_JS_KEY` | 高德 Web 服务 / 地图 JS（JS 可选，不配则回退 Web Key） |
| `EMBEDDING_MODEL_NAME` | RAG 向量模型 |
| `FLASK_HOST` / `FLASK_PORT` | 本地服务地址 |

前端逆地理走 `/api/amap/regeo`，不直连高德 REST。

### 3. 启动服务

```bash
python main.py
```

浏览器打开 http://localhost:5000

## 🧰 附属工具

### 记忆库清洗

```bash
python clean_memory.py --dry-run
python clean_memory.py
```

### MCP 工具服务

```json
{
  "mcpServers": {
    "travel-tools": {
      "command": "python",
      "args": ["d:/智能出行规划Agent/mcp_server.py"]
    }
  }
}
```

### 评估回归

```bash
python eval.py --no-judge
python eval.py
python eval.py --category 天气
```

## 📋 API Key 获取

| API | 用途 | 获取地址 |
|-----|------|---------|
| DeepSeek | AI 模型 | https://platform.deepseek.com/ |
| 和风天气 | 天气数据 | https://dev.qweather.com/ |
| AQICN | 空气质量 | https://aqicn.org/data-platform/token/ |
| 高德地图 | 景点/美食/路线/地图 | https://console.amap.com/ |

## 📁 项目结构

```
├── main.py                    # 启动入口（python main.py）
├── backend/                   # 后端包
│   ├── app.py / app_factory.py
│   ├── config.py / context.py / llm.py / http_client.py
│   ├── db.py / memory_rag.py  # SQLite 与 ONNX 嵌入检索
│   ├── tools/                 # 天气/地图/预算等真实工具模块
│   ├── agent/                 # prompt / graph / SSE / runner
│   ├── services/              # 记忆等业务服务
│   └── routes/                # Flask 路由（auth/chat/amap/dev…）
├── frontend/
│   ├── templates/index.html
│   └── static/
│       ├── css/app.css
│       └── js/                # core / auth / map / dashboard / chat / app
├── mcp_server.py / eval.py / clean_memory.py
├── data/                      # SQLite（运行时）
├── .memory/                   # 旧索引备份；当前 FAISS 在 LOCALAPPDATA/TravelAgentFAISS
├── .env.example
└── README.md
```

开发热刷新：`.env` 设 `ENABLE_HOT_RELOAD=1` 后，浏览器通过 SSE（`/api/dev/reload-stream`）在前端文件变更时自动刷新，不再轮询刷 access log。

启动后浏览器打开 http://127.0.0.1:5000 ；静态资源路径为 `/static/...`。

## 🔒 安全与一致性（摘要）

- 逆地理走服务端代理；地图脚本可用 `GAODE_API_KEY` 或可选 `GAODE_JS_KEY`
- `save_memory` 在用户锁内合并 DB 最新快照，禁止孤儿 DELETE 误删并发写入
- `save_session` 持用户锁，拒绝用更短消息列表覆盖
- 多轮历史把工具结果摘要注入 assistant，减少重复调工具
- 流式输出仅在用户贴底时自动滚动；支持停止生成，断线后自动轮询会话补全回复
- 「清空」需确认

## 📝 License

MIT
