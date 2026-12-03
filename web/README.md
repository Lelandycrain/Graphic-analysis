# web/ —— 前端（PWA / 安卓壳共用同一套文件）

零依赖原生 HTML/CSS/JS。同一份文件被三个地方加载：

1. **安卓壳**：`../android/` 的 WebView 指向本机 `app_server.py`；
2. **局域网 PWA**：手机浏览器打开 `http://电脑IP:8000/`；
3. **GitHub Pages**：CI 把本目录发布到 `https://<user>.github.io/<repo>/`（见 `../.github/workflows/pages.yml`）。

## 文件

| 文件 | 说明 |
|---|---|
| `index.html` | 结构 + 全部样式（**「深蓝+白金」浅色主题**，与图文报告同一套设计令牌；A 股红涨绿跌；卡片/宫格/报告排版）；含「复盘报告 · 图文版」入口（v7.36） |
| `app.js` | 逻辑：连接自检（超时+退避+状态灯）、日期控件（chips / 交易日步进）、任务宫格（**默认隐藏 app=false 的电脑端项**，可展开）、**报告 Markdown 渲染**（表格/列表/加粗/涨跌着色/折叠）、**`openReport()` 打开图文报告**、**`renderLastReport()` 秒开上次报告（`cached=1`）** |
| `features.json` | **功能清单快照**（自动生成）——离线（如 Pages 无后端）时兜底，保证「功能介绍」完整 |
| `sw.js` | Service Worker：只缓存应用外壳，`/api/*` 直连 |
| `manifest.json` | PWA 清单（`start_url`/`scope` 用相对路径，子路径部署也能装） |
| `icon-*.png` | 图标（`../scripts/make_icons.py` 生成） |

## 关键约束

- **改完前端必须 bump `sw.js` 的 `CACHE` 版本**，否则手机仍用旧外壳（v7.36 已升到 `reviewapp-v6`）；
- `/report` 在 SW 里**显式不缓存**（报告必须实时）；静态外壳仍缓存；
- **资源一律用相对路径**（`app.js`、`icon-192.png`），因为 Pages 部署在 `/<repo>/` 子路径；
- 跨域后端（Pages → 隧道）走 `API_BASE`（localStorage 存，右上角状态灯 →「改服务器地址」）；
- 静态资源在 `app_server.py` 里是**公开**的，只有 `/api/*` 需要 `APP_TOKEN`；
- 功能清单不要手写：改 `../src/web/features.py` 后跑 `py scripts/gen_web_features.py`。

## 本地调试

```bash
py app_server.py --port 8000     # 起后端 + 托管本目录
# 浏览器打开 http://127.0.0.1:8000/
```
