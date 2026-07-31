# 多用户 SQLite 设计（已落地）

日期：2026-07-31  
状态：已实现（方案 A：匿名 Cookie + 用户名密码）

## 范围
1. 匿名 `uid` Cookie + 数据隔离  
2. 去掉全局 `current_session` / `session_memory`  
3. 记忆 / 定位 / FAISS 按用户  
4. 可选注册登录  
5. 存储：SQLite（`data/app.db`）

## 增强
- 登录时可选**合并/丢弃**访客会话与记忆  
- 用户名 **NOCASE 唯一索引**（`Kang`/`kang` 冲突）  
- **修改密码** `POST /api/auth/password`  
- eval / MCP 绑定系统用户 `__sys_eval__` / `__sys_mcp__`（meta 表记录）

## 关键文件
- `db.py` — schema / CRUD / 合并 / 系统用户  
- `memory_rag.py` — 按 `user_id` 分桶 FAISS  
- `weather_server.py` — 鉴权、`contextvars`、会话 API  
- `templates/index.html` — 登录/注册/改密、合并确认  
- `eval.py` / `mcp_server.py` — 系统用户上下文  

## 行为摘要
- 首次访问自动建匿名用户并 Set-Cookie `uid`  
- 注册：在当前匿名用户上绑定用户名密码（数据保留）  
- 登录：切换 Cookie；若访客有数据会询问合并或丢弃  
- 退出：新建匿名用户 Cookie（账号数据保留）  
- 旧 JSON 首次启动迁入第一个访问用户，源文件改名为 `*.migrated`
