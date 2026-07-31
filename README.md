# 🗺️ 小九 · 智能出行规划 Agent

基于 ReAct 架构的 AI 出行规划助手，集成天气感知、景点搜索、美食推荐、路线规划、RAG 长期记忆等能力，通过一次对话即可生成完整的天气驱动型出行方案。

## ✨ 核心特性

- 🤖 **Agent 架构** — LangChain/LangGraph ReAct 循环，15 个工具动态调度，按查询复杂度自动调整迭代上限
- 🧠 **RAG 记忆** — text2vec + FAISS 向量检索，语义去重防污染，跨对话记住用户偏好
- 🌤️ **天气感知** — 实时天气 + 3日预报 + 空气质量 + 预警检查
- 📍 **地图可视化** — 高德 API POI 标注 + 浏览器实时定位
- 🍜 **美食景点** — 高德 POI 搜索，评分/价格/地址全展示
- 🚗 **路线规划** — 城市名自动地理编码，驾车/公交/步行/骑行多种方式
- 🎤 **语音输入** — Web Speech API，说完自动发送
- 📈 **温度趋势图** — Canvas 双线温度曲线
- 💰 **预算估算** — 根据行程天数自动计算费用
- 📥 **攻略导出** — 一键导出 Markdown 格式攻略
- 🌙 **亮暗主题** — 一键切换，星空/阳光氛围动效
- 💾 **多会话管理** — SQLite 持久化，自动命名，历史回溯
- 👥 **多用户隔离** — 匿名 Cookie + 注册登录；登录可合并访客数据；用户名大小写不敏感唯一；支持改密
- 🔌 **MCP 工具服务** — 出行工具可挂载到 Cursor / Claude Desktop；独立系统用户上下文
- 📊 **评估体系** — golden set 回归 + LLM judge；独立 eval 系统用户，不污染真人记忆

## 🛠️ 技术栈

| 模块 | 技术 |
|------|------|
| 后端 | Python / Flask / LangChain (LangGraph) / SQLite |
| AI | DeepSeek 兼容接口 (mimo-v2.5) |
| RAG | sentence-transformers / FAISS（按用户持久化） |
| 天气 | 和风天气 API / AQICN |
| 地图 | 高德地图 API (Web + JSAPI) |
| 前端 | 原生 HTML/CSS/JS / Canvas |

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install flask openai requests sentence-transformers faiss-cpu python-dotenv \
    langchain-openai langchain-community langgraph mcp
```

### 2. 配置 API Key

```bash
cp .env.example .env
# 编辑 .env 填入你的 API Key
```

### 3. 启动服务

```bash
python weather_server.py
```

浏览器打开 http://localhost:5000

## 🧰 附属工具

### 记忆库清洗（一次性/定期维护）

旧版记忆可能混入垃圾城市、重复事实，运行清洗脚本：

```bash
python clean_memory.py --dry-run   # 先预览将做的改动
python clean_memory.py             # 正式清洗（自动备份原文件）
```

### MCP 工具服务

把 11 个出行工具挂载到任意 MCP 客户端（以 Cursor 为例，`.cursor/mcp.json`）：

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
python eval.py --no-judge        # 快速模式：只验证工具选择
python eval.py                   # 完整模式：工具选择 + LLM judge 质量打分
python eval.py --category 天气   # 按分类跑
```

报告输出到 `eval_results/`。

## 📋 API Key 获取

| API | 用途 | 获取地址 |
|-----|------|---------|
| DeepSeek | AI 模型 | https://platform.deepseek.com/ |
| 和风天气 | 天气数据 | https://dev.qweather.com/ |
| AQICN | 空气质量 | https://aqicn.org/data-platform/token/ |
| 高德地图 | 景点/美食/路线 | https://console.amap.com/ |

## 📁 项目结构

```
├── weather_server.py      # Flask 后端 + Agent 核心（15 工具 / SSE 流式 / 记忆系统）
├── memory_rag.py          # RAG 向量检索引擎（混合检索 + 语义去重 + 索引备份恢复）
├── mcp_server.py          # MCP Server：11 个工具暴露给任意 MCP 客户端
├── eval.py                # 评估回归：golden set + LLM judge
├── eval_golden.json       # 评估用例集
├── clean_memory.py        # 记忆库清洗脚本（垃圾城市/语义去重）
├── templates/
│   └── index.html         # 前端页面
├── .env.example           # API Key 模板
├── .gitignore
└── README.md
```

## 📝 License

MIT
