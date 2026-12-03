# 手机 APP 使用说明（方案 A：本机当服务器）

> 定位：**工程文档**（不是口径依据）。核心逻辑仍在 Python 端，手机只是客户端。

## 一、手机上怎么用

1. 电脑上启动后端（数据缓存都在这台机器上）：
   ```powershell
   py app_server.py                 # 默认 0.0.0.0:8000，启动会打印手机访问地址
   py app_server.py --port 8100     # 换端口
   $env:APP_TOKEN="你的口令"; py app_server.py   # 需要口令时（手机页面填同一个）
   ```
   > 不想记命令：**双击仓库根目录的 `run_server.bat` → 选 1（内网）**；自动找 Python 并启动。
   > 外网：双击后**选 2**（或命令行 `run_server.bat wan`）。
   > 双击后还有 **3 自检**（Python / cloudflared / 8000 端口）和 **4 打开页面** 两个选项。
   > 说明：`run_server.bat` 只是纯 ASCII 壳，菜单与逻辑在 `scripts/run_server.py`（bat 里放中文会被 cmd 按字节块切断执行）。
2. 手机连**同一个 Wi-Fi**，浏览器打开启动时打印的地址（形如 `http://192.168.1.11:8000/`）。
3. **装成 App（三种任选）**
   - **PWA**：浏览器菜单 →「添加到主屏幕」→ 全屏打开（零安装成本，推荐）；
   - **本机直下 APK**：手机打开 `http://192.168.1.11:8000/app.apk`（本机 `dist/` 里的 APK，**私有仓库也不受影响**）；
   - **GitHub Release**：`https://github.com/Lelandycrain/Graphic-analysis/releases`（**仓库若转私有，此处需登录才能下载**）。

> APK 首次打开填服务器地址；**长按网页**（或菜单键）可随时修改。
> 版本 **1.2** 起：连不上会弹「排查清单」对话框（带重试/改地址），并显示加载进度条；
> 更早版本（≤1.1）连不上时只会显示系统错误页，容易被误认为"APP 坏了"。
> 若安装失败：用浏览器下载（不要经第三方待办的附件转存），并确认「允许安装未知来源应用」。

## 二、界面说明（v1.2 起）

| 区域 | 内容 |
|---|---|
| 顶部右侧**状态灯** | 绿=已连接（显示服务器地址 + Python 版本）；红=未连接（并展开排查卡片）；点击可重连 |
| **日期 / 口令** | 日期控件：图标 + 星期 + **快捷 chips**（今天/昨天/最近交易日/上周五）+ **‹ › 按交易日步进**；点日期可弹系统日历。口令仅当电脑端设了 `APP_TOKEN` 时才需要填（公网必填，会记在本机） |
| **功能介绍** | 顶栏下方「功能介绍 · 本项目能做什么」：按 **复盘 / 研究·因子 / 数据运维 / 研究结论** 四组列出**全部 34 项功能**，标注哪些手机可一键、哪些需电脑端（点开会给出命令） |
| **任务宫格** | 按功能**分组**展示：可一键项直接跑；「电脑端」项带角标，点击显示命令；末尾「最近结果」（读缓存秒开） |
| **复盘报告 · 图文版**（v7.36） | 五个按钮：**一键（按时段）/ 盘前 / 盘中 / 盘后 / 周**。点击后跳到 `/report?phase=…`，由服务端生成**单文件 HTML**（指标卡、连板链路、概念芯片、资金五档、观察池）；首次 30~120 秒，10 分钟内重复打开秒开；安卓 WebView 返回键可回到首页 |
| **上次报告**（v7.44） | 打开过报告后，卡片下方出现「📄 上次报告（phase · 时间）」：手滑返回主界面后点它即可**秒开同一份**（走 `cached=1`，不重新生成，实测 ~77ms） |
| **隐藏电脑端功能**（v7.44） | 手机/网页跑不了的功能（`app=false`）**默认不显示**；底部有「显示电脑端功能（N）」开关，按需展开（记忆在本机） |
| **报告页返回**（v7.44） | 报告 hero 右上角有「← 主界面」按钮（窄屏时在标题上方），不必只依赖系统返回键 |
| **近 5 个交易日**（v7.45） | 报告顶部时间条下方：`近 5 个交易日  12-03（四） 12-02（三） …`，点击直接切到该日报告（走 `cached=1` 秒开，没有才生成）；当天高亮 |
| **顶栏迷你条**（v7.45） | 顶栏下方一行常驻：`2026-12-03 周三 ｜ 口令已填`，点它平滑滚到日期/口令设置（少滚一屏） |
| **任务状态** | 任务名、状态药丸（运行中带转圈）、开始/结束时间、产物与大小、错误信息 |
| **复盘结果** | 按 `## 段` 折叠成卡片（关键信息/情绪/结构 默认展开）；**表格渲染成真表格**、`·`与`-` 渲染成列表、`**加粗**`、`+x.xx%` 标红 / `-x.xx%` 标绿、`⚠️` 高亮；底部保留「完整报告（原文）」可复制 |

## 三、APK 说明

| 项 | 值 |
|---|---|
| 文件名 | **`dist/Graphic analysis.apk`**（CI 同名上传到 Release） |
| 桌面显示名 | **Graphic analysis**（`android:label`） |
| 包名 | `com.leland.reviewapp` |
| 版本 | **1.4**（versionCode 5；地址对话框改自绘卡片、文案改用 `run_server.bat`） |
| 大小 | 约 **16.9 KB**（WebView 壳，不含任何业务逻辑） |
| 权限 | `INTERNET`、`ACCESS_NETWORK_STATE` |
| 明文 HTTP | 已开（`usesCleartextTraffic=true`），因为局域网是 http |
| 签名 | debug keystore（`android/build/debug.keystore`，口令 android） |
| 修改服务器 | 首次启动弹窗填写；之后**长按页面**或按菜单键修改 |

安装：手机传 APK → 允许「安装未知来源应用」→ 安装。

## 四、本地重新构建 APK（无需 Gradle）

```powershell
# 前置：Android SDK（build-tools 28.0.3 + platforms/android-28）、JDK 9+
$env:JAVA_HOME="D:\...\jdk-17"      # 任一 JDK 17 解压目录（本仓库用 .tools/jdk17）
py scripts/build_apk.py             # → dist/Graphic analysis.apk
# 需要 JDK（JAVA_HOME 指向带 javac 的 JDK8+）+ Android SDK；本机没装 JDK 时，
# 可改打 tag 让 CI（.github/workflows/build.yml，JDK17）构建并上传 Release
```
脚本做的事：`aapt` 生成 R.java → `javac --release 8` → `d8/dx`（直接 `java -cp lib/d8.jar`，绕开旧 .bat 在 JDK9+ 的 `-Djava.ext.dirs` 崩溃）→ `aapt package` → `zipalign` → `keytool` + `apksigner`。

## 五、CI（GitHub Actions）

`.github/workflows/build.yml`：
- **每次 push**：跑 `pytest` + `scripts/check_doc_conventions.py`；
- **打 `v*` tag**：额外构建 APK，并把 `Graphic analysis.apk` 作为 Release 资产上传。

> 说明：方案 A 下 **Python 改动不需要重装 APK**（手机每次都是访问服务器，即时生效）；只有壳/前端变了才需要重打 APK。

## 六、常见问题

| 现象 | 处理 |
|---|---|
| **经常连不上 / 白屏** | ① 电脑上是否在跑 `py app_server.py`（建议双击 **`run_server.bat`**）；② 手机与电脑是否**同一 Wi-Fi**（移动网络/访客网络不行）；③ **电脑 IP 是否变了**——路由器 DHCP 会给新 IP，App 里存的旧地址就失效，建议在路由器给电脑做 **IP 保留/静态 IP**；④ Windows 防火墙放行 Python（专用网络） |
| 连不上时 APP 弹「排查清单」 | v1.2 起的行为：点「重试」重连；点「改地址」填新 IP（长按页面/菜单键同效） |
| 状态灯是红的但页面能滚 | 说明 `/api/health` 失败：多半是端口不对（`--port`）或代理/VPN 劫持，关掉代理再试 |
| 手机打不开页面 | 确认同一 Wi-Fi；防火墙放行；用启动时打印的 IP，不要用 127.0.0.1 |
| 页面能开但点按钮无反应 | 看顶部「已连接」是否亮；若提示 token，填 `APP_TOKEN` 相同的值（会记住） |
| 任务一直 running | 复盘本身要 5~7 分钟（`review_fast` 约 1~2 分钟）；看 `output/review_auto.log` |
| 报告里表格显示成文字 | 说明手机缓存了旧前端（v7.03 之前的 `sw.js`）——下拉刷新或清站点数据；v7.03 起 `CACHE=reviewapp-v2` 会自动更新 |
| 想在外网用 | 用 Tailscale（推荐）或 cloudflared/ngrok 把端口暴露出去；本机仍需开机 |
| **在外网（4G/外地）打开** | **GitHub Pages 前端 + Cloudflare Tunnel 后端**：详见 **`docs/外网部署.md`**；一键 `run_server.bat wan`（强制 `APP_TOKEN`） |
