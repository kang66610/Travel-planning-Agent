# frontend/

| 路径 | 说明 |
|------|------|
| `templates/index.html` | 页面结构 + 少量 Jinja（地图 Key、热刷新） |
| `static/css/app.css` | 全站样式 |
| `static/js/app.js` | 聊天 / 地图 / 仪表盘等逻辑 |

由 Flask 挂载：`template_folder` / `static_folder` 指向本目录。
修改 CSS/JS 后刷新即可；开启 `ENABLE_HOT_RELOAD=1` 时会自动刷新。
