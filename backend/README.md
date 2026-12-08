# backend/

Flask + LangChain Agent 后端。

| 模块 | 说明 |
|------|------|
| `config.py` | 从项目根 `.env` 读取配置 |
| `db.py` | SQLite 用户/会话/记忆 |
| `memory_rag.py` | FAISS 向量检索 |
| `runtime.py` | 工具、Agent、SSE、HTTP 路由 |
| `app.py` | `main()` 启动入口 |
| `tools/` | 工具集合导出 |
| `agent/` | Agent 相关导出 |
| `services/` | 记忆服务导出 |

日常启动仍用仓库根目录：

```bash
python main.py
# 或
python -m backend.app
```
